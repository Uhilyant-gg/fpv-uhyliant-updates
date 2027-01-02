/* Unit tests of «Авто» on the camera (owner 2026-12-15: presets and «Авто» run ON THE CAMERA). The agent's own C
 * code, built for the host (src/app/test_agent_auto_loop.py builds and runs this): uhagent.c is included whole with
 * its main renamed, so these tests drive the very functions the camera runs, second by second, without Waybeam or a
 * station. Each check prints its line; the exit code is the number of failures. */
#define main uhagent_main
#include "uhagent.c"
#undef main

static int failures = 0;

#define CHECK(name, cond)                                                                        \
    do {                                                                                         \
        int ok_ = (cond);                                                                        \
        printf("%s %s (kbps %d fps %d reason %d)\n", ok_ ? "ok  " : "FAIL", name, au_kbps, au_fps, \
               au_reason);                                                                       \
        if (!ok_) failures++;                                                                    \
    } while (0)

enum { W = 1280, H = 720 };

/* A fresh «Авто» at the defaults (100…6144 kbit/s, 10…60 frames, ping ≤150 ms, the middle reaction). */
static void fresh(int kbps) {
    lim_min_k = 100; lim_max_k = 6144; lim_min_f = 10; lim_max_f = 60; lim_delay = 150; lim_react = 1;
    sensor_fps = 0;
    au_good_k = au_good_f = 0;
    au_fail_k = au_fail_last_k = au_fail_hold = au_ep_steps = 0;
    au_since_fail = AU_FAIL_MEMORY;
    th_back = th_main = 0;
    th_big = th_big_raw = th_cap = 0;
    th_big_heard_ms = -1;
    th_big_since_ms = 0;
    pip_cap_ok = pip_auto = pip_full = pip_low = 0;
    mc_kbps = au_trip = 0;
    au_high_was = au_raise = au_raise_from = th_keep1 = 0;
    au_start(kbps, 30, W, H);
    au_kbps = kbps;
    au_fps = fps_ceiling(kbps, lim_min_f, 60);
    au_fast = 0;
    au_target = 0;
}

static void figures(int loss100, int ping, int lost) {
    rep_valid = 1;
    rep_lost = lost;
    rep_loss100 = loss100;
    rep_jitter = 1;
    rep_ping = ping;
    au_second(W, H);
}

static void clean(int n) { for (int i = 0; i < n; i++) figures(0, 20, 0); }

static void test_video_lost_steps_down_step_by_step(void) {
    fresh(4096);
    clean(12); /* a clean link (au_clean_run) at 4096 */
    int start = au_kbps;
    figures(0, 20, 1);
    figures(0, 20, 1);
    CHECK("video lost 2 s (a Starlink handover is ≤1.1 s): nothing changes", au_kbps == start);
    figures(0, 20, 1);
    CHECK("video lost 3 s: one step down, reason «no video»", au_kbps < start && au_kbps > lim_min_k &&
          au_reason == AR_NO_VIDEO && au_trend == 1);
    int first = au_kbps;
    figures(0, 20, 1);
    CHECK("the next second: no second step yet (one step every 2 s)", au_kbps == first);
    figures(0, 20, 1);
    CHECK("5 s: the second step", au_kbps < first);
    for (int i = 0; i < 60; i++) figures(0, 20, 1);
    CHECK("a minute lost: at the lowest limits, never under, video never stopped", au_kbps == lim_min_k &&
          au_fps == lim_min_f && au_kbps > 0);
}

static void test_figures_back_climb_quickly(void) {
    fresh(4096);
    clean(12);
    au_good_note(); /* the clean rate proven */
    int proven = au_kbps;
    for (int i = 0; i < 20; i++) figures(0, 20, 1);
    int low = au_kbps;
    figures(0, 20, 0);
    CHECK("figures again: the quick climb is on, the reason cleared", au_fast == 1 && au_reason != AR_NO_VIDEO);
    for (int i = 0; i < 3; i++) figures(0, 20, 0);
    CHECK("4 clean seconds: back at the proven rate (×2 a second)", low < proven / 4 && au_kbps == proven);
}

static void test_figures_stop(void) {
    fresh(3072);
    clean(5);
    int start = au_kbps;
    au_quiet_second(AR_NO_FIGURES, W, H);
    au_quiet_second(AR_NO_FIGURES, W, H);
    CHECK("figures stopped 2 s: nothing changes", au_kbps == start);
    au_quiet_second(AR_NO_FIGURES, W, H);
    CHECK("figures stopped 3 s: one step down, reason «no figures»", au_kbps < start && au_reason == AR_NO_FIGURES);
}

static void test_handover_forgiven_loss_kept(void) {
    fresh(4096);
    clean(12);
    int start = au_kbps;
    figures(0, 20, 1); /* the handover: the video paused under a second */
    figures(1400, 20, 0);
    figures(1080, 20, 0);
    figures(350, 20, 0);
    clean(3);
    CHECK("a Starlink handover (1 s lost, 3 lossy seconds) is forgiven", au_kbps == start);
    for (int i = 0; i < 6; i++) figures(1000, 20, 0);
    CHECK("losses 10 % for 6 s: steps down", au_kbps < start && au_reason == AR_DOWN && (au_why & 2));
}

/* The station up to 2.1.54 counts an outage's missing packets as loss in the second the video returns in. */
static void test_an_outages_own_packets_are_no_loss(void) {
    fresh(4096);
    clean(12);
    au_good_note();
    int proven = au_kbps;
    for (int i = 0; i < 9; i++) figures(0, 20, 1);
    int low = au_kbps;
    figures(9200, 20, 0);
    CHECK("the return second at 92 % loss: the quick climb goes on, no step", au_fast == 1 && au_kbps == low);
    clean(3);
    CHECK("…and 3 clean seconds later it is back", low < proven && au_kbps == proven);
    for (int i = 0; i < 9; i++) figures(0, 20, 1);
    low = au_kbps;
    figures(9200, 20, 0);
    figures(1000, 20, 0);
    CHECK("real loss in the next second ends the quick climb", au_fast == 0);
    for (int i = 0; i < 5; i++) figures(1000, 20, 0);
    CHECK("…and steps down as usual", au_kbps < low && au_reason == AR_DOWN);
    /* A link that comes and goes every other second, the quick reaction: only one figure in four is forgiven. */
    fresh(4096);
    lim_react = 2;
    clean(3);
    int start = au_kbps;
    for (int i = 0; i < 8; i++) { figures(0, 20, 1); figures(6000, 20, 0); }
    CHECK("a link that comes and goes still steps down", au_kbps < start);
    fresh(4096);
    clean(12);
    figures(0, 20, 1);
    figures(0, 400, 0);
    CHECK("the ping of that second is not forgiven", au_bad == 1);
}

static void test_ping_and_limits(void) {
    fresh(2048);
    clean(12);
    for (int i = 0; i < 4; i++) figures(0, 400, 0);
    CHECK("ping 400 ms over the 150 limit: steps down, why = ping", au_kbps < 2048 && (au_why & 1));
    lim_max_k = 512;
    figures(0, 20, 0);
    CHECK("the pilot lowered the top limit: inside it at once", au_kbps <= 512 && au_reason == AR_LIMITS);
    CHECK("bitrate and frames together: ≤512 kbit/s carries ≤30 frames", au_fps <= 30);
}

