/* See auto_core.h. */
#include "auto_core.h"

#include <math.h>
#include <string.h>

#define AC_TARGET 0.85       /* of the measured speed: room for the packets' headers and an uneven frame */
#define AC_REPORT_OLD 1500   /* ms: no usable report this long = today's «Авто» goes on */
#define AC_SILENT 2200       /* ms: the station is gone (the owner's «1 А», VP_LINK_OUT_MS): the lowest at once */
#define AC_QUEUE 25          /* ms over the lowest: a queue… */
#define AC_QUEUE_BAD 60      /* …that is not waited for */
#define AC_NOISE 1.5         /* …and this much of the delay's own jumps, up to AC_QUEUE_BAD: they are no queue */
#define AC_MEM_MS 15000      /* a speed measured this long ago still says where to climb quickly… */
#define AC_MEM 0.5           /* …up to this much of it */
#define AC_ROUTE_MS 12       /* the way down later by this much too: not our queue */
#define AC_ROUTE_BIG 300     /* ms: no new route is this much longer, that is a queue */
#define AC_FREEZE_MAX 3000   /* ms: a route settles in this time, else it is a queue whatever the way down says */
#define AC_ROOM_MS 1000      /* ms: with room to spare a jump of the delay is waited out this long… */
#define AC_ROOM_WAIT 2.2     /* …room: the link's speed over what is sent; less, and a neighbour's download looks the same */
#define AC_ROOM 1.5          /* the same for a delay that came to stay */
#define AC_HUSH 400          /* ms without a report, or two whole reports if they are rarer, on a link nearly full: a queue is likely on the way… */
#define AC_CTL_MS 100        /* the commands are this late, or stopped after being late by… */
#define AC_CTL_RISE 40       /* …this, and the link was more than… */
#define AC_CTL_LINK 0.3      /* …this full: maybe they stand in our queue, empty it first. Well under AC_FILL: the link may be
                              * several times slower than when it was measured */
#define AC_CTL_OLD 3000      /* ms: longer than this it is no queue; the silence of the station answers it */
#define AC_CTL_TRY 1200      /* ms: late still, with nothing of ours on the way: it was not our queue… */
#define AC_CTL_NOT 60000     /* …and it is not tried again this long */
#define AC_FILL 0.5          /* the commands wait behind our frames: only so much of the link is filled… */
#define AC_FILL_WAIT 8       /* ms: a command that waits… */
#define AC_FILL_MANY 0.25    /* …this share of them… */
#define AC_FILL_MS 3000      /* …this long; the same time tells whether they wait less now */
#define AC_FILL_KEEP 120000  /* …and then it stays so this long */
#define AC_HUSH_LINK 0.75    /* …nearly full: this much of the measured speed */
#define AC_DEEP_MS 250       /* ms: so deep a queue is emptied first of all… */
#define AC_DEEP 0.02         /* …with this much of what arrives */
#define AC_TAILS 2           /* reports of late with frames' ends lost: the rate or its bursts, no trial needed */
#define AC_TAILS_MS 3000.0
#define AC_LINK_CUT 0.9      /* a slowing link: a notch under the target, not a new cut every second */
#define AC_SETTLE 700        /* ms from a cut to what it did: the encoder follows its bitrate in up to a second */
#define AC_GAP 120           /* ms without a packet: an outage, its losses say nothing of the rate */
#define AC_RAISE_EVERY 1000  /* ms between two raises: each write may cost a full frame */
#define AC_RAISE_BIG 1.5     /* a big one at once… */
#define AC_RAISE_LEAST 1.2  /* …a smaller one every AC_RAISE_SMALL ms, a trifle never */
#define AC_RAISE_SMALL 5000
#define AC_RAISE_TOP 2000    /* the last one, to the owner's highest */
#define AC_FPS_LATER 1500    /* ms from a lower bitrate to fewer frames */
#define AC_GROW_MS 300000.0  /* the losses are remembered about this long… */
#define AC_GROW_CLEAN 20000  /* ms without losses: free to climb; the ceiling is only remembered, for when they return */
#define AC_GROW_STEP 5000    /* …and looked at this often */
#define AC_GROW_MANY 40      /* lossy reports: fewer say nothing */
#define AC_GROW_SPREAD 0.05  /* …nor do they when about the same was sent all the time */
#define AC_GROW 0.85         /* 1 = twice the bitrate, twice as much arrives; under this the losses are the bitrate's */
#define AC_GROW_DOWN 0.7     /* then lower by steps… */
#define AC_GROW_UP 1.05      /* …and slowly up again when it is no longer so */
#define AC_GROW_LEAST 600    /* kbit/s: not lower for that alone */
#define AC_CALM 2000         /* ms without a queue before a rate that made one is tried again… */
#define AC_CALM_MAX 16000    /* …twice as long each time it fails there again */
#define AC_CALM_LOSS 20000   /* the same after losses that were the rate's fault: nothing warns there but the losses */
#define AC_CALM_LOSS_MAX 160000
#define AC_LOSS_TRY 3.0      /* % lost that is worth trying a lower bitrate */
#define AC_TRY_MS 2500
#define AC_RANDOM_MS 60000   /* the link loses by itself: no new try this long */
#define AC_QP_COARSE 40      /* coarser than this: fewer frames, each of them sharper */
#define AC_QP_FINE 32        /* finer than this: more frames */

