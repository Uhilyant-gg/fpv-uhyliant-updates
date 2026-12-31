/* The «Авто» simulator: one run of one controller over one link trace, in virtual time (120 s take some ms).
 *
 *   sim <trace.csv> <fixed:KBPS | old | new> <seed> [key=value ...]
 *
 * Keys: low high low2 high2 (kbit/s, the limits of the two «Авто»), two=1 (camera 2 is there), tau=<ms> (how slowly the
 * encoder follows its bitrate), idr=0|1 (a bitrate write costs a full frame, as measured on the SSC338Q), report=<ms>
 * (how often the station of the new «Авто» reports), qp=0|1 (the picture's coarseness is known), down=0|1 (the
 * station-to-camera delay is known), clump=<ms> (the link lets packets out only every so often, all together, as a
 * radio with time slots does: it spoils the speed measured by the frames' spread), link=0 (that speed is not known: a
 * controller of delay alone), head=1 (a full queue drops its oldest packets, not the newest), gap=1 (the station counts an
 * outage's own packets as loss, as up to 2.1.54-rc10; 0 = rtp_relay.Outages and the agent's au_gap), ask=<ms> (a full frame is asked again this often), rtx=<ms> (a lost
 * packet is asked for again and its frame waited for this long; 0 = no repeats), log=<file>.
 *
 * «old» is the camera's own code: uhagent.c is included whole, au_second and its neighbours run as vp_loop calls them.
 * «new» is src/agent/auto_core.c. The encoder, the network and the station's picture gate are models (README_UA.md). */
#define main uhagent_main
#include "../../src/agent/uhagent.c"
#undef main
#include "../../src/agent/auto_core.h"

#include <math.h>

#define MTU 1400
#define HEAD 72 /* RTP, UDP, IP and WireGuard on every packet */
#define FRAMES 100000
#define QUEUE 65536
#define ROWS 80000

typedef struct {
    double t, kbps, up, up_loss, down, down_loss, cross, scene;
    int greedy, big2, mark;
} row;
static row rows[ROWS];
static int n_rows, half, police;
static double buffer_kb = 128;

enum { P_VIDEO, P_SPARE, P_TWO, P_TELEMETRY, P_CROSS, P_GREEDY, P_DOWN };
typedef struct {
    int kind, frame, bytes, what;
    uint32_t seq;
    int64_t made;  /* µs */
    int64_t at;    /* arrives */
} packet;
static packet queue[QUEUE], air[QUEUE], downs[QUEUE];
static int q_head, q_tail, a_head, a_tail, d_head, d_tail;
static double q_bytes;

typedef struct {
    int k, m, got, got_spares, bytes, idr, state; /* 0 coming, 1 whole, 2 broken */
    int64_t made, whole, shown;
    uint32_t seq;  /* of its first packet */
    int cut;       /* packets of it an outage took: no loss */
} frame;
static frame fr[FRAMES];
static int n_fr;

/* The station's rule, which packets an outage took and which are loss: rtp_relay.Outages line by line, nowhere else in the
 * bench. test_bench.py compares the two, so a change there must come here too. */
typedef struct { int64_t last, from, began, needed; int strays; } outages;  /* µs, -1 = none */
static int outage_back(outages *o, int64_t at) {
    int64_t last = o->last;
    o->last = at;
    if (last < 0) { o->from = at; o->began = -1; o->needed = 1000000; return 0; }
    if (at - last >= 500000) {
        int64_t came = last - o->from;
        if (came >= o->needed) { o->began = last; o->strays = 0; }
        else if (o->began >= 0 && (++o->strays > 2 || came >= 100000 || at - o->began > 10000000)) o->began = -1;
        o->from = at; o->needed = 5000000;
    }
    return o->began >= 0 && at - o->from < 100000;
}

static uint64_t rng;
static double rnd(void) {
    rng ^= rng << 13; rng ^= rng >> 7; rng ^= rng << 17;
    return (double)(rng >> 11) / 9007199254740992.0;
}
static double normal(void) { return sqrt(-2 * log(1 - rnd())) * cos(6.283185307 * rnd()); }

static int by_value(const void *a, const void *b) {
    double x = *(const double *)a, y = *(const double *)b;
    return x < y ? -1 : x > y;
}
static double pct(double *v, int n, double p) {
    if (!n) return -1;
    qsort(v, (size_t)n, sizeof *v, by_value);
    int i = (int)(p * (n - 1) + 0.5);
    return v[i];
}

static void load(const char *path) {
    char line[512];
    FILE *f = fopen(path, "r");
    if (!f) { perror(path); exit(2); }
    while (fgets(line, sizeof line, f)) {
        if (line[0] == '#') {
            sscanf(line, "# buffer_kb=%lf", &buffer_kb);
            sscanf(line, "# half=%d", &half);
            sscanf(line, "# police=%d", &police);
            continue;
        }
        row r = {0};
        double g = 0, b = 0, k = 0;
        if (sscanf(line, "%lf,%lf,%lf,%lf,%lf,%lf,%lf,%lf,%lf,%lf,%lf", &r.t, &r.kbps, &r.up, &r.up_loss, &r.down,
                   &r.down_loss, &r.cross, &g, &r.scene, &b, &k) < 6) continue;
        r.greedy = (int)g; r.big2 = (int)b; r.mark = (int)k;
        if (n_rows < ROWS) rows[n_rows++] = r;
    }
    fclose(f);
    if (n_rows < 2) { fprintf(stderr, "%s: no rows\n", path); exit(2); }
}