static void test_heat(void) {
    int k = 4000, f = 60;
    heat_cap(1, 100, &k, &f);
    CHECK("warm: bitrate −25 %, ≤30 frames", k == 3000 && f == 30);
    k = 4000; f = 60;
    heat_cap(2, 100, &k, &f);
    CHECK("hot: bitrate −50 %", k == 2000 && f == 30);
    k = 120; f = 10;
    heat_cap(2, 100, &k, &f);
    CHECK("hot never under the pilot's lowest", k == 100 && f == 10);
    CHECK("heat level rises at 90 °C, falls only 5 °C under", heat_next(0, 905, 900, 1000) == 1 &&
          heat_next(1, 870, 900, 1000) == 1 && heat_next(1, 849, 900, 1000) == 0);
    CHECK("an unknown temperature changes nothing", heat_next(2, 0x7FFF, 900, 1000) == 2);
}

static void test_fps_table(void) {
    CHECK("frames for a bitrate: 100 → 10, 300 → 15, 2000 → 30, 5000 → 60",
          fps_ceiling(100, 5, 60) == 10 && fps_ceiling(300, 5, 60) == 15 && fps_ceiling(2000, 5, 60) == 30 &&
          fps_ceiling(5000, 5, 60) == 60);
}

/* Owner decision A (2026-12-16): the USB device's second stream gives way FIRST on a weak link — bitrate, then frames,
 * then a pause — the main video's bitrate stays; back by itself once the link is clean and the main video proven. */
static void test_second_stream_yields_first(void) {
    fresh(4096);
    clean(12);
    au_good_note();
    usb_th_on = 1;
    th_level = TH_LEVEL_TOP;
    int start = au_kbps, seen[4] = {0, 0, 0, 0}, main_moved = 0, secs = 0;
    while (th_level > 0 && secs < 60) {
        figures(1000, 20, 0);
        secs++;
        seen[th_level] = 1;
        if (au_kbps != start) main_moved = 1;
    }
    CHECK("losses: the second stream steps 3 → 2 → 1 → paused, the main video stays meanwhile",
          th_level == 0 && seen[2] && seen[1] && !main_moved && au_reason == AR_SECOND_DOWN);
    for (int i = 0; i < 4; i++) figures(1000, 20, 0);
    CHECK("the second stream paused: now the main video steps down", au_kbps < start && au_reason == AR_DOWN);
    for (int i = 0; i < 9; i++) figures(0, 20, 0);
    CHECK("clean 9 s: the second stream not back yet", th_level == 0);
    for (int i = 0; i < 80; i++) figures(0, 20, 0);
    CHECK("clean long enough: the second stream back to its full level", th_level == TH_LEVEL_TOP);
    fresh(4096);
    clean(12);
    th_level = TH_LEVEL_TOP;
    start = au_kbps;
    for (int i = 0; i < 3; i++) figures(0, 20, 1);
    CHECK("video lost 3 s: the second stream gives way first here too", th_level == 2 && au_kbps == start);
    usb_th_on = 0;
    th_level = TH_LEVEL_TOP;
    fresh(4096);
    clean(12);
    start = au_kbps;
    for (int i = 0; i < 6; i++) figures(1000, 20, 0);
    CHECK("no second stream: the main video steps down as before", au_kbps < start && au_reason == AR_DOWN);
}

/* Owner 2026-12-24: after an outage camera 2 comes back with the main video, not 12–18 s later; a link that is really
 * bad keeps the usual wait. */
static void test_second_stream_back_after_an_outage(void) {
    int secs;
    fresh(4096);
    clean(12);
    au_good_note();
    usb_th_on = 1;
    th_level = TH_LEVEL_TOP;
    for (int i = 0; i < 15; i++) au_quiet_second(AR_NO_FIGURES, W, H);
    CHECK("15 s without figures: the second stream at its least", th_level == 0);
    int main_first = 1;
    for (secs = 0; th_level < TH_LEVEL_TOP && secs < 60; secs++) {
        clean(1);
        if (th_level > 0 && au_kbps < 4096) main_first = 0;
    }
    CHECK("back at its full level within 10 clean seconds", secs <= 10);
    CHECK("and only after the main video", main_first);
    fresh(4096);
    clean(12);
    au_good_note();
    th_level = TH_LEVEL_TOP;
    for (int i = 0; i < 9; i++) au_quiet_second(AR_NO_FIGURES, W, H);
    clean(1);
    figures(1000, 20, 0); /* the outage's own lost packets, counted a second late */
    clean(40);
    CHECK("one bad second right after it: no harm", th_level == TH_LEVEL_TOP);
    fresh(4096);
    clean(12);
    au_good_note();
    th_level = TH_LEVEL_TOP;
    while (th_level > 1) figures(1000, 20, 0); /* the link itself is weak: level 1 */
    for (int i = 0; i < 7; i++) au_quiet_second(AR_NO_FIGURES, W, H);
    clean(9);
    CHECK("a weak link, then an outage: quickly back only to the level it had", th_level == 1);
    fresh(4096);
    clean(12);
    au_good_note();
    th_level = TH_LEVEL_TOP;
    for (int i = 0; i < 9; i++) au_quiet_second(AR_NO_FIGURES, W, H);
    while (th_level < 2) clean(1);
    while (th_level > 1) figures(1000, 20, 0);
    clean(9);
    CHECK("losses on the way back: the usual wait again", th_level == 1);
    usb_th_on = 0;
    th_level = TH_LEVEL_TOP;
}

/* Owner 2026-12-16: the second stream first, then the main video's bitrate and frames, then the main video pauses; the
 * telemetry and the controls go last. */
static void test_main_video_pauses_last(void) {
    fresh(4096);
    clean(12);
    usb_th_on = 1;
    th_level = TH_LEVEL_TOP;
    au_pause_req = 0;
    au_lowest_run = 0;
    int order_ok = 1, secs = 0, paused_at = -1;
    while (secs < 200 && paused_at < 0) {
        figures(1000, 20, 0);
        secs++;
        if (au_pause_req) paused_at = secs;
        if (th_level > 0 && au_kbps < 4096) order_ok = 0;  /* the main video moved before the second stream paused */
        if (au_pause_req && (th_level || au_kbps != lim_min_k || au_fps != lim_min_f)) order_ok = 0;
    }
    CHECK("losses: second stream → main bitrate/frames → only at the lowest the main video pauses",
          paused_at > 0 && order_ok && au_reason == AR_PAUSE && th_level == 0);
    au_pause_req = 0;
    figures(1000, 20, 0);
    CHECK("right after a pause: no second pause at once", !au_pause_req);
    for (int i = 0; i < 8 && !au_pause_req; i++) figures(1000, 20, 0);
    CHECK("still losing a few seconds later: paused again (each pause short)", au_pause_req == 1);
    au_pause_req = 0;
    fresh(100);
    au_lowest_run = 0;
    for (int i = 0; i < 30; i++) {
        rep_valid = 1; rep_lost = 0; rep_loss100 = 0; rep_jitter = 60; rep_ping = 20;
        au_second(W, H);
    }
    CHECK("uneven arrival alone at the lowest: never a pause", !au_pause_req);
    for (int i = 0; i < 4; i++) figures(1000, 20, 0);
    figures(0, 20, 0);
    for (int i = 0; i < 4; i++) figures(1000, 20, 0);
    CHECK("a clean second between: the count starts again (no pause yet)", !au_pause_req);
    fresh(100);
    au_lowest_run = 0;
    for (int i = 0; i < 12 && !au_pause_req; i++) figures(0, 400, 0);
    CHECK("ping far over the limit at the lowest: the main video pauses too", au_pause_req == 1);
    au_pause_req = 0;
    usb_th_on = 0;
    th_level = TH_LEVEL_TOP;
}