#define AC_ASK_ORDER_US 5000   /* a hole may be only two packets changed over */
#define AC_ASK_HOLE_US 300000 /* a longer silence: a full frame, not its packets */

static double lower(double a, double b) { return a < b ? a : b; }
static double higher(double a, double b) { return a > b ? a : b; }

/* ---- the station's half ---- */

int64_t ac_over_base(ac_base *b, int64_t now_us, int64_t delay_us) {
    int64_t slot = now_us / 1000000;
    if (!b->n || slot - b->slot >= AC_BASE_N || slot < b->slot) {
        for (int i = 0; i < AC_BASE_N; i++) b->low[i] = INT64_MAX;
        b->n = 1;
    } else {
        for (int64_t s = b->slot + 1; s <= slot; s++) b->low[s % AC_BASE_N] = INT64_MAX;
    }
    b->slot = slot;
    int64_t *own = &b->low[slot % AC_BASE_N], low = INT64_MAX;
    if (delay_us < *own) *own = delay_us;
    for (int i = 0; i < AC_BASE_N; i++)
        if (b->low[i] < low) low = b->low[i];
    return delay_us - low;
}

void ac_meter_start(ac_meter *m) { memset(m, 0, sizeof *m); }

static void train_done(ac_meter *m, ac_train *t) {
    int64_t took = t->last_us - t->first_us;
    if ((t->packets >= 3 && took >= 200) || (t->packets == 2 && took >= 5000)) {  /* two packets: a slow link only */
        m->sum_bytes += t->bytes;
        m->sum_us += took;
    }
    t->packets = 0;
}

void ac_meter_packet(ac_meter *m, int64_t now_us, int64_t sent_us, int kind, uint32_t frame, uint32_t seq, int bytes) {
    if (!m->from_us) m->from_us = now_us;
    if (m->last_us && now_us - m->last_us > m->gap_us) m->gap_us = now_us - m->last_us;
    m->last_us = now_us;
    m->bytes += bytes;
    if (sent_us >= 0) {
        int64_t over = ac_over_base(&m->base, now_us, now_us - sent_us);
        if (!m->started || over < m->up_us) m->up_us = over;  /* the least of the report: no jitter in it */
        m->started = 1;
    }
    for (int i = 0; i < 2; i++)
        if (m->train[i].packets) m->train[i].since += bytes;
    if (kind == AC_OTHER) return;
    ac_train *t = &m->train[kind == AC_CAMERA2];
    if (!t->packets || frame != t->frame) {
        if (t->packets) train_done(m, t);
        t->frame = frame;
        t->first_us = t->last_us = now_us;
        t->bytes = t->since = 0;
        t->packets = 1;
    } else {
        t->bytes = t->since;  /* everything of ours between its first and its last packet */
        t->last_us = now_us;
        t->packets++;
    }
    if (kind == AC_SPARE && m->numbered && frame == m->last_frame) m->spares++;
    if (kind != AC_VIDEO) return;
    if (!m->numbered) m->next_seq = seq;
    m->numbered = 1;
    m->seen++;
    int32_t over = (int32_t)(seq - m->next_seq);
    if (over >= 0) {
        m->lost += over;
        if (over && frame != m->last_frame && !m->spares) m->tail += over;
        m->next_seq = seq + 1;
        if (frame != m->last_frame) m->spares = 0;
        m->last_frame = frame;
    } else if (m->lost > 0) {
        m->lost--;  /* only late */
        if (m->tail > m->lost) m->tail = m->lost;
    }
}

ac_report ac_meter_take(ac_meter *m, int64_t now_us) {
    ac_report r = {0};
    int64_t span = m->from_us ? now_us - m->from_us : 0;
    r.span_ms = (int)(span / 1000);
    r.expected = m->seen + m->lost;
    r.lost = m->lost;
    r.tail = m->tail;
    r.recv_k = span > 0 ? (int)(m->bytes * 8000 / span) : 0;
    r.link_k = m->sum_us > 0 ? (int)lower((double)m->sum_bytes * 8000 / (double)m->sum_us, 1e6) : 0;
    int64_t gap = m->last_us && now_us - m->last_us > m->gap_us ? now_us - m->last_us : m->gap_us;
    r.gap_ms = (int)(gap / 1000);
    r.up_ms = m->started ? (int)(m->up_us / 1000) : -1;
    r.down_ms = -1;
    m->from_us = now_us;
    m->gap_us = m->bytes = 0;
    m->seen = m->lost = m->tail = m->started = 0;
    m->sum_bytes = m->sum_us = 0;
    return r;
}

/* ---- repeats ---- */

static void hole_out(ac_asker *a, int i) { a->hole[i] = a->hole[--a->n]; }

void ac_ask_packet(ac_asker *a, int64_t now_us, uint32_t seq) {
    int32_t over = (int32_t)(seq - a->next);
    if (!a->started || over < -30000 || over > 30000) {
        a->started = 1;
        a->n = 0;
        over = 0;
        a->next = seq;
    }
    if (over < 0) {
        for (int i = 0; i < a->n; i++)
            if (a->hole[i].seq == seq) { hole_out(a, i); break; }
        return;
    }
    if (over && over + a->n <= AC_ASK_MAX && now_us - a->last_us < AC_ASK_HOLE_US)
        for (int32_t i = 0; i < over; i++) a->hole[a->n++] = (ac_hole){a->next + (uint32_t)i, now_us, 0};
    a->next = seq + 1;
    a->last_us = now_us;
}