/* ---- the controllers behind one interface ---- */
enum { C_FIXED, C_OLD, C_NEW };
static int kind, fixed_k;
static int low = 100, high = 6144, low2 = 100, high2 = 3037, two_on, tau = 400, idr_cost = 1, report_ms = 200;
static int qp_known, down_known = 1, clump, link_known = 1, head_drop, gap_loss, rtx = -1, ask = -1;
static double enc_k, two_k;
static int fps = 30, spares, writes;
static ac_ctl ctl;
static int last_heard = -1;
static int main_total;  /* the main video with its spares, 0 = paused */

static void put(double e, double t, int f, int64_t *idr_for) {
    if (fabs(e - enc_k) >= 1) { writes++; enc_k = e; if (idr_cost) *idr_for = 1; }
    if (f != fps) { writes++; fps = f; *idr_for = 1; }  /* vp_loop asks a full frame after a frame-rate change itself */
    two_k = t;
}

static void old_start(void) {
    lim_min_k = low; lim_max_k = high; lim_min_f = 10; lim_max_f = 60; lim_delay = 150; lim_react = 1;
    snprintf(au_good_path, sizeof au_good_path, "/dev/null/x");
    usb_th_on = two_on; pip_auto = pip_cap_ok = two_on; pip_full = two_on ? high2 : 0;
    th_level = TH_LEVEL_TOP;
    pip_low = low2;
    au_start(0, 30, 1280, 720);
}

/* vp_loop's part between au_second and the encoder (sel == 1), without its HTTP and its delays between the cameras. */
static void old_out(int64_t *idr_for) {
    int two = th_two(au_kbps), one = au_kbps - two;
    if (one > one_high()) one = one_high();
    if (one < lim_min_k) one = lim_min_k;
    main_total = one;
    put((int)((int64_t)one * (100 - share_pct) / 100), two, fps_ceiling(one, lim_min_f, au_fps), idr_for);
}

static void new_out(int64_t now_ms, int64_t *idr_for) {
    const ac_out *o = ac_tick(&ctl, now_ms);
    put(o->enc_k, o->two_k, o->fps, idr_for);
    spares = o->spares;
    main_total = o->main_k;
}

static double opt(const char *arg, const char *key) {
    size_t n = strlen(key);
    return !strncmp(arg, key, n) && arg[n] == '=' ? atof(arg + n + 1) : NAN;
}

static void push(packet *ring, int *tail, packet p) { ring[*tail] = p; *tail = (*tail + 1) % QUEUE; }