static void bad_jitter(int jitter) {
    rep_valid = 1; rep_lost = 0; rep_loss100 = 0; rep_jitter = jitter; rep_ping = 20;
    au_second(W, H);
}

/* Audit 2.1.37 Є: the quality flipped down and up. A rate the link could not carry is climbed back to only after a
 * clean wait, twice as long each time it fails there again; the way down is as quick as before. */
static void test_calm_climb_back_to_a_rate_that_failed(void) {
    fresh(4096);
    clean(5);
    for (int i = 0; i < 2; i++) figures(400, 20, 0);
    CHECK("losses 4 % for 2 s: one step down from 4096 at once (not slower than before)",
          au_kbps < 4096 && au_reason == AR_DOWN && au_fail_k == 4096 && au_fail_hold == AU_HOLD_FIRST);
    int near = (int)(4096 * AU_FAIL_NEAR), secs = 0, held_seen = 0;
    while (au_kbps < near && secs < 600) {
        figures(0, 20, 0);
        secs++;
        if (au_reason == AR_HOLD) held_seen = 1;
    }
    CHECK("back near the rate that failed only after its wait (a minute clean), «тримаю» said meanwhile",
          au_kbps >= near && secs >= AU_HOLD_FIRST && held_seen);
    for (int i = 0; i < 5; i++) figures(400, 20, 0); /* a clean link forgives 3 lossy seconds (a handover) */
    CHECK("failed there again: down, the next wait twice as long", au_kbps < near && au_fail_hold == 2 * AU_HOLD_FIRST);
    near = (int)(au_fail_k * AU_FAIL_NEAR);
    secs = 0;
    while (au_kbps < near && secs < 900) { figures(0, 20, 0); secs++; }
    CHECK("the second time: back only after two clean minutes", au_kbps >= near && secs >= 2 * AU_HOLD_FIRST);
    for (int i = 0; i < 12; i++) figures(0, 20, 0);
    CHECK("clean at it long enough: proven, the gate is open", au_fail_k == 0);
}

static void test_one_episode_names_one_failed_rate(void) {
    fresh(4096);
    clean(5);
    for (int i = 0; i < 8; i++) figures(1000, 20, 0);
    CHECK("a long lossy episode: several steps down, the failed rate is the first one", au_kbps < 2048 &&
          au_fail_k == 4096 && au_fail_hold == AU_HOLD_FIRST);
    int low = au_kbps;
    for (int i = 0; i < 25; i++) figures(0, 20, 0);
    CHECK("under the failed rate the climb is the usual one (no wait)", au_kbps > low);
}

static void test_jitter_alone_needs_longer(void) {
    fresh(2048);
    for (int i = 0; i < 3; i++) bad_jitter(40);
    CHECK("uneven arrival alone 3 s (lags the rate by seconds): no step yet", au_kbps == 2048);
    bad_jitter(40);
    CHECK("uneven arrival alone 4 s: one step down", au_kbps < 2048 && (au_why & 4));
    fresh(2048);
    for (int i = 0; i < 2; i++) figures(400, 20, 0);
    CHECK("losses still step after 2 s", au_kbps < 2048 && (au_why & 2));
}

static void test_middle_band_keeps_the_count(void) {
    fresh(2048);
    figures(300, 20, 0);
    figures(100, 20, 0); /* 1 %: neither bad nor clean */
    figures(300, 20, 0);
    CHECK("losses 3 %, 1 %, 3 %: steps down (no hiding between the thresholds)", au_kbps < 2048 && au_reason == AR_DOWN);
    fresh(2048);
    figures(300, 20, 0);
    figures(0, 20, 0);
    figures(300, 20, 0);
    CHECK("a clean second between: the count starts again", au_kbps == 2048);
    fresh(2048);
    bad_jitter(40);
    bad_jitter(40);
    figures(100, 20, 0);
    CHECK("a middle-band second never steps by itself", au_kbps == 2048);
}

/* Each numbered station second judged once, in order, however many status requests carry it. */
static void test_numbered_seconds_once_each(void) {
    rep_q_n = 0; rep_last_no = -1; rep_count = 0;
    vp_report_numbered(7, 400, 3, 20, 0);
    vp_report_numbered(7, 400, 3, 20, 0); /* the same second in the next request */
    vp_report_numbered(7, 400, 3, 20, 0); /* and on another path */
    CHECK("the same number three times: kept once", rep_q_n == 1 && rep_count == 1);
    vp_report_numbered(8, 0, 2, 25, 0);
    CHECK("the next number: kept after it", rep_q_n == 2);
    CHECK("taken in order", vp_report_next() && rep_loss100 == 400 && vp_report_next() && rep_loss100 == 0 &&
          rep_ping == 25 && !vp_report_next());
    for (int i = 0; i < 6; i++) vp_report_numbered(20 + i, i, 1, 20, 0);
    CHECK("ticks stalled: the newest REP_QUEUE kept", rep_q_n == REP_QUEUE && vp_report_next() && rep_loss100 == 2);
    rep_q_n = 0;
    vp_report_numbered(0, 0, 1, 20, 0);
    vp_report_numbered(1, 0, 1, 20, 1);
    CHECK("the station's «video lost» rides with its own second", vp_report_next() && !rep_lost && vp_report_next() &&
          rep_lost == 1);
    rep_q_n = 0; rep_last_no = -1; rep_lost = 0;
}

/* Bench 2.1.44 bug 4: after a camera restart the station waits a few seconds for its first picture; a clean link must
 * not be stepped down for that, and a quiet step of the second stream must not keep the quick climb from starting. */