void ac_ask_done(ac_asker *a, uint32_t from, uint32_t to) {
    for (int i = a->n - 1; i >= 0; i--)
        if ((int32_t)(a->hole[i].seq - from) >= 0 && (int32_t)(a->hole[i].seq - to) < 0) hole_out(a, i);
}

int ac_ask_take(ac_asker *a, int64_t now_us, int rtt_ms, int wait_ms, uint32_t *out) {
    int n = 0;
    for (int i = a->n - 1; i >= 0; i--) {
        ac_hole *h = &a->hole[i];
        if (now_us - h->missed_us > wait_ms * 1000LL) { hole_out(a, i); continue; }
        if (h->asked_us ? now_us - h->asked_us < (rtt_ms + 15) * 1000LL : now_us - h->missed_us < AC_ASK_ORDER_US) continue;
        h->asked_us = now_us;
        out[n++] = h->seq;
    }
    return n;
}

int ac_ask_waits(const ac_asker *a, int64_t now_us, int wait_ms, uint32_t from, uint32_t to) {
    for (int i = 0; i < a->n; i++)
        if ((int32_t)(a->hole[i].seq - from) >= 0 && (int32_t)(a->hole[i].seq - to) < 0 &&
            now_us - a->hole[i].missed_us <= wait_ms * 1000LL) return 1;
    return 0;
}

/* ---- the camera's half ---- */

void ac_split(int room, const ac_limits *lim, int *main_k, int *two_k) {
    if (lim->high2_k <= 0) {
        *two_k = 0;
        *main_k = room < lim->low_k ? lim->low_k : room > lim->high_k ? lim->high_k : room;
        return;
    }
    int low2 = lim->low2_k > lim->high2_k ? lim->high2_k : lim->low2_k;
    if (low2 < AC_LEAST2) low2 = AC_LEAST2;
    int one, two;
    if (lim->big2) {
        two = room - lim->low_k;
        if (two > lim->high2_k) two = lim->high2_k;
    } else {
        two = room - lim->high_k;
        if (two > lim->high2_k) two = lim->high2_k;
        if (two < low2) two = low2;
        if (room - two < lim->low_k) two = room - lim->low_k;
    }
    if (two < AC_LEAST2) two = AC_LEAST2;
    one = room - two;
    *main_k = one < lim->low_k ? lim->low_k : one > lim->high_k ? lim->high_k : one;
    *two_k = two;
}

static double most(const ac_ctl *c) { return c->lim.high_k + c->lim.high2_k; }
static double least(const ac_ctl *c) { return c->lim.low_k + (c->lim.high2_k > 0 ? AC_LEAST2 : 0); }

static void set_est(ac_ctl *c, double k) {
    c->est = higher(least(c), lower(most(c), k));
}

void ac_start(ac_ctl *c, const ac_limits *lim, int64_t now_ms, int proven_k) {
    memset(c, 0, sizeof *c);
    c->lim = *lim;
    c->now = now_ms;
    c->heard = -1;
    c->wrote = now_ms - AC_RAISE_EVERY;
    c->calm_since = now_ms;
    c->freeze_since = c->dead_since = c->queue_since = -1;
    /* Not the middle of the limits as au_start: the first frames measure the link, a jump follows in half a second. */
    set_est(c, proven_k > 0 ? proven_k : 1000);
    c->before = c->est;
    c->out.why = AC_START;
}

void ac_set_limits(ac_ctl *c, const ac_limits *lim) {
    c->lim = *lim;
    set_est(c, c->est);
}

void ac_switch(ac_ctl *c, int on) { c->on = on; }

int ac_usable(const ac_ctl *c, int64_t now_ms) { return c->on && c->have && now_ms - c->heard <= AC_REPORT_OLD; }

/* How much of the measured speed is filled. */
static double fill(const ac_ctl *c) { return c->shares ? AC_FILL : AC_TARGET; }

/* The measured speed: the middle one of the last three, up slowly, down quickly. */
static void link_note(ac_ctl *c, int k) {
    if (k <= 0) {
        if (c->link > 0 && c->now - c->link_at > 2000) {  /* too old to go by */
            c->link_mem = c->link;
            c->mem_at = c->link_at;
            c->link = c->link_n = 0;
        }
        return;
    }
    c->link_at = c->now;
    c->link_was[c->link_n % 3] = k;
    c->link_n++;
    double a = c->link_was[0], b = c->link_was[1], d = c->link_was[2], mid;
    if (c->link_n < 2) return;
    if (c->link_n == 2) mid = lower(a, b);
    else mid = higher(lower(a, b), lower(higher(a, b), d));
    c->link = c->link <= 0 ? mid : c->link + (mid - c->link) * (mid < c->link ? 0.6 : 0.3);
}

/* A rate the link did not carry: not over it for a while, longer when it is the same one again. */
static void failed_at(ac_ctl *c, double k, int by_loss) {
    int first = by_loss ? AC_CALM_LOSS : AC_CALM, top = by_loss ? AC_CALM_LOSS_MAX : AC_CALM_MAX;
    int again = c->fail_k > 0 && k > c->fail_k * 0.85 && k < c->fail_k * 1.18 && c->by_loss == by_loss;
    c->hold = again ? (c->hold * 2 < top ? c->hold * 2 : top) : first;
    c->fail_k = c->ceil = k;
    c->by_loss = by_loss;
    c->ceil_link = c->link;
    c->calm_since = c->now;
}