int main(int argc, char **argv) {
    FILE *log_f = NULL;
    if (argc == 2 && !strcmp(argv[1], "outages")) {  /* the rule alone, for its test: arrivals in µs, one answer each */
        outages o = {-1, -1, -1, 0, 0};
        for (long long at; scanf("%lld", &at) == 1;) putchar('0' + outage_back(&o, at));
        return 0;
    }
    if (argc < 4) { fprintf(stderr, "sim <trace.csv> <fixed:KBPS|old|new> <seed> [key=value ...]\n"); return 2; }
    load(argv[1]);
    if (!strncmp(argv[2], "fixed:", 6)) { kind = C_FIXED; fixed_k = atoi(argv[2] + 6); }
    else kind = !strcmp(argv[2], "old") ? C_OLD : C_NEW;
    rng = 0x9E3779B97F4A7C15ull * (uint64_t)(atoi(argv[3]) + 1);
    for (int i = 4; i < argc; i++) {
        double v;
        if (!strncmp(argv[i], "log=", 4)) log_f = fopen(argv[i] + 4, "w");
#define KEY(name, var) else if (v = opt(argv[i], name), !isnan(v)) var = (int)v
        KEY("low", low); KEY("high", high); KEY("low2", low2); KEY("high2", high2); KEY("two", two_on);
        KEY("tau", tau); KEY("idr", idr_cost); KEY("report", report_ms); KEY("qp", qp_known); KEY("down", down_known);
        KEY("clump", clump); KEY("link", link_known); KEY("head", head_drop);
        KEY("gap", gap_loss); KEY("rtx", rtx); KEY("ask", ask);
        else { fprintf(stderr, "unknown %s\n", argv[i]); return 2; }
    }
    int64_t end = (int64_t)(rows[n_rows - 1].t * 1000);
    int64_t idr_for = 0;
    if (rtx < 0) rtx = kind == C_NEW ? 120 : 0;
    if (ask < 0) ask = kind == C_NEW ? 200 : 500;
    ac_limits lim = {low, high, 10, 60, low2, two_on ? high2 : 0, 0, 35, 60};
    if (kind == C_FIXED) { enc_k = fixed_k; fps = fps_ceiling(fixed_k, 10, 60); two_k = two_on ? high2 : 0; }
    if (kind == C_OLD) { old_start(); old_out(&idr_for); }
    if (kind == C_NEW) { ac_start(&ctl, &lim, 0, 0); new_out(0, &idr_for); }
    writes = 0;

    double real_k = enc_k, debt = 0, enc_target = enc_k;       /* what the encoder really gives */
    int64_t next_frame = 0, next_two = 7000, link_free = 0, key_asked = -1000000;
    uint32_t seq = 0;
    int want_key = 0, two_frames = 0;
    int row_at = 0;
    /* the station */
    int64_t last_video = -1, hidden_since = -1, last_shown = 0, asked_ms = -100000, last_up_at = 0, last_down_at = 0;
    int next_show = 0, hiding = 0;
    ac_meter meter;
    ac_meter_start(&meter);
    ac_base down_base = {0};
    int64_t down_over = -1;
    ac_report sent_reports[1024] = {0};
    int n_reports = 0, down_ms_seen = -1;
    double jitter = 0, last_transit = 0, ping = -1;
    int64_t ping_bad_until = 0, st_last_arrival = 0;
    int w_expected = 0, w_got = 0;                             /* the old station's second: after the spares */
    int fig_loss = 0, fig_jit = 0, fig_ping = -1, fig_lost = 0, fig_no = 0, fig_valid = 0;
    struct { int loss, jit, ping, lost, no, valid; int64_t made; } figs[4096] = {0};
    int n_figs = 0, seen_no = -1, au_wait = 0;
    int fec_hist[5] = {0}, fec_exp[5] = {0}, fec_i = 0, fec_w_lost = 0, fec_w_exp = 0, fec_quiet = 0, st_pct = 0;
    int data_seen = -1;
    uint32_t top_seq = 0;
    int have_top = 0;
    outages seen = {-1, -1, -1, 0, 0};
    /* the greedy neighbour */
    double cwnd = 14000, inflight = 0, ssthresh = 1e9;
    int64_t cut_until = 0;
    struct { int64_t at; int bytes; } *acks = calloc(QUEUE, sizeof *acks);
    int k_head = 0, k_tail = 0;
    /* the figures */
    static double d_video[FRAMES], d_tele[ROWS], d_ctl[ROWS];
    int n_dv = 0, n_dt = 0, n_dc = 0, freezes = 0, tele_sent = 0, broken = 0, shown = 0;
    double freeze_ms = 0, shown_bits = 0, two_bits = 0, sent_sum = 0, fps_sum = 0;
    int sums = 0;
    int64_t mark_t = -1, calm = 0;
    int mark = 0, n_give = 0, n_back = 0;
    int64_t pause_until = 0, skip_until = 0, low_ms = 0;
    int pauses = 0;
    /* the repeats */
    static struct { int frame, bytes; int64_t made, again; char got; } kept[65536];
    static struct { int n; uint32_t seq[AC_ASK_MAX]; } asks[256];
    ac_asker asker = {0};
    int n_asks = 0;
    double again_room = 0, b_video = 0, b_spare = 0, b_again = 0;
    /* an outage of a second and more (by the trace): how long until it sends 1 Mbit/s again, until a picture is shown */
    int64_t out_from = -1, out_end = -1, pic_end = -1;
    double back_ms = 0, pic_ms = 0;
    int n_outs = 0, late_ctl = 0;
    double give = 0, come = 0, police_credit = 20000;
    double q_wait = 0;
    int64_t newest_ctl = 0;

    for (int64_t now = 0; now < end; now += 1000) {
        int64_t ms = now / 1000;
        while (row_at + 1 < n_rows && rows[row_at + 1].t <= (double)ms) {
            row_at++;
            if (rows[row_at].mark) {
                if (mark == 1) { give += (double)(ms - mark_t); n_give++; }  /* never got there before the next */
                if (mark == 2) { come += (double)(ms - mark_t); n_back++; }
                mark = rows[row_at].mark; mark_t = ms; calm = 0;
            }
        }
        row *r = &rows[row_at];
        if (r->up_loss >= 100 || r->kbps <= 0) {
            if (out_from < 0) out_from = ms;
            if (ms - out_from == 1000) {
                if (out_end >= 0) back_ms += (double)(out_from - out_end);  /* not back before the next one */
                if (pic_end >= 0) pic_ms += (double)(out_from - pic_end);
                out_end = pic_end = -1;
                n_outs++;
            }
        } else if (out_from >= 0) {
            if (ms - out_from >= 1000) out_end = pic_end = ms;
            out_from = -1;
        }
        if (out_end >= 0 && ms >= pause_until && main_total >= (r->kbps * 0.6 < 1000 ? r->kbps * 0.6 : 1000)) {
            back_ms += (double)(ms - out_end);
            out_end = -1;
        }
        if (pic_end >= 0 && last_shown > pic_end * 1000) { pic_ms += (double)(last_shown / 1000 - pic_end); pic_end = -1; }
        if (main_total <= low * 1.1 || ms < pause_until) low_ms++;

        /* ---- the camera: the controller ---- */
        if (ms % 100 == 0) {
            if (kind == C_FIXED) {
                int out = last_heard >= 0 && ms - last_heard > VP_LINK_OUT_MS;
                main_total = out ? low : fixed_k;
                put(main_total, two_k, fps_ceiling(main_total, 10, 60), &idr_for);
            } else if (kind == C_OLD) {
                int out = last_heard >= 0 && ms - last_heard > VP_LINK_OUT_MS;
                th_big = r->big2;
                if (ms % 1000 == 0) share_pct = vp_share();
                if (out) {
                    if (au_kbps != tot_low() || au_reason != AR_NO_STATION) {
                        au_kbps = tot_low();
                        if (au_fps > fps_ceiling(au_kbps, lim_min_f, 60)) au_fps = fps_ceiling(au_kbps, lim_min_f, 60);
                        au_reason = AR_NO_STATION; au_bad = au_good = 0;
                        th_outage();
                        th_level = 0;
                        au_clean_run = au_episode_short = 0;
                    }
                    au_gap = 1;
                    pause_until = 0;
                    au_quiet = au_figs_seen = 0;
                } else if (au_reason == AR_NO_STATION) {
                    au_reason = AR_NONE;
                    au_fast = 1;
                    au_target = au_good_k;
                    au_trip = 0;
                }
                if (!out && ms < skip_until) {
                    seen_no = fig_no;
                } else if (!out && ms % 1000 == 0) {
                    if (gap_loss) au_gap = 0;  /* the agent of then knew nothing of it */
                    if (fig_valid && fig_no != seen_no) {
                        seen_no = fig_no; au_wait = 0; au_figs_seen = 1;
                        rep_valid = 1; rep_lost = fig_lost; rep_loss100 = fig_loss; rep_jitter = fig_jit; rep_ping = fig_ping;
                        au_second(1280, 720);
                        if (au_pause_req) {
                            au_pause_req = 0;
                            pause_until = ms + AU_PAUSE_MS;
                            skip_until = pause_until + AU_PAUSE_SKIP_MS;
                            idr_for = 1;
                            pauses++;
                        }
                    } else if (++au_wait >= 2 && au_figs_seen) {
                        au_quiet_second(AR_NO_FIGURES, 1280, 720);
                    }
                }
                old_out(&idr_for);
            } else {
                lim.big2 = r->big2;
                ac_set_limits(&ctl, &lim);
                new_out(ms, &idr_for);
            }
        }

        /* ---- the camera: the encoder ---- */
        if (enc_target != enc_k) enc_target = enc_k;
        if (ms < pause_until && now >= next_frame) next_frame = pause_until * 1000;
        if (now >= next_frame && n_fr < FRAMES - 1) {
            double dt = 1000.0 / fps;
            next_frame += (int64_t)(dt * 1000);
            real_k += (enc_target - real_k) * (1 - exp(-dt / tau));
            double usual = real_k;
            if (r->scene > 0 && usual > r->scene) usual = r->scene;  /* a still picture needs no more */
            double bytes = usual * 1000 / 8 / fps, size = bytes * exp(0.18 * normal() - 0.016);
            int idr = 0;
            if (idr_for || want_key || n_fr == 0) {
                idr = 1;
                size *= 4;
                debt += size - bytes;
                idr_for = want_key = 0;
            } else if (debt > 0) {  /* the rate control takes a full frame back over the next second */
                double back = bytes * 0.35 < debt ? bytes * 0.35 : debt;
                size -= back;
                debt -= back;
            }
            if (size < 60) size = 60;
            frame *f = &fr[n_fr];
            f->bytes = (int)size; f->idr = idr; f->made = now; f->seq = seq;
            f->k = (int)(size / MTU) + 1;
            int pc = kind == C_NEW ? spares : st_pct, groups = (f->k + 47) / 48;
            f->m = pc ? groups * ((((f->k + groups - 1) / groups) * pc + 99) / 100) : 0;
            for (int i = 0; i < f->k + f->m; i++) {
                int body = i < f->k ? (i < f->k - 1 ? MTU : (int)size - MTU * (f->k - 1)) : (f->k > 1 ? MTU : (int)size);
                packet p = {i < f->k ? P_VIDEO : P_SPARE, n_fr, body + HEAD, 0, i < f->k ? seq++ : 0, now, 0};
                push(queue, &q_tail, p);
                q_bytes += p.bytes;
                if (i < f->k) {
                    fec_data++; b_video += p.bytes;
                    kept[p.seq & 65535].frame = n_fr; kept[p.seq & 65535].bytes = p.bytes;
                    kept[p.seq & 65535].made = now; kept[p.seq & 65535].again = 0; kept[p.seq & 65535].got = 0;
                } else { fec_spares++; b_spare += p.bytes; }
            }
            n_fr++;
        }
        if (two_on && two_k > 0 && now >= next_two) {
            double f2 = two_k <= 64 ? 5 : two_k < 200 ? 15 : 25;
            next_two += (int64_t)(1e6 / f2);
            two_frames++;
            int left = (int)(two_k * 1000 / 8 / f2 * exp(0.15 * normal()));
            for (; left > 0; left -= MTU) {
                packet p = {P_TWO, two_frames, (left < MTU ? left : MTU) + HEAD, 0, 0, now, 0};
                push(queue, &q_tail, p);
                q_bytes += p.bytes;
            }
        }
        if (ms % 40 == 3) {  /* the flight controller's data and the status */
            packet p = {P_TELEMETRY, 0, 120, 0, 0, now, 0};
            push(queue, &q_tail, p);
            q_bytes += p.bytes;
            tele_sent++;
        }
        /* ---- somebody else on the same link ---- */
        if (r->cross > 0 && rnd() < r->cross / 8 / 1300) {
            packet p = {P_CROSS, 0, 1300, 0, 0, now, 0};
            push(queue, &q_tail, p);
            q_bytes += p.bytes;
        }
        while (k_head != k_tail && acks[k_head].at <= now) {
            inflight -= acks[k_head].bytes;
            cwnd += cwnd < ssthresh ? 1460 : 1460.0 * 1460 / cwnd;
            k_head = (k_head + 1) % QUEUE;
        }
        if (r->greedy) {
            while (inflight + 1460 <= cwnd && (q_tail + 200) % QUEUE != q_head) {
                packet p = {P_GREEDY, 0, 1460, 0, 0, now, 0};
                push(queue, &q_tail, p);
                q_bytes += 1460;
                inflight += 1460;
            }
        }

        /* ---- the link: one queue, its tail dropped (head=1: its oldest) ---- */
        while (q_bytes > buffer_kb * 1000 && q_head != q_tail) {
            int last = head_drop ? q_head : (q_tail + QUEUE - 1) % QUEUE;
            packet *p = &queue[last];
            if (p->kind == P_GREEDY) {
                inflight -= p->bytes;
                if (now > cut_until) { cwnd = cwnd / 2 > 4380 ? cwnd / 2 : 4380; ssthresh = cwnd; cut_until = now + 100000; }
            }
            q_bytes -= p->bytes;
            if (head_drop) q_head = (q_head + 1) % QUEUE;
            else q_tail = last;
        }
        q_wait = r->kbps > 0 ? q_bytes * 8 / r->kbps : 1000;
        police_credit += r->kbps / 8;
        if (police_credit > r->kbps * 12.5) police_credit = r->kbps * 12.5;  /* a bucket of 100 ms */
        if (link_free < now) link_free = now;
        while (q_head != q_tail && (police || (r->kbps > 0 && link_free < now + 1000))) {
            packet p = queue[q_head];
            q_head = (q_head + 1) % QUEUE;
            q_bytes -= p.bytes;
            if (police) {
                if (police_credit < p.bytes) continue;  /* a policer: over the rate = gone, no queue, no delay */
                police_credit -= p.bytes;
                link_free += 100;
            } else {
                link_free += (int64_t)(p.bytes * 8000.0 / r->kbps);
            }
            if (rnd() * 100 < r->up_loss) {
                if (p.kind == P_GREEDY) {
                    inflight -= p.bytes;
                    if (now > cut_until) { cwnd = cwnd / 2 > 4380 ? cwnd / 2 : 4380; ssthresh = cwnd; cut_until = now + 100000; }
                }
                continue;
            }
            if (clump) p.at = (link_free / (clump * 1000) + 1) * clump * 1000;
            else p.at = link_free;
            double way = p.kind == P_DOWN ? r->down : r->up;
            p.at += (int64_t)((way + fabs(normal()) * way * 0.03) * 1000);
            if (p.at < last_up_at && p.kind != P_DOWN) p.at = last_up_at + 1;  /* the order stays */
            if (p.kind == P_DOWN) {
                if (p.at < last_down_at) p.at = last_down_at + 1;
                last_down_at = p.at;
                push(downs, &d_tail, p);
            } else {
                last_up_at = p.at;
                push(air, &a_tail, p);
            }
        }

        /* ---- the station: what arrives ---- */
        while (a_head != a_tail && air[a_head].at <= now) {
            packet p = air[a_head];
            a_head = (a_head + 1) % QUEUE;
            if (p.kind == P_CROSS) continue;
            if (p.kind == P_GREEDY) {
                acks[k_tail].at = p.at + (int64_t)(r->down * 1000);
                acks[k_tail].bytes = p.bytes;
                k_tail = (k_tail + 1) % QUEUE;
                continue;
            }
            int again = p.kind == P_VIDEO && p.what == 9;
            ac_meter_packet(&meter, p.at, p.made, again ? AC_OTHER : p.kind == P_VIDEO ? AC_VIDEO : p.kind == P_SPARE ? AC_SPARE
                            : p.kind == P_TWO ? AC_CAMERA2 : AC_OTHER, (uint32_t)p.frame,
                            p.seq, p.bytes);
            if (p.kind == P_TELEMETRY) { if (n_dt < ROWS) d_tele[n_dt++] = (double)(p.at - p.made) / 1000; continue; }
            if (p.kind == P_TWO) { two_bits += p.bytes * 8.0; continue; }
            if (rtx && p.kind == P_VIDEO) ac_ask_packet(&asker, p.at, p.seq);
            if (again) {  /* has its own payload type: no loss and no jitter is told by it */
                if (kept[p.seq & 65535].got++) continue;
                frame *f = &fr[p.frame];
                f->got++;
                if (!f->whole && f->got + f->got_spares >= f->k) {
                    f->whole = p.at;
                    if (!f->state) f->state = 1;
                }
                if (f->whole) ac_ask_done(&asker, f->seq, f->seq + (uint32_t)f->k);
                continue;
            }
            if (p.kind == P_VIDEO) kept[p.seq & 65535].got = 1;
            if (p.kind == P_VIDEO && outage_back(&seen, p.at) && !gap_loss && have_top)
                for (int i = p.frame; i >= next_show && fr[i].seq + fr[i].k > top_seq + 1; i--) {
                    int64_t a = fr[i].seq > top_seq ? fr[i].seq : top_seq + 1LL, b = fr[i].seq + (int64_t)fr[i].k;
                    if (b > p.seq) b = p.seq;
                    if (b > a) fr[i].cut += (int)(b - a);
                }
            if (st_last_arrival && p.at - st_last_arrival > 300000) ping_bad_until = ms + 5000;
            st_last_arrival = p.at;
            frame *f = &fr[p.frame];
            if (p.kind == P_VIDEO) {
                f->got++;
                last_video = ms;
                double transit = (double)(p.at - p.made) / 1000, d = fabs(transit - last_transit);
                if (d < 10000) jitter += (d - jitter) / 16;
                last_transit = transit;
                if (!have_top || p.seq > top_seq) {
                    int run = have_top ? (int)(p.seq - top_seq - 1) : 0;
                    if (run && run < 3) fec_w_lost += run;  /* scattered (video_fec.BURST_RUN) */
                    fec_w_exp += run + 1;
                    top_seq = p.seq; have_top = 1;
                }
            } else {
                f->got_spares++;
            }
            if (!f->whole && f->got + f->got_spares >= f->k) {
                f->whole = p.at; f->state = 1;
                if (rtx) ac_ask_done(&asker, f->seq, f->seq + (uint32_t)f->k);
            }
            if (p.frame > data_seen) data_seen = p.frame;
        }
        /* The picture gate: a broken frame hides the next ones until a whole full frame, 1.5 s at most (FrameGate). */
        while (next_show < n_fr) {
            frame *f = &fr[next_show];
            if (f->state != 1) {
                int64_t newer = 0;
                for (int i = next_show + 1; i < n_fr && i <= next_show + 4; i++)
                    if (fr[i].got) { newer = fr[i].whole ? fr[i].whole : now; break; }
                if (data_seen > next_show + 4) newer = now - 1000000;
                if (!newer || now - newer < 15000) break;  /* its packets may still come */
                if (rtx && ac_ask_waits(&asker, now, rtx, f->seq, f->seq + (uint32_t)f->k)) break;  /* asked for again */
                f->state = 2;
                broken++;
                w_expected += f->k - f->cut > f->got ? f->k - f->cut : f->got; w_got += f->got;
                if (!hiding) { hiding = 1; hidden_since = now; }
                next_show++;
                continue;
            }
            w_expected += f->k; w_got += f->k;
            if (hiding && (f->idr || now - hidden_since > 1500000)) hiding = 0;
            if (!hiding) {
                f->shown = f->whole > last_shown ? f->whole : last_shown + 1;
                if (f->shown < now - 1000) f->shown = now;
                double limit = 2.5 * 1000 / fps > 200 ? 2.5 * 1000 / fps : 200, hole = (double)(f->shown - last_shown) / 1000;
                if (hole > limit) { freezes++; freeze_ms += hole; }
                last_shown = f->shown;
                shown++;
                shown_bits += f->bytes * 8.0;
                d_video[n_dv++] = (double)(f->shown - f->made) / 1000;
            }
            next_show++;
        }
        /* the station → the camera: the controls every 20 ms, the status request every 500 ms, the reports, a full frame asked */
        if (ms % 20 == 11) push(half ? queue : downs, half ? &q_tail : &d_tail, (packet){P_DOWN, 0, 130, 1, 0, now, 0}), q_bytes += half ? 130 : 0;
        if (rtx) {
            int n = ac_ask_take(&asker, now, (int)(ping > 0 ? ping : 100), rtx, asks[n_asks % 256].seq);
            if (n) {
                asks[n_asks % 256].n = n;
                int size = 70 + 4 * n;
                push(half ? queue : downs, half ? &q_tail : &d_tail, (packet){P_DOWN, 0, size, 5, (uint32_t)n_asks++, now, 0});
                q_bytes += half ? size : 0;
            }
            /* The camera: repeats are a fifth of the video at most, saved up for a quarter of a second. */
            again_room += main_total / 8.0 * AC_AGAIN_SHARE;
            if (again_room > main_total / 8.0 * AC_AGAIN_SHARE * 250) again_room = main_total / 8.0 * AC_AGAIN_SHARE * 250;
        }
        if (hiding && ms - asked_ms >= ask) {
            asked_ms = ms;
            push(half ? queue : downs, half ? &q_tail : &d_tail, (packet){P_DOWN, 0, 130, 2, 0, now, 0}); q_bytes += half ? 130 : 0;
        }
        if (ms % 1000 == 999) {
            int i = n_figs++ % 4096, lost = last_video < 0 || ms - last_video > 1000;
            figs[i].loss = w_expected ? (int)(10000.0 * (w_expected - w_got) / w_expected) : 0;
            figs[i].jit = (int)jitter;
            figs[i].ping = ms < ping_bad_until ? -1 : (int)ping;
            figs[i].lost = lost;
            figs[i].no = n_figs;
            figs[i].valid = shown > 0 || ms > 15000;
            w_expected = w_got = 0;
            /* the spares as today: the station's ReservePolicy, «Авто» */
            fec_hist[fec_i % 5] = fec_w_lost; fec_exp[fec_i % 5] = fec_w_exp; fec_i++;
            fec_w_lost = fec_w_exp = 0;
            int l = 0, e = 0;
            for (int j = 0; j < 5; j++) { l += fec_hist[j]; e += fec_exp[j]; }
            double pc = e ? 100.0 * l / e : 0;
            int want = l <= 0 ? 0 : pc >= 3 ? 25 : pc >= 1 ? 18 : 12;
            if (want >= st_pct) { st_pct = want; fec_quiet = 0; }
            else if (++fec_quiet, want > 0 ? fec_quiet >= 10 : fec_quiet >= 30) { st_pct = want; fec_quiet = 0; }
            else if (!want && fec_quiet >= 10 && st_pct > 12) st_pct = 12;
            fec_pct = st_pct; fec_sock = 0;
        }
        if (ms % 500 == 5) {
            packet p = {P_DOWN, 0, 160, 3, (uint32_t)n_figs, now, 0};
            push(half ? queue : downs, half ? &q_tail : &d_tail, p); q_bytes += half ? 160 : 0;
        }
        if (kind == C_NEW && ms % report_ms == 0 && ms) {
            ac_report rep = ac_meter_take(&meter, now);
            if (qp_known && n_fr) {
                double kbit = real_k / fps, fine = 24 + 6 * log2(300 / (kbit > 0.1 ? kbit : 0.1));
                rep.qp = fine < 12 ? 12 : fine > 48 ? 48 : (int)fine;
            }
            if (!link_known) rep.link_k = 0;
            sent_reports[n_reports % 1024] = rep;
            packet p = {P_DOWN, 0, 120, 4, (uint32_t)n_reports++, now, 0};
            push(half ? queue : downs, half ? &q_tail : &d_tail, p); q_bytes += half ? 120 : 0;
        }

        /* ---- the camera: what comes from the station ---- */
        for (int i = d_head; i != d_tail; i = (i + 1) % QUEUE) {
            packet *p = &downs[i];
            if (!half && !p->at) {
                if (rnd() * 100 < r->down_loss) p->at = -1;
                else {
                    p->at = p->made + (int64_t)((r->down + fabs(normal()) * r->down * 0.03) * 1000);
                    if (p->at < last_down_at) p->at = last_down_at + 1;
                    last_down_at = p->at;
                }
            }
        }
        while (d_head != d_tail && downs[d_head].at <= now) {
            packet p = downs[d_head];
            d_head = (d_head + 1) % QUEUE;
            if (p.at < 0) continue;
            if (p.what == 1 && p.made > newest_ctl) newest_ctl = p.made;
            int64_t over = ac_over_base(&down_base, p.at, p.at - p.made);
            if (down_over < 0 || over < down_over) down_over = over;
#ifndef NO_CONTROL
            if (p.what == 1 && kind == C_NEW) ac_control(&ctl, ms, (int)(over / 1000));
#endif
            if (p.what == 2 && now - key_asked >= 100000) { want_key = 1; key_asked = now; }
            if (p.what == 3) {
                last_heard = (int)ms;
                ping = (double)(p.at - p.made) / 1000 + r->up + q_wait;
                int i = ((int)p.seq + 4095) % 4096;
                if (p.seq) {
                    fig_loss = figs[i].loss; fig_jit = figs[i].jit; fig_ping = figs[i].ping; fig_lost = figs[i].lost;
                    fig_no = figs[i].no; fig_valid = figs[i].valid;
                }
            }
            if (p.what == 5 && ms >= pause_until && (kind != C_NEW || ac_may_repeat(&ctl))) {
                for (int i = 0; i < asks[p.seq % 256].n; i++) {
                    uint32_t q = asks[p.seq % 256].seq[i];
                    if (now - kept[q & 65535].made > 400000 || now - kept[q & 65535].again < 30000) continue;
                    if (again_room < kept[q & 65535].bytes) break;
                    again_room -= kept[q & 65535].bytes;
                    kept[q & 65535].again = now;
                    packet x = {P_VIDEO, kept[q & 65535].frame, kept[q & 65535].bytes, 9, q, now, 0};
                    push(queue, &q_tail, x);
                    q_bytes += x.bytes;
                    b_again += x.bytes;
                }
            }
            if (p.what == 4) {
                ac_report rep = sent_reports[p.seq % 1024];
                rep.down_ms = down_known && down_over >= 0 ? (int)(down_over / 1000) : -1;
                down_ms_seen = rep.down_ms;
                down_over = -1;
                ac_feed(&ctl, ms, &rep);
            }
        }

        /* how old the pilot's last command is, every 20 ms: a lost packet counts as well as a late one */
        if (ms % 20 == 0 && ms > 1000 && n_dc < ROWS) {
            d_ctl[n_dc++] = (double)(now - newest_ctl) / 1000;
            late_ctl += now - newest_ctl > 200000;
        }

        /* ---- how fast it gives way and comes back ---- */
        double sending = enc_k + two_k;
        if (mark == 1) {
            if (q_wait < 60 && sending < r->kbps) calm++; else calm = 0;
            if (calm >= 500) { give += (double)(ms - mark_t - 499); n_give++; mark = 0; }
        } else if (mark == 2) {
            double goal = 0.6 * (r->kbps < high ? r->kbps : high);
            if (sending >= goal) { come += (double)(ms - mark_t); n_back++; mark = 0; }
        }
        if (ms >= pause_until) sent_sum += enc_k; fps_sum += fps; sums++;
        if (log_f && ms % 100 == 0)
            fprintf(log_f, "%lld,%.0f,%.0f,%.0f,%d,%d,%.0f,%d,%.0f,%.0f,%.1f,%d,%d,%.0f\n", (long long)ms, r->kbps, enc_k, two_k, fps,
                    kind == C_NEW ? spares : st_pct, q_wait, kind == C_NEW ? ctl.out.why : au_reason, ctl.est, ctl.link,
                    ctl.loss, ctl.up_last, down_ms_seen, (double)(now - newest_ctl) / 1000);
    }
    if (out_end >= 0) back_ms += (double)(end / 1000 - out_end);
    if (pic_end >= 0) pic_ms += (double)(end / 1000 - pic_end);
    if (mark == 1) { give += (double)(end / 1000 - mark_t); n_give++; }
    if (mark == 2) { come += (double)(end / 1000 - mark_t); n_back++; }
    if (end - last_shown > 200000) { freezes++; freeze_ms += (double)(end - last_shown) / 1000; }
    double s = (double)end / 1e6;
    double v50 = pct(d_video, n_dv, 0.5), v95 = pct(d_video, n_dv, 0.95);
    printf("{\"kbps\": %.0f, \"fps\": %.1f, \"delay50\": %.0f, \"delay95\": %.0f, \"freezes\": %.2f, \"freezeMs\": %.0f, "
           "\"lostPct\": %.2f, \"telemetry95\": %.0f, \"telemetryLost\": %.2f, \"control95\": %.0f, \"give\": %.2f, "
           "\"come\": %.2f, \"writes\": %.1f, \"two\": %.0f, \"set\": %.0f, \"lowPct\": %.1f, \"pauses\": %d, "
           "\"back\": %.2f, \"picture\": %.2f, \"spare\": %.1f, \"again\": %.1f, \"controlLate\": %.2f, \"control50\": %.0f}\n",
           shown_bits / s / 1000, shown / s, v50, v95, freezes * 60 / s, freeze_ms * 60 / s,
           n_fr ? 100.0 * (n_fr - shown) / n_fr : 0, pct(d_tele, n_dt, 0.95), 100.0 * (tele_sent - n_dt) / (tele_sent ? tele_sent : 1),
           pct(d_ctl, n_dc, 0.95), n_give ? give / n_give / 1000 : -1, n_back ? come / n_back / 1000 : -1, writes * 60 / s,
           two_bits / s / 1000, sums ? sent_sum / sums : 0, low_ms * 0.1 / s, pauses, n_outs ? back_ms / n_outs / 1000 : -1,
           n_outs ? pic_ms / n_outs / 1000 : -1, b_video ? 100 * b_spare / b_video : 0, b_video ? 100 * b_again / b_video : 0,
           n_dc ? 100.0 * late_ctl / n_dc : 0, pct(d_ctl, n_dc, 0.5));
    free(acks);
    if (log_f) fclose(log_f);
    return 0;
}