static void test_restart_waits_for_the_first_picture(void) {
    fresh(640);
    for (int i = 0; i < 6; i++) figures(0, 20, 1); /* the station: video lost (no picture yet) */
    for (int i = 0; i < 4; i++) au_quiet_second(AR_NO_FIGURES, W, H); /* then «waiting for the first full frame» */
    CHECK("camera just started, the station has no picture yet (10 s): nothing lowered", au_kbps == 640);
    fresh(640);
    for (int i = 0; i < AU_START_GRACE + 4; i++) figures(0, 20, 1);
    CHECK("the video never reaches the station: after the grace it is stepped down as usual", au_kbps < 640 &&
          au_reason == AR_NO_VIDEO);
    fresh(640);
    clean(3);
    usb_th_on = 1;
    th_level = TH_LEVEL_TOP;
    for (int i = 0; i < 3; i++) au_quiet_second(AR_NO_FIGURES, W, H);
    CHECK("figures stop in flight: the second stream gives way first", th_level == TH_LEVEL_TOP - 1 && au_kbps == 640);
    figures(0, 20, 0);
    CHECK("figures again: the quick climb starts though only the second stream stepped", au_fast == 1);
    usb_th_on = 0;
    th_level = TH_LEVEL_TOP;
}

/* What each camera has now: the total divided as vp_loop does it. */
static int two(void) { return th_two(au_kbps); }
static int one(void) { return au_kbps - two(); }

/* A link of `room` kbit/s for both cameras: over it the station sees losses. One second of it, n times; the lossy ones. */
static int link_of(int room, int n) {
    int bad = 0;
    for (int i = 0; i < n; i++) { int over = au_kbps > room; bad += over; figures(over ? 500 : 0, 20, 0); }
    return bad;
}

/* Camera 1 on an «Авто» of low1…high1, camera 2 on one of low2…high2 (what its picture can use already in high2). */
static void both(int low1, int high1, int low2, int high2) {
    fresh(high1);
    lim_min_k = low1; lim_max_k = high1; th_level = TH_LEVEL_TOP;
    usb_th_on = pip_auto = pip_cap_ok = 1;
    pip_low = low2; pip_full = high2;
    au_kbps = au_good_k = au_high_was = tot_high();
    one_was = one_high(); two_was = pip_full;
}

/* Owner 2026-12-25: each camera keeps the limits of the «Авто» it is on. The division is a function of the total alone. */
static void test_the_total_is_divided_by_the_limits(void) {
    static const int L[][4] = {{100, 300, 100, 200}, {100, 6144, 100, 3037}, {100, 200, 100, 300}, {300, 1200, 300, 600},
                               {1000, 1000, 600, 600}, {100, 12288, 64, 350}, {100, 100, 100, 100}, {500, 2000, 1200, 1200}};
    int fits = 1, order = 1, least = 1, smooth = 1;
    for (int i = 0; i < (int)(sizeof L / sizeof L[0]); i++)
        for (int big = 0; big < 2; big++) {
            int l1 = L[i][0], h1 = L[i][1], l2 = L[i][2], h2 = L[i][3], was1 = 0, was2 = 0;
            for (int total = l1 + TH_LEAST; total <= h1 + h2; total++) {
                int b = th_split(total, big, l1, h1, l2, h2), a = total - b;
                fits &= a <= h1 && b <= h2 && a >= l1 && b >= TH_LEAST;
                if (total >= l1 + l2) least &= b >= l2;
                else least &= a == l1;  /* camera 2 goes under its lowest first */
                if (big) order &= a == l1 || b == h2;
                else order &= b <= l2 || a == h1;
                if (total > l1 + TH_LEAST) smooth &= a >= was1 && b >= was2;
                was1 = a; was2 = b;
            }
            fits &= was1 == h1 && was2 == h2;
        }
    CHECK("any total: the parts make it up, inside the limits of each, both at their highest at the top", fits);
    CHECK("the camera on the full screen up to its highest first, then the small one", order);
    CHECK("each its lowest first; not enough for both: camera 2 under its own, never under 64", least);
    CHECK("a bigger total never takes from anyone", smooth);
}

static void test_each_camera_its_own_limits(void) {
    static const int T[][4] = {{100, 300, 100, 200}, {100, 300, 100, 300}, {100, 200, 100, 300}, {100, 1024, 100, 1024},
                               {100, 2048, 100, 1229}, {100, 12288, 100, 3037}, {100, 6144, 100, 350}};
    for (int i = 0; i < (int)(sizeof T / sizeof T[0]); i++)
        for (int big = 0; big < 2; big++) {
            both(T[i][0], T[i][1], T[i][2], T[i][3]);
            th_big = big;
            au_start(0, 0, W, H);
            link_of(99999, 60);
            CHECK("a good link: both at their own highest", one() == T[i][1] && two() == T[i][3]);
        }
    both(100, 300, 100, 200);
    pip_auto = 0;
    CHECK("camera 2 on a step by hand is no part of the total", tot_high() == 300 && tot_low() == 100 && th_two(300) == 0);
}

static void test_a_weak_link_the_small_one_first(void) {
    for (int big = 0; big < 2; big++) {
        both(100, 2048, 100, 1229);
        link_of(99999, 40);
        th_big = big;
        int order = 1;
        for (int i = 0; i < 120; i++) {  /* a link that carries nothing: all the way down */
            link_of(0, 1);
            if (!big && one() < 2048 && two() > 100) order = 0;
            if (big && two() < 1229 && one() > 100) order = 0;
            if (two() < 100 && one() > 100) order = 0;
            if (two() < TH_LEAST || one() < 100) order = 0;
        }
        CHECK(big ? "camera 2 big: the main video down to its lowest first, then camera 2"
                  : "camera 2 small: down to its lowest first, then the main video", order);
        CHECK("both lowest do not fit: camera 2 at its least, never none", two() == TH_LEAST && one() == 100);
    }
    both(100, 300, 100, 200);
    link_of(99999, 30);
    link_of(420, 60);
    CHECK("0,3 / 0,2 on a link of 0,42: the main video whole, camera 2 gives", one() == 300 && two() >= 100 && two() < 200);
    link_of(220, 60);
    CHECK("…on 0,22: camera 2 at its lowest, not at the floor", two() == 100 && one() < 300 && one() >= 100);
    link_of(99999, 300);
    CHECK("…a good link again: both back at their highest", one() == 300 && two() == 200);
    both(100, 6144, 100, 3037);
    link_of(99999, 60);
    int bad = link_of(7000, 600);
    CHECK("a link short by a little: the main video stays whole, few lossy seconds in 10 minutes", one() == 6144 && bad < 30);
    both(300, 1200, 300, 600);
    link_of(400, 300);
    bad = link_of(400, 1500);
    CHECK("both lowest do not fit: camera 2 gives under its own, no overload again and again",
          one() == 300 && two() >= TH_LEAST && two() < 300 && bad <= 12);
}

/* Second review of PR 965: 33 s to come under a link that collapsed, camera 2 on the full screen (main 16). */
static void test_a_collapsed_link_is_left_quickly(void) {
    static const int T[][3] = {{250, 34, 28}, {500, 28, 22}, {1000, 22, 16}, {2000, 16, 10}, {4000, 10, 6}};
    for (int big = 0; big < 2; big++)
        for (int i = 0; i < (int)(sizeof T / sizeof T[0]); i++) {
            both(100, 6144, 100, 3037);
            th_big = big;
            clean(60);
            int s = 0;
            while (au_kbps > T[i][0] && s < 90) { figures(500, 20, 0); s++; }
            CHECK("the link collapses: under it no later than one shared limit was", s <= T[i][1 + big]);
        }
}