static void cut(ac_ctl *c, double to, int why) {
    if (to >= c->est) return;
    c->cut_from = c->est;
    set_est(c, to);
    c->cut_at = c->now;
    c->settle_until = c->now + AC_SETTLE;
    c->calm_since = c->now;
    c->out.why = why;
}

static void spares_note(ac_ctl *c, const ac_report *r) {
    /* The same steps as the station's (video_fec.LEVELS), one more for a really lossy link; down after 10 s. */
    int want = c->loss >= 8 ? 35 : c->loss >= 3 ? 25 : c->loss >= 1 ? 18 : c->loss > 0.05 || r->lost ? 12 : 0;
    if (c->tails >= 2 && want > 12) want = 12;  /* more packets at the end of each frame would be dropped too */
    if (want > c->lim.spares_max) want = c->lim.spares_max;
    if (want >= c->out.spares) {
        c->out.spares = want;
        c->spare_ms = c->now;
    } else if (c->now - c->spare_ms >= 10000) {
        c->out.spares = want;
        c->spare_ms = c->now;
    }
}

/* Does more arrive when more is sent? The sky takes its share of any bitrate: twice the bitrate, twice as much arrives. A
 * link that takes only so much gives the same whatever is sent. The slope between the two (of their logarithms, over the
 * lossy reports of the last minute) says which it is, also when half of the losses are the one and half the other: what
 * loss_trial, looking at two seconds, cannot tell. */
static void grow_note(ac_ctl *c, const ac_report *r) {
    if (r->lost <= 0 || r->lost >= r->expected || r->recv_k <= 0) return;
    double y = log(r->recv_k), x = y - log(1 - (double)r->lost / r->expected);
    c->grow_lost = c->now;
    c->grow_n += 1;
    c->grow_x += x;
    c->grow_y += y;
    c->grow_xx += x * x;
    c->grow_xy += x * y;
}

static void grow_watch(ac_ctl *c) {
    if (c->now - c->grow_at < AC_GROW_STEP) return;
    double keep = higher(0, 1 - (double)(c->now - c->grow_at) / AC_GROW_MS);
    c->grow_at = c->now;
    int follows = 0;
    double sent = 0;
    if (c->grow_n >= AC_GROW_MANY) {
        double n = c->grow_n, x = c->grow_x / n, spread = c->grow_xx / n - x * x;
        follows = spread > AC_GROW_SPREAD && c->grow_xy / n - x * c->grow_y / n < AC_GROW * spread;
        sent = exp(x);
    }
    /* They are forgotten with the time, also when no new ones come. */
    c->grow_n *= keep, c->grow_x *= keep, c->grow_y *= keep, c->grow_xx *= keep, c->grow_xy *= keep;
    if (follows) {
        double from = c->lossy_top > 0 ? c->lossy_top : lower(c->est, sent);
        c->lossy_top = higher(from * AC_GROW_DOWN, AC_GROW_LEAST);
    } else if (c->lossy_top > 0) {
        c->lossy_top *= AC_GROW_UP;
        if (c->lossy_top > most(c)) c->lossy_top = 0;
    }
}

static void trial_start(ac_ctl *c, double lost, double recv, double to) {
    c->trial = 1;
    c->trial_at = c->now;
    c->trial_from = c->est;
    c->recv = recv;
    c->trial_loss = lost;
    c->trial_lost = c->trial_seen = c->trial_recv = c->trial_ms = 0;
    cut(c, to, AC_DOWN_LOSS);
}

/* Losses without a queue: is it the rate (a policer, a buffer too short to show a delay) or the link itself? Tried once:
 * a third less for AC_TRY_MS. The losses gone, or as much arrives as before = it is the rate; else back to it. */