static void test_a_swap_is_only_a_new_division(void) {
    both(100, 6144, 100, 3037);
    clean(20);
    link_of(3100, 120);
    int total = au_kbps, target = au_target, fail = au_fail_k, hold = au_fail_hold;
    CHECK("a weak link: the main video has nearly all of it", two() == 100 && one() == total - 100);
    th_big = 1;
    CHECK("camera 2 on the full screen: it gets the rate, the main video its lowest", one() == 100 && two() == total - 100);
    th_big = 0;
    CHECK("back: as before, nothing relearned", one() == total - 100 && au_target == target && au_fail_k == fail &&
          au_fail_hold == hold);
    both(100, 6144, 100, 3037);
    clean(20);
    th_big = 1;
    CHECK("a good link: a swap moves nothing", one() == 6144 && two() == 3037);
    figures(500, 20, 0);
    clean(12);
    CHECK("…and one bad second after it moves nothing for long", one() == 6144 && two() == 3037);
}

/* Reviews of PR 965: bad seconds the bitrate has nothing to do with (a satellite handover, a gust of losses), after a real
 * failure. One in `every` seconds, for 20 minutes; what both have on average in the last 10. */
static void gusts(int every, int *a, int *b) {
    long x = 0, y = 0;
    for (int t = 1; t <= 1200; t++) {
        figures(t % every ? 0 : 500, 20, 0);
        if (t > 600) { x += one(); y += two(); }
    }
    *a = (int)(x / 600);
    *b = (int)(y / 600);
}

static void mc(int loss100, int ping, int n) {
    rep_lost = 0; rep_loss100 = loss100; rep_jitter = 1; rep_ping = ping;
    for (int i = 0; i < n; i++) mc_second(3037);
}

static void test_lone_bad_seconds_do_not_push_down(void) {
    static const int every[] = {12, 15, 20, 30, 45, 60};
    int a, b;
    for (int i = 0; i < (int)(sizeof every / sizeof every[0]); i++) {
        for (int big = 0; big < 2; big++) {
            both(100, 6144, 100, 3037);
            th_big = big;
            clean(60);
            for (int n = 0; n < (big ? 45 : 5); n++) figures(500, 20, 0);
            gusts(every[i], &a, &b);
            CHECK("a real failure, then lone bad seconds: both climb back between them", a >= 5000 && b >= 2500);
        }
        fresh(2048);
        usb_th_on = pip_auto = pip_cap_ok = 1; pip_low = 100; pip_full = 3037;
        au_on = 0;
        mc_start(3037, 1);
        mc(0, 20, 60);
        mc(500, 20, 5);
        long sum = 0;
        for (int t = 1; t <= 1200; t++) { mc(t % every[i] ? 0 : 500, 20, 1); if (t > 600) sum += mc_kbps; }
        CHECK("beside a step by hand: camera 2 too", sum / 600 > 2500);
    }
}

/* vp_loop's answer to a station gone silent and heard again. */
static void silent_and_back(void) {
    au_kbps = tot_low(); au_reason = AR_NO_STATION; au_bad = au_good = 0;
    th_outage();
    au_clean_run = au_episode_short = 0;
    au_reason = AR_NONE; au_trend = 0; au_fast = 1; au_target = au_good_k; au_trip = 0;
}

static void test_both_back_after_an_outage(void) {
    for (int big = 0; big < 2; big++) {
        int most = 0;
        for (int lone = -1; lone < 10; lone++) {
            both(100, 6144, 100, 3037);
            th_big = big;
            clean(60);
            silent_and_back();
            int s = 0;
            while ((one() < 6144 || two() < 3037) && s < 60) { figures(s == lone ? 500 : 0, 20, 0); s++; }
            if (s > most) most = s;
        }
        CHECK("no station, then clean with one bad second anywhere: both back within 15 s", most <= 15);
        both(100, 4096, 100, 3037);
        th_big = big;
        clean(40);
        for (int i = 0; i < 20; i++) figures(0, 20, 1);
        CHECK("no video for 20 s: the small one has given way", big ? one() < 4096 : two() <= 100);
        clean(20);
        CHECK("20 clean seconds later both are back", one() == 4096 && two() == 3037);
        both(100, 1000, 100, 600);
        th_big = big;
        clean(20);
        silent_and_back();
        clean(12);
        au_fast = 1;
        figures(500, 20, 0);
        CHECK("a bad second at the end of the quick climb: the small one gives, the big one stays whole",
              big ? two() == 600 && one() < 1000 : one() == 1000 && two() == 100);
        /* The link is weaker than before the outage: the quick climb finds it out once, not again and again. */
        both(100, 6144, 100, 3037);
        th_big = big;
        clean(60);
        silent_and_back();
        CHECK("back on a link of 2000: a few lossy seconds, then it stays under", link_of(2000, 120) <= 12 && au_kbps <= 2000);
    }
}

/* Seconds till both are back at their highest, with one or two bad ones on the way (loss, or jitter alone). */
static int back_with(int first, int second, int jitter) {
    int s = 0;
    while ((one() < 6144 || two() < 3037) && s < 999) {
        int bad = s == first || s == second;
        rep_valid = 1; rep_lost = 0; rep_ping = 20;
        rep_loss100 = bad && !jitter ? 500 : 0;
        rep_jitter = bad && jitter ? 35 : 1;
        au_second(W, H);
        s++;
    }
    return s;
}

/* Third review of PR 965: seconds 0 and 5 of a return = 446 s, 1 and 6 = 437, jitter alone too. */
static void test_two_lone_bad_seconds_on_the_way_back(void) {
    int most = 0;
    for (int jitter = 0; jitter < 2; jitter++)
        for (int a = 0; a < 5; a++)
            for (int b = a + 1; b < a + 9; b++) {
                both(100, 6144, 100, 3037);
                clean(60);
                silent_and_back();
                int s = back_with(a, b, jitter);
                if (!jitter && a > 1 && b == a + 5) continue;  /* bad again at the very same rate: that one waits */
                if (s > most) most = s;
            }
    CHECK("two lone bad seconds at different rates of the quick climb: both back within 16 s", most <= 16);
    /* A weaker link than before, figures 0…2 s late, whatever the rates: the climb still ends there. */
    int worst = 0;
    long sum = 0, n = 0;
    for (int room = 300; room < 9000; room += 97)
        for (int lag = 0; lag < 3; lag++) {
            int had[3] = {0}, bad = 0;
            both(100, 6144, 100, 3037);
            clean(60);
            silent_and_back();
            for (int t = 0; t < 240; t++) {
                had[t % 3] = au_kbps;
                bad += au_kbps > room;
                figures(t >= lag && had[(t - lag) % 3] > room ? 500 : 0, 20, 0);
            }
            if (bad > worst) worst = bad;
            sum += bad;
            n++;
        }
    CHECK("back on a weaker link: the climb ends, few overloaded seconds of 240", sum / n < 24 && worst < 80);
}

/* …and a second outage in the middle of a return made the low rate of that moment the proven one: 26-36 s. */
static void test_a_second_outage_on_the_way_back(void) {
    for (int gap = 1; gap < 6; gap++) {
        both(100, 6144, 100, 3037);
        clean(60);
        silent_and_back();
        clean(gap);
        silent_and_back();
        CHECK("a second outage during the return: both back as quickly as after one", back_with(-1, -1, 0) <= 8);
    }
}

/* …and with a steady 0,5-2 % loss bad seconds minutes apart counted as one episode, each a long step: 476 / 100 after
 * two minutes, one shared limit 2592 / 64. */
static void test_bad_seconds_apart_are_no_collapse(void) {
    for (int loss = 60; loss < 200; loss += 60)
        for (int every = 10; every <= 40; every += 10) {
            both(100, 6144, 100, 3037);
            clean(60);
            for (int t = 1; t <= 120; t++) figures(t % every ? loss : 500, 20, 0);
            CHECK("steady loss under 2 %, a bad second now and then: steps no longer than one camera's", au_kbps >= 2592);
            both(100, 6144, 100, 3037);
            clean(60);
            silent_and_back();
            clean(3);
            for (int t = 1; t <= 60; t++) figures(t % every ? loss : 500, 20, 0);
            CHECK("…on the way back too", au_kbps >= 512);
        }
}

static void test_a_first_start_is_no_higher_than_before(void) {
    both(100, 6144, 100, 3037);
    au_good_k = 0;
    au_start(0, 0, W, H);
    CHECK("nothing proven yet: the start is the middle of one camera's limits", au_kbps == round64((100 + 6144) / 2));
    both(100, 300, 1000, 3037);
    au_good_k = 0;
    au_start(0, 0, W, H);
    CHECK("…and never under the lowest of both", au_kbps >= tot_low());
    /* Fourth review of PR 965: the encoder still holds a high rate of a step by hand. */
    static const int holds[] = {0, 1000, 3000, 6144, 8192, 12288};
    int same = 1;
    for (int i = 0; i < (int)(sizeof holds / sizeof holds[0]); i++) {
        fresh(4096);
        au_good_k = 0;
        au_start(holds[i], 30, W, H);
        int alone = au_kbps;
        both(100, 6144, 100, 3037);
        au_good_k = 0;
        au_start(holds[i], 30, W, H);
        same &= au_kbps == alone && alone <= 6144;
    }
    CHECK("…whatever the encoder holds: two cameras start where one does, at one's highest at most", same);
    both(1000, 1000, 600, 600);
    au_good_k = 0;
    au_start(8192, 30, W, H);
    CHECK("…its limits in one point: not under the lowest of both", au_kbps >= tot_low() && au_kbps <= tot_high());
}

/* Two cameras' rule only: one camera's quick climb ends at the first bad second, as it always did. */
static void test_one_camera_is_as_before(void) {
    fresh(4096);
    clean(12);
    silent_and_back();
    clean(2);
    figures(500, 20, 0);
    CHECK("one camera: the quick climb ends at a bad second", !au_fast && tot_low() == lim_min_k && th_two(au_kbps) == 0);
}

static void test_heat_lowers_the_total(void) {
    both(100, 6144, 100, 3037);
    int kbps = au_kbps, fps = 30;
    CHECK("not hot: the total as it is", tot_heat(kbps) == 9181);
    heat_level = 2;
    kbps = tot_heat(kbps);
    heat_level = 0;
    heat_cap(2, tot_low(), &kbps, &fps);
    CHECK("hot: the sum of both is what one camera was allowed", kbps <= 3072 && kbps >= tot_low());
    th_big = 1;
    CHECK("…and the camera on the full screen keeps what is left", th_two(kbps) == kbps - 100);
}

/* Waybeam as vp_loop sees it, on this PC only: every setting answered, camera 2's level kept as it was last told. */
static volatile int told_level = -1, told_cap = -1;
static void *waybeam(void *arg) {
    int listener = (int)(intptr_t)arg;
    for (;;) {
        int s = accept(listener, NULL, NULL);
        if (s < 0) return NULL;
        char req[512], out[256];
        ssize_t n = read(s, req, sizeof req - 1);
        req[n > 0 ? n : 0] = 0;
        const char *level = strstr(req, "/api/v1/pip?level="), *value = "0", *cap = strstr(req, "&cap=");
        if (level) { told_cap = cap ? atoi(cap + 5) : 0; told_level = atoi(level + 18); }
        if (strstr(req, "video0.size")) value = "\"1280x720\"";
        else if (strstr(req, "video0.fps")) value = "30";
        else if (strstr(req, "video0.bitrate")) value = "2048";
        int len = snprintf(out, sizeof out, "HTTP/1.0 200 OK\r\n\r\n{\"value\":%s}", value);
        if (write(s, out, (size_t)len) != len) told_level = -2;
        close(s);
    }
}

/* What vp_loop has told camera 2 for this total (some ticks later). */
static int level_told(int full, int total) {
    for (int i = 0; i < 6; i++) {
        pthread_mutex_lock(&vp_lock);
        pip_full = full;
        rep_valid = 0;
        vp_heard_ms = now_ms();
        au_kbps = total;
        au_reason = AR_TOP;
        pthread_mutex_unlock(&vp_lock);
        usleep(100 * 1000);
    }
    return told_level;
}

/* Fourth review of PR 965: the level was made of the part, and then once more of that level's own bitrate: 205 (the
 * slider's 0,2) at its lowest = 51 = level 0, a pause up to 2.1.50. So the test reads what is really sent. The last test:
 * vp_loop never ends. */
static void test_what_an_older_firmware_is_told(void) {
    struct sockaddr_in a = {0};
    socklen_t len = sizeof a;
    a.sin_family = AF_INET;
    a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    int listener = socket(AF_INET, SOCK_STREAM, 0);
    int open = !bind(listener, (struct sockaddr *)&a, sizeof a) && !listen(listener, 16) &&
               !getsockname(listener, (struct sockaddr *)&a, &len);
    CHECK("a Waybeam of this test's own", open);
    if (!open) return;
    both(100, 2048, 100, 205);
    pip_cap_ok = 0;
    au_good_k = 0;
    snprintf(enc_host, sizeof enc_host, "127.0.0.1");
    enc_port = ntohs(a.sin_port);
    vp_sel = 1;
    vp_heard_ms = now_ms();
    pthread_t t;
    pthread_create(&t, NULL, waybeam, (void *)(intptr_t)listener);
    pthread_create(&t, NULL, vp_loop, NULL);
    static const int fulls[] = {100, 101, 127, 128, 200, 201, 205, 259, 260, 307, 1229};
    for (int i = 0; i < (int)(sizeof fulls / sizeof fulls[0]); i++) {
        pip_full = fulls[i];
        int low = tot_mid(), high = tot_high(), want = two_level(two_low());
        int at_low = level_told(fulls[i], low), at_high = level_told(fulls[i], high);
        printf("     camera 2's highest %d: told level %d at both lowest limits (its part fits %d), %d at the highest\n",
               fulls[i], at_low, want, at_high);
        CHECK("both lowest limits fit: camera 2 is really told the level that fits, never its last one",
              at_low == want && at_low > 0 && at_high == TH_LEVEL_TOP && told_cap == 0);
    }
    CHECK("they do not fit: its last level", level_told(205, tot_low()) == 0);
}