static void loss_trial(ac_ctl *c, const ac_report *r) {
    if (c->tails >= AC_TAILS && c->loss >= 2) {  /* the frames' ends, again and again: the rate or its bursts, no need to try */
        double fits = lower(r->recv_k, c->est);
        failed_at(c, fits * 0.95, 1);
        c->loss = c->tails = c->trial = 0;
        cut(c, fits * 0.85, AC_DOWN_LOSS);
        return;
    }
    if (!c->trial && c->by_loss && c->ceil > 0 && c->est >= c->ceil * 0.93 && c->loss >= 1) {
        /* The rate that lost before: no trial. A second and a third time in a row: maybe it is not the rate after all. */
        c->loss_steps = c->now - c->cut_at < 10000 ? c->loss_steps + 1 : 0;
        if (c->loss_steps < 2) {
            double fits = c->loss > 10 ? lower(r->recv_k, c->est) : c->est;  /* the link got slower: what arrives */
            failed_at(c, fits * 0.95, 1);
            c->loss = 0;
            cut(c, fits * 0.85, AC_DOWN_LOSS);
            return;
        }
        c->by_loss = c->loss_steps = 0;
        c->ceil = 0;
    }
    if (c->trial) {
        if (c->now - c->trial_at < 700) return;  /* the encoder is still on its way down */
        c->trial_lost += r->lost;
        c->trial_seen += r->expected;
        c->trial_recv += (double)r->recv_k * r->span_ms;
        c->trial_ms += r->span_ms;
        if (c->now - c->trial_at < AC_TRY_MS || c->trial_seen < 20) return;
        double now = 100.0 * c->trial_lost / c->trial_seen;
        c->trial = 0;
        double arrives = c->trial_recv / c->trial_ms;
        /* A link that takes only so much gives as much as before (the losses hit the frames' ends, the spares, first, so
         * their share alone says little); one that loses by itself gives a third less. */
        int gone = now < c->trial_loss * 0.4 && now < 1.5;
        if (gone || (c->trial_loss > 10 && arrives > c->recv * 0.85)) {  /* it was the rate */
            failed_at(c, gone ? lower(c->recv, c->trial_from) : arrives, 1);
            set_est(c, c->ceil * 0.9);
            c->loss = 0;
            c->settle_until = c->now + AC_SETTLE;
        } else {
            c->random_until = c->now + (c->trial_loss > 10 ? AC_RANDOM_MS / 4 : AC_RANDOM_MS);
            set_est(c, c->trial_from);
            c->out.why = AC_BACK;
        }
        return;
    }
    if (c->loss < AC_LOSS_TRY) {
        c->lossy_since = c->now;
        return;
    }
    int64_t lossy = c->now - c->lossy_since;
    if (lossy < 700) {
        c->pre_lost = c->pre_seen = c->trial_recv = c->trial_ms = 0;
        return;
    }
    c->pre_lost += r->lost;
    c->pre_seen += r->expected;
    c->trial_recv += (double)r->recv_k * r->span_ms;
    c->trial_ms += r->span_ms;
    if (lossy < 2200 || c->pre_seen < 20) return;
    double lost = 100.0 * c->pre_lost / c->pre_seen;
    c->lossy_since = c->now;
    if (lost < AC_LOSS_TRY) return;
    if (c->now < c->random_until && lost < 2 * c->trial_loss) return;
    if (c->est <= least(c) * 1.1) return;
    trial_start(c, lost, c->trial_recv / c->trial_ms, c->est * 0.67);
}