/* A firmware without «cap» (Uhiles up to 2.1.51): the same order by its levels; its last one may be a pause. */
static void test_an_older_firmware_by_levels(void) {
    CHECK("the highest level that fits, never its pause", th_fit(500, 1229) == 1 && th_fit(700, 1229) == 2 &&
          th_fit(1229, 1229) == 3 && th_fit(64, 6144) == 1);
    static const int fulls[] = {100, 200, 255, 256, 350, 1229};
    int never = 1;
    for (int i = 0; i < (int)(sizeof fulls / sizeof fulls[0]); i++)
        for (int big = 0; big < 2; big++) {
            both(100, 2048, 0, fulls[i]);
            pip_cap_ok = 0;
            th_big = big;
            for (int total = tot_mid(); total <= tot_high(); total++) never &= two_level(th_two(total)) > 0;
        }
    CHECK("both lowest limits fit: never its last level, however small camera 2's highest is", never);
    for (int big = 0; big < 2; big++) {
        both(100, 2048, 0, 1229);
        pip_cap_ok = 0;
        th_big = big;
        int order = 1;
        for (int i = 0; i < 90; i++) {
            figures(500, 20, 0);
            if (two() <= TH_LEAST && one() > lim_min_k) order = 0;
            if (!big && one() < 2048 && th_fit(two(), 1229) > 1) order = 0;
        }
        CHECK("an older firmware: the small one first, its last level only with the main video at its lowest",
              order && two() == TH_LEAST && one() == lim_min_k);
    }
}

static void test_the_cap_moves_calmly(void) {
    CHECK("lower: at once", th_cap_next(500, 1400, 1, 3037, 0) == 500);
    CHECK("the first word: as it is", th_cap_next(500, 0, 0, 3037, 0) == 500);
    CHECK("higher: only after the main video has lowered", th_cap_next(1400, 500, 1, 3037, 1) == 500 &&
          th_cap_next(1400, 500, 0, 3037, 0) == 1400);
    CHECK("a trifle higher: only when it is said again anyway, or it is all it can use",
          th_cap_next(550, 500, 0, 3037, 0) == 500 && th_cap_next(550, 500, 0, 3037, 1) == 550 &&
          th_cap_next(360, 350, 0, 360, 0) == 360);
}

static void test_which_camera_is_big(void) {
    fresh(2048);
    for (int64_t t = 0; t <= 900; t += 100) { th_big_heard_ms = t; th_big_look(t); }
    CHECK("camera 2 on the full screen for under a second: not yet", !th_big);
    th_big_heard_ms = -1;
    th_big_look(1000);
    for (int64_t t = 1100; t <= 2000; t += 100) { th_big_heard_ms = t; th_big_look(t); }
    CHECK("swapped to and fro: the second starts again", !th_big);
    th_big_look(2100);
    CHECK("a second on: it counts", th_big);
    for (int64_t t = 2200; t <= 60000; t += 100) th_big_look(t);
    CHECK("the station silent for a minute: it stays as it was, no swap", th_big);
    th_big_heard_ms = -1;
    for (int64_t t = 60100; t <= 61200; t += 100) th_big_look(t);
    CHECK("heard again with the main camera big: swapped a second later", !th_big);
}

static void test_a_step_by_hand_of_a_big_camera_two(void) {
    fresh(4096);
    usb_th_on = 1; th_big = 1; pip_full = 2560; th_level = TH_LEVEL_TOP;
    for (int i = 0; i < 10; i++) figures(500, 20, 0);
    CHECK("camera 2 big on a step by hand: it stays while the main video has something to give", th_level == TH_LEVEL_TOP);
    for (int i = 0; i < 60; i++) figures(500, 20, 0);
    CHECK("…and only then goes to its least", au_kbps == lim_min_k && th_level == 0);
    fresh(4096);
}

static void test_camera_two_beside_a_step_by_hand(void) {
    fresh(2048);
    au_on = 0;
    mc_start(3037, 1);
    CHECK("it starts low", mc_kbps == MC_START);
    mc(0, 20, 30);
    CHECK("a clean link: all it can use within half a minute", mc_kbps == 3037);
    mc(300, 20, 1);
    CHECK("the first lossy second: half", mc_kbps == 3037 / 2);
    mc(0, 400, 1);
    CHECK("ping over the limit: half again", mc_kbps == 3037 / 4);
    mc(0, 20, 3);
    CHECK("a short outage: back in 3 clean seconds", mc_kbps == 3037);
    mc(300, 20, 8);
    CHECK("a bad link: the least within seconds, never none", mc_kbps == TH_LEAST);
    mc(0, 20, MC_HOLD_FIRST - 1);
    CHECK("the rate that failed waits", mc_kbps <= 3037 * 9 / 10 && mc_kbps > 1000);
    mc(0, 20, 12);
    CHECK("…and is tried again", mc_kbps == 3037);
    mc(300, 20, 5);
    CHECK("it failed again: twice the wait", mc_hold == 2 * MC_HOLD_FIRST);
    mc_start(360, 1);
    rep_loss100 = 0;
    for (int i = 0; i < 20; i++) mc_second(360);
    CHECK("a small thermal: no more than its picture needs", mc_kbps == 360);
}

/* Bench 2.1.51: «Авто 2» (at most 1229) and back to «Авто 1» (6144): minutes to climb back to a rate proven before. */
static void test_a_raised_limit_climbs_quickly(void) {
    fresh(6144);
    clean(30);
    CHECK("6 Mbit/s proven", au_good_k == 6144);
    lim_max_k = 1229;
    clean(40);
    CHECK("held by the lower limit: the proven rate stays known", au_kbps <= 1229 && au_good_k == 6144);
    lim_max_k = 6144;
    clean(4);
    CHECK("raised: ×1.25 a second, no jump", au_kbps > 2000 && au_kbps < 3700);
    clean(6);
    CHECK("raised: back at the proven rate within 10 clean seconds", au_kbps == 6144);
    for (int ping = 0; ping < 2; ping++) {
        fresh(6144);
        clean(30);
        lim_max_k = 1229;
        clean(20);
        lim_max_k = 6144;
        clean(3);
        int high = au_kbps;
        if (ping) figures(0, 400, 0); else figures(400, 20, 0);
        CHECK(ping ? "raised on a weak link: ping up, back a step at the first bad second"
                   : "raised on a weak link: losses, back a step at the first bad second", au_kbps < high && au_kbps >= 1229);
        clean(30);
        CHECK("…and the rate that failed waits", au_kbps < high);
    }
    fresh(1229);
    lim_max_k = 1229;
    clean(30);
    lim_max_k = 6144;
    clean(2);
    CHECK("nothing proven above: ×1.25 every 2 seconds", au_kbps <= 1600);
    fresh(2048);
    clean(3);
    lim_max_k = 12000;
    clean(3);
    CHECK("not held by the limit: a raised one changes nothing", au_kbps == 2048 && !au_fast);
    fresh(4096);
}