static void feed(ac_ctl *c, int64_t now_ms, const ac_report *r) {
    int64_t silent = c->heard >= 0 ? now_ms - c->heard : 0;
    c->now = now_ms;
    if (r->span_ms <= 0) return;
    if (r->up_ms < 0 && r->expected > 0) return;  /* an agent or a station that does not say when it was sent */
    c->have = 1;
    c->every = r->span_ms < 1000 ? r->span_ms : 1000;
    c->heard = now_ms;
    if (r->expected <= 0) {  /* the station is there, the video is not: half every second to the lowest */
        if (c->dead_since < 0) c->dead_since = now_ms;
        if (now_ms - c->dead_since >= 1000) {
            c->dead_since = now_ms;
            set_est(c, c->est * 0.5);
            c->out.why = AC_NO_VIDEO;
        }
        c->was_gap = 1;  /* telemetry came first: the next report tells the outage's hole as if it were loss */
        return;
    }
    int hushed = c->hushed;
    c->hushed = 0;
    if (hushed && r->up_ms - c->up_off < 60 && r->link_k > c->hush_from) set_est(c, c->hush_from);
    if (silent >= AC_SILENT || c->out.why == AC_NO_VIDEO || c->out.why == AC_NO_STATION) c->gone = 1;
    int back = c->gone;
    c->dead_since = -1;
    int up = r->up_ms - c->up_off;
    if (up < 0) c->up_off = r->up_ms > 0 ? r->up_ms : 0, up = 0;
    int gap = r->gap_ms >= AC_GAP && r->gap_ms > 2500 / (c->out.fps ? c->out.fps : 10);
    double jump = fabs((double)up - c->up_last);
    if (up < AC_ROUTE_BIG && !gap) c->noise += (lower(jump, 60) - c->noise) * lower(1, r->span_ms / 3000.0);
    double queue_ms = lower(AC_QUEUE_BAD, AC_QUEUE + AC_NOISE * c->noise);
    int rising = up > c->up_last + 3, falling = up < c->up_last * 0.9;

    /* A full queue drops its tail: no reason for spares, the cut below answers it, unless it is not ours and stays. */
    if (up < queue_ms) c->queue_since = -1;
    else if (c->queue_since < 0) c->queue_since = now_ms;
    int full = up >= queue_ms && (now_ms - c->queue_since < 2000 || up >= 150);
    int after = c->was_gap;  /* the first packet after an outage may be telemetry; the video's hole is told by the next report */
    c->was_gap = gap;
    /* The outage's own losses say nothing of the rate, but those before and after it do: the look at them waits, it does not
     * start anew, else a link that breaks every second or two is never looked at. */
    if (after || gap) c->lossy_since = c->lossy_since + (int64_t)higher(silent, r->span_ms);
    if (c->lossy_since > now_ms) c->lossy_since = now_ms;
    if (!gap && !full && !after) {
        double pct = r->expected > 0 ? 100.0 * r->lost / r->expected : 0, w = r->span_ms / 2000.0;
        c->tails *= 1 - lower(1, r->span_ms / AC_TAILS_MS);
        if (r->tail > 0 && r->tail * 2 >= r->lost) c->tails += 1;
        c->loss += (pct - c->loss) * (w > 1 ? 1 : w);
    }
    if (!gap && !full && !after) grow_note(c, r);
    grow_watch(c);
    if (!gap && !full && !c->trial) spares_note(c, r);

    double sent = c->out.main_k + c->out.two_k;
    int room = r->link_k > AC_ROOM * sent;
    /* Later, steadily, with room to spare and all of it arriving: the route is longer now, not a queue. */
    if (up < AC_ROUTE_MS || up >= 150 || !room || gap || r->lost || rising || r->recv_k < 0.8 * sent) {
        c->steady_since = now_ms;
    } else if (now_ms - c->steady_since >= 1000) {
        c->up_off += up;
        c->up_last = up = 0;
        c->queue_since = -1;
        c->steady_since = now_ms;
    }
    /* Of the two signs the link's speed is the stronger one; the way down says something only where the speed is not
     * known (REPORT_UA.md): a link full of our own packets may delay both ways. */
    int both = r->down_ms >= AC_ROUTE_MS && r->down_ms * 2.5 >= up && (!r->link_k || r->link_k > 1.3 * sent);
    int route = (r->link_k > AC_ROOM_WAIT * sent || both) && up >= AC_ROUTE_MS && up < AC_ROUTE_BIG;
    if (route && c->freeze_since < 0) c->freeze_since = now_ms;
    if (!route && up < queue_ms) c->freeze_since = -1;
    /* A medium shared by both directions (LTE, Wi-Fi) also grows both ways under our own load: what arrives is then the
     * link's whole speed and less than what is sent. That is no route. */
    int slower = r->link_k > 0 && r->link_k < c->est * 0.9 && c->link_last > 0 && c->link_last < c->est * 0.9;
    int choked = !gap && (slower || (r->recv_k < sent * 0.75 && up >= AC_QUEUE_BAD && rising));
    if (r->link_k > 0) c->link_last = r->link_k;
    /* Under queue_ms it is the delay's usual jumping: nothing is lowered for it, and the losses are looked at as ever. */
    if (route && up >= queue_ms && !choked && now_ms - c->freeze_since < (both ? AC_FREEZE_MAX : AC_ROOM_MS)) {
        c->up_last = up;
        c->out.why = AC_ROUTE;
        c->calm_since = now_ms - c->hold;  /* not our doing: nothing to wait for afterwards */
        return;
    }
    if (gap) {  /* an outage up to 1.5 s: the quality stays (owner 2026-12-11); its queue is let drain */
        c->up_last = up;
        c->settle_until = now_ms + 1000;
        c->cut_up = 10000;
        return;
    }
    link_note(c, r->link_k);
    if (back) {
        c->gone = 0;
        c->trial = 0;  /* what was measured before the silence says nothing of now */
        /* after a silence: what the link carried before, if the first frames say it still does */
        set_est(c, c->link > 0 ? lower(c->before, c->link * fill(c)) : c->before * 0.5);
        if (c->link <= 0 && c->link_was[0] > 0) set_est(c, higher(c->est, lower(c->before, c->link_was[0] * fill(c))));
        c->out.why = AC_BACK;
    }

    double goal = c->link > 0 ? c->link * fill(c) - c->lim.reserve_k : 0;
    if (up >= queue_ms) {
        c->calm_since = now_ms;
        int waits = now_ms < c->settle_until && up < c->cut_up + 50;
        if (!waits && c->cut_open && up > c->cut_up * 0.7 && !rising && r->recv_k > sent * 0.8 && up < 150) {
            /* The cut changed nothing and everything sent arrives: a longer route or somebody else's queue. */
            c->up_off += up;
            c->cut_open = 0;
            set_est(c, c->cut_from);
            c->out.why = AC_BACK;
            up = 0;
        } else if (!waits && !(falling && up < 400) && (rising || up >= AC_QUEUE_BAD)) {
            /* What arrives while a queue stands IS the link's speed (for us, whoever else is on it). */
            double drain = higher(0.25, 1.0 - up / 500.0);
            double to = r->recv_k * 0.9 * drain - c->lim.reserve_k;
            /* A neighbour that fills the queue itself (a TCP download) would push us to nothing: the frames still come as
             * quickly as the link is, so about a third stays ours. A link that got slower says so by the same figure. */
            if (r->link_k > 0) to = higher(to, r->link_k * 0.35);
            if (up >= AC_DEEP_MS) {  /* the pilot's commands may stand in it too: nearly nothing until it is gone */
                to = lower(to, r->recv_k * AC_DEEP);
                c->deep = 1;
            }
            if (up >= AC_QUEUE_BAD) c->link_mem = 0;
            if (to < c->est) failed_at(c, r->recv_k * 0.92, 0);
            c->cut_up = up;
            c->cut_open = 1;
            cut(c, to, AC_DOWN_QUEUE);
        }
        c->up_last = up;
        return;
    }
    c->up_last = up;
    c->cut_open = 0;
    if (c->deep && r->link_k > 0) {  /* empty again: at once to what the link carries now, not by doubling */
        c->deep = 0;
        double now = lower(r->link_k, c->link > 0 ? c->link : r->link_k) * fill(c) * AC_LINK_CUT - c->lim.reserve_k;
        if (c->ceil > 0) now = lower(now, c->ceil);
        if (now > c->est) set_est(c, now);
    }
    if (c->up_off && up < 5 && r->up_ms < c->up_off) c->up_off = r->up_ms;
    if (!after) loss_trial(c, r);
    if (c->trial || now_ms < c->settle_until) return;
    if (goal > 0 && c->est > goal * 1.05) {  /* the link got slower, seen before a queue */
        cut(c, goal * AC_LINK_CUT, AC_DOWN_LINK);
        return;
    }

    /* Up: to what was measured; under a rate that made a queue lately only by small steps. */
    double dt = r->span_ms / 1000.0;
    if (c->ceil > 0) {
        if (c->link > 0 && c->link < c->ceil_link) c->ceil_link = c->link;  /* it was still on its way down at the cut */
        int other = !c->by_loss && c->link > c->ceil_link * 1.4;  /* the link itself got faster */
        if (now_ms - c->calm_since >= c->hold || other) c->ceil *= 1 + (other ? 1.0 : 0.08) * dt;
        if (c->ceil > most(c) || (goal > 0 && c->ceil > goal * 1.3)) c->ceil = 0;
    }
    double top = most(c), was = c->est;
    if (goal > 0) top = lower(top, goal);
    if (c->ceil > 0) top = lower(top, c->ceil);
    if (c->lossy_top > 0 && now_ms - c->grow_lost < AC_GROW_CLEAN) {
        top = lower(top, c->lossy_top);
        if (c->est > top * 1.1) cut(c, top, AC_DOWN_LOSS);
    }
    int mem = goal <= 0 && c->link_mem > 0 && now_ms - c->mem_at < AC_MEM_MS && c->est < c->link_mem * AC_MEM;
    double speed = goal > 0 || mem ? 1.0 : 0.15;  /* measured: twice in a second; no frame long enough: feeling the way */
    int unsure = c->loss >= AC_LOSS_TRY && now_ms >= c->random_until;  /* losses, and it is not known yet of what */
    if (c->est < top && !unsure) set_est(c, lower(top, c->est * (1 + speed * dt)));
    c->before = c->est;
    if (c->est >= most(c)) c->out.why = AC_TOP;
    else if (c->est > was) c->out.why = AC_UP;
    else c->out.why = AC_HOLD;

    if (r->qp > 0) c->qp = c->qp > 0 ? c->qp + (r->qp - c->qp) * lower(1, dt) : r->qp;
}