/* Trial 2.1.54-rc1, fault 4: camera 1's highest raised 1229 -> 6144 beside a camera 2 at 2048: camera 2 fell to 100 for 4 s. */
static void raised(void) {
    both(100, 1229, 100, 2048);
    clean(30);
    au_good_k = 8192;  /* proven before the lower limit */
    lim_max_k = 6144;
}

static void test_a_raised_limit_keeps_camera_two(void) {
    raised();
    CHECK("camera 1's limit raised: camera 2 whole at once, before the next second too", two() == 2048 && one() == 1229);
    int kept = 1, up = 1, total = au_kbps, s = 0;
    while (au_kbps < tot_high() && s < 30) {
        int was = one();
        clean(1);
        s++;
        kept &= two() == 2048;
        up &= one() >= was && one() <= 6144 && au_kbps <= total * 5 / 4 + 64;
        total = au_kbps;
    }
    CHECK("...and all the way up: the growth is camera 1's, the total as quick as before", kept && up && s <= 8 && one() == 6144);
    clean(5);
    CHECK("...at the top both whole", one() == 6144 && two() == 2048);

    raised();
    clean(2);
    figures(500, 20, 0);
    CHECK("a bad second ends it: the small camera gives first, as ever", two() == th_split(au_kbps, 0, 100, 6144, 100, 2048));
    raised();
    figures(500, 20, 0);
    CHECK("...a bad first second too", two() == th_split(au_kbps, 0, 100, 6144, 100, 2048));

    raised();
    clean(2);
    total = au_kbps;
    th_big = 1;
    CHECK("a swap on the way: camera 2 on the full screen whole, the same total", two() == 2048 && one() == total - 2048);
    th_big = 0;
    CHECK("...and back: nobody falls", two() == 2048 && one() == total - 2048);

    raised();
    clean(2);
    for (int i = 0; i < 30; i++) figures(0, 20, 1);
    CHECK("the video lost on the way: the usual division", two() == th_split(au_kbps, 0, 100, 6144, 100, 2048));
    raised();
    clean(2);
    th_outage();
    au_kbps = tot_low();
    CHECK("no station on the way: both at their least", two() == TH_LEAST && one() == 100);
    au_kbps = 3000;
    CHECK("...and no share kept from before it", two() == 100);

    raised();
    clean(2);
    heat_level = 2;
    int kbps = tot_heat(au_kbps), fps = 30;
    heat_cap(2, tot_low(), &kbps, &fps);
    CHECK("a hot chip on the way: the usual division of what it allows", th_two(kbps) == th_split(kbps, 0, 100, 6144, 100, 2048));
    heat_level = 0;

    raised();
    lim_min_k = 1500;
    CHECK("a new lowest over the former highest: inside the new limits", one() >= 1500 && two() >= 100);
    clean(3);
    CHECK("...on the way too", one() >= 1500 && two() >= 100 && two() <= 2048);
    raised();
    pip_full = 1000;
    clean(1);
    CHECK("camera 2's own highest lowered meanwhile: never over it", two() <= 1000);
    raised();
    pip_full = 3037;
    clean(1);
    CHECK("both limits raised: camera 2 keeps what it had, the growth is camera 1's first", two() == 2048);
    both(100, 1229, 100, 2048);
    au_kbps = 2000;  /* not held by the limit: the link's own rate */
    lim_max_k = 6144;
    clean(1);
    CHECK("a weak link, a limit raised: the main video first, as ever", two() == 100);
}

int main(void) {
    snprintf(au_good_path, sizeof au_good_path, "%s", "uhauto-test.good");
    test_video_lost_steps_down_step_by_step();
    test_figures_back_climb_quickly();
    test_figures_stop();
    test_handover_forgiven_loss_kept();
    test_an_outages_own_packets_are_no_loss();
    test_ping_and_limits();
    test_heat();
    test_fps_table();
    test_second_stream_yields_first();
    test_second_stream_back_after_an_outage();
    test_main_video_pauses_last();
    test_calm_climb_back_to_a_rate_that_failed();
    test_one_episode_names_one_failed_rate();
    test_jitter_alone_needs_longer();
    test_middle_band_keeps_the_count();
    test_numbered_seconds_once_each();
    test_restart_waits_for_the_first_picture();
    test_the_total_is_divided_by_the_limits();
    usb_th_on = 0; th_level = TH_LEVEL_TOP; fresh(4096);
    test_each_camera_its_own_limits();
    usb_th_on = 0; th_level = TH_LEVEL_TOP; fresh(4096);
    test_a_weak_link_the_small_one_first();
    usb_th_on = 0; th_level = TH_LEVEL_TOP; fresh(4096);
    test_a_collapsed_link_is_left_quickly();
    usb_th_on = 0; th_level = TH_LEVEL_TOP; fresh(4096);
    test_a_swap_is_only_a_new_division();
    usb_th_on = 0; th_level = TH_LEVEL_TOP; fresh(4096);
    test_lone_bad_seconds_do_not_push_down();
    usb_th_on = 0; th_level = TH_LEVEL_TOP; fresh(4096);
    test_both_back_after_an_outage();
    usb_th_on = 0; th_level = TH_LEVEL_TOP; fresh(4096);
    test_two_lone_bad_seconds_on_the_way_back();
    usb_th_on = 0; th_level = TH_LEVEL_TOP; fresh(4096);
    test_a_second_outage_on_the_way_back();
    usb_th_on = 0; th_level = TH_LEVEL_TOP; fresh(4096);
    test_bad_seconds_apart_are_no_collapse();
    usb_th_on = 0; th_level = TH_LEVEL_TOP; fresh(4096);
    test_a_first_start_is_no_higher_than_before();
    usb_th_on = 0; th_level = TH_LEVEL_TOP; fresh(4096);
    test_one_camera_is_as_before();
    usb_th_on = 0; th_level = TH_LEVEL_TOP; fresh(4096);
    test_heat_lowers_the_total();
    usb_th_on = 0; th_level = TH_LEVEL_TOP; fresh(4096);
    test_an_older_firmware_by_levels();
    usb_th_on = 0; th_level = TH_LEVEL_TOP; fresh(4096);
    test_the_cap_moves_calmly();
    test_which_camera_is_big();
    test_a_step_by_hand_of_a_big_camera_two();
    usb_th_on = 0; th_level = TH_LEVEL_TOP; fresh(4096);
    test_camera_two_beside_a_step_by_hand();
    test_a_raised_limit_climbs_quickly();
    usb_th_on = 0; th_level = TH_LEVEL_TOP; fresh(4096);
    test_a_raised_limit_keeps_camera_two();
    usb_th_on = 0; th_level = TH_LEVEL_TOP; fresh(4096);
    test_what_an_older_firmware_is_told();
    remove(au_good_path);
    printf("%d failure(s)\n", failures);
    return failures;
}