void ac_feed(ac_ctl *c, int64_t now_ms, const ac_report *r) {
    double was = c->est;
    feed(c, now_ms, r);
    /* The report came the same late way as the commands: it tells of the link before the queue. Nothing is raised for it. */
    if (c->ctl_late && c->est > was) set_est(c, was);
}

/* The station's table (video_presets.FPS_FOR_KBPS): as many frames as this bitrate carries. */
static int table_fps(double k) { return k < 200 ? 10 : k < 400 ? 15 : k < 4096 ? 30 : 60; }

static int next_fps(int f, int way) {
    static const int steps[] = {5, 10, 15, 20, 25, 30, 45, 60, 90, 120};
    int n = (int)(sizeof steps / sizeof steps[0]);
    if (way > 0) {
        for (int i = 0; i < n; i++)
            if (steps[i] > f) return steps[i];
        return f;
    }
    for (int i = n - 1; i >= 0; i--)
        if (steps[i] < f) return steps[i];
    return f;
}

/* With the picture's coarseness known the table is only where it starts; without it, the table alone. */
static int frames_for(ac_ctl *c, double k) {
    int f = table_fps(k), now = c->out.fps;
    if (now && f > now && table_fps(k / 1.15) <= now) f = now;  /* just over a step of the table: not yet */
    if (c->qp > 0 && now) {
        int want = c->qp > AC_QP_COARSE ? -1 : c->qp < AC_QP_FINE ? 1 : 0;
        if (want != c->fps_qp) {
            c->fps_qp = want;
            c->qp_since = c->now;
        }
        f = now;
        if (want && c->now - c->qp_since >= (want < 0 ? 2000 : 4000)) {
            f = next_fps(now, want);
            c->qp_since = c->now;
        }
    }
    if (f < c->lim.low_f) f = c->lim.low_f;
    return f > c->lim.high_f ? c->lim.high_f : f;
}

int ac_may_repeat(const ac_ctl *c) { return !c->cut_open && !c->deep; }

void ac_control(ac_ctl *c, int64_t now_ms, int late_ms) {
    c->ctl_any = now_ms;
    c->ctl_ms = late_ms;
    c->ctl_slow += ((late_ms >= AC_FILL_WAIT) - c->ctl_slow) * 0.01;  /* 50 a second: the last two seconds */
    if (late_ms < AC_CTL_MS || !c->ctl_heard) c->ctl_heard = now_ms;
}

/* The commands stand in our own queue (one medium for both ways): each comes later than the one before. In an outage they
 * just stop, the last one was on time: nothing is changed for that, the picture's bitrate waits for it to end. */
static void ctl_watch(ac_ctl *c, int64_t now_ms) {
    if (!c->ctl_heard) return;
    int64_t still = now_ms - c->ctl_heard;
    int queued = c->ctl_ms >= AC_CTL_MS || (now_ms - c->ctl_any >= AC_CTL_MS && c->ctl_ms >= AC_CTL_RISE);
    if (!c->ctl_late) {
        if (still < AC_CTL_MS || still >= AC_CTL_OLD || !queued || now_ms < c->ctl_not_until) return;
        if (c->link <= 0 || c->est <= c->link * AC_CTL_LINK) return;
        c->ctl_late = 1;
        c->hushed = 0;
        c->ctl_from = c->est;
        c->ctl_since = now_ms;
        set_est(c, c->est * 0.05);
        c->out.why = AC_DOWN_QUEUE;
    } else if (still < 100) {  /* on time again: at once to what gets through now (ac_feed, deep) */
        c->ctl_late = 0;
        c->deep = 1;
        c->settle_until = now_ms;
    } else if (now_ms - c->ctl_since >= AC_CTL_TRY + c->ctl_ms && now_ms - c->heard < 500 && c->up_last < AC_QUEUE) {
        /* Our own way is empty (said by a report sent after the cut: it is as late as they are) and they are late all
         * the same: somebody else's queue, giving up the picture helps nothing. */
        c->ctl_late = 0;
        c->ctl_not_until = now_ms + AC_CTL_NOT;
        set_est(c, higher(c->est, c->ctl_from));
        c->out.why = AC_BACK;
    }
}

/* On a medium both ways share each command waits behind the frame that is going out: the fuller the link, the more of them.
 * The commands come before the picture, so half of the link stays free, if that is what helps them. */
static void fill_watch(ac_ctl *c, int64_t now_ms) {
    if (c->shares == 1 && now_ms - c->shares_at >= 2 * AC_FILL_MS) {
        c->shares = c->ctl_slow < c->shares_was * 0.6 ? 2 : 0;
        if (!c->shares) c->shares_not_until = now_ms + AC_CTL_NOT;
    }
    if (c->shares == 2 && now_ms - c->shares_at >= AC_FILL_KEEP) c->shares = 0;  /* another network by now? */
    if (c->shares || c->ctl_slow < AC_FILL_MANY || c->link <= 0 || c->est < c->link * AC_FILL || now_ms < c->shares_not_until) {
        c->slow_since = now_ms;
    } else if (now_ms - c->slow_since >= AC_FILL_MS) {
        c->shares = 1;
        c->shares_was = c->ctl_slow;
        c->shares_at = now_ms;
    }
}

const ac_out *ac_tick(ac_ctl *c, int64_t now_ms) {
    c->now = now_ms;
    ctl_watch(c, now_ms);
    fill_watch(c, now_ms);
    if (c->have && now_ms - c->heard >= AC_SILENT) {
        c->est = least(c);
        c->out.why = AC_NO_STATION;
    }
    int hush = 2 * c->every > AC_HUSH ? 2 * c->every : AC_HUSH;
    if (c->have && !c->hushed && now_ms - c->heard >= hush && c->link > 0 && c->est > c->link * AC_HUSH_LINK) {
        c->hushed = 1;
        c->hush_from = c->est;
        set_est(c, c->est * 0.6);
        c->out.why = AC_DOWN_QUEUE;
    }
    if (c->hushed == 1 && now_ms - c->heard >= hush * 3 / 2) {  /* still nothing: the queue is deep */
        c->hushed = 2;
        c->deep = 1;
        set_est(c, c->hush_from * 0.1);
        c->out.why = AC_DOWN_QUEUE;
    }
    int one, two, was = c->out.enc_k;
    ac_split((int)c->est, &c->lim, &one, &two);
    /* The spares' real share: a frame of few packets gets relatively more (uhagent.c vp_share). */
    int f = c->out.fps ? c->out.fps : table_fps(one);
    int k = one * 1000 / 8 / f / 1400 + 1, m = c->out.spares ? (k * c->out.spares + 99) / 100 : 0;
    double share = lower(0.35, (double)m / (k + m));
    int enc = (int)(one * (1 - share));
    /* One raise a second, none for a trifle; down at once. */
    int down = enc < was * 0.9 || c->out.main_k > c->lim.high_k || (enc < was && (c->out.why == AC_DOWN_QUEUE || c->out.why == AC_DOWN_LOSS));
    int64_t since = now_ms - c->wrote;
    int raise = (since >= AC_RAISE_EVERY && enc >= was * AC_RAISE_BIG) ||
                (since >= AC_RAISE_SMALL && enc >= was * AC_RAISE_LEAST) ||
                (since >= AC_RAISE_TOP && one >= c->lim.high_k && enc > was);
    if (!was || down || raise) {
        c->out.enc_k = enc;
        c->out.main_k = one;
        c->wrote = now_ms;
        c->out.writes++;
    }
    if (!c->out.two_k || two < c->out.two_k * 0.95 || two >= c->out.two_k * AC_RAISE_LEAST ||
        two == c->lim.high2_k || !two || c->out.two_k > c->lim.high2_k)
        c->out.two_k = two;
    int fps = frames_for(c, c->out.enc_k);
    /* Each of the two may cost a full frame. Fewer frames at the moment of the cut make that one bigger just when it stands
     * in the pilot's way (the encoder still gives the old bitrate, over fewer frames): the bitrate first, the frames then. */
    if (fps < c->out.fps && c->out.fps <= c->lim.high_f && now_ms - c->wrote < AC_FPS_LATER) fps = c->out.fps;
    if (fps != c->out.fps) {
        if (c->out.fps && now_ms - c->wrote) c->out.writes++;
        c->out.fps = fps;
    }
    return &c->out;
}
