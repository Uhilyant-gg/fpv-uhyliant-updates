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
    mc_on = mc_kbps = 0;
    au_high_was = au_raise = au_raise_from = 0;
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

/* A link of `room` kbit/s for both cameras: over it the station sees losses. One second of it, n times. */
static void link_of(int room, int n) {
    for (int i = 0; i < n; i++) figures(au_kbps + mc_kbps > room ? 500 : 0, 20, 0);
}

/* Camera 1 on an «Авто» of low1…high1, camera 2 on one of low2…high2 (what its picture can use already in high2). */
static void both(int low1, int high1, int low2, int high2) {
    fresh(high1);
    lim_min_k = low1; lim_max_k = au_high_was = high1; th_level = TH_LEVEL_TOP;
    usb_th_on = pip_auto = pip_cap_ok = 1;
    pip_low = low2; pip_full = high2;
    mc_start(pip_full, 1);
    mc_on = 1;
}

/* Owner 2026-12-25: each camera keeps the limits of the «Авто» it is on, no channel shared by one limit. */
static void test_each_camera_its_own_limits(void) {
    static const int T[][4] = {{100, 300, 100, 200}, {100, 300, 100, 300}, {100, 200, 100, 300}, {100, 1024, 100, 1024},
                               {100, 2048, 100, 1229}, {100, 12288, 100, 3037}, {100, 6144, 100, 350}};
    for (int i = 0; i < (int)(sizeof T / sizeof T[0]); i++)
        for (int big = 0; big < 2; big++) {
            both(T[i][0], T[i][1], T[i][2], T[i][3]);
            th_big = big;
            int over = 0;
            for (int n = 0; n < 60; n++) { link_of(99999, 1); over |= au_kbps > T[i][1] || mc_kbps > T[i][3]; }
            CHECK("a good link: both at their own highest, never over it", !over && au_kbps == T[i][1] && mc_kbps == T[i][3]);
        }
    both(100, 300, 100, 200);
    CHECK("camera 2 on 0,1–0,2 starts inside its limits, not at the 64 floor", mc_kbps == 200);
    both(100, 6144, 100, 3037);
    au_kbps = 2048;
    clean(5);
    CHECK("the main video still climbing: camera 2 waits", mc_kbps == MC_START);
}

static void test_a_weak_link_the_small_one_first(void) {
    for (int big = 0; big < 2; big++) {
        both(100, 2048, 100, 1229);
        link_of(99999, 40);
        th_big = big;
        int order = 1, i;
        for (i = 0; i < 120; i++) {  /* a link that carries nothing: all the way down */
            link_of(0, 1);
            if (!big && au_kbps < 2048 && mc_kbps > 100) order = 0;
            if (big && mc_kbps < 1229 && au_kbps > 100) order = 0;
            if (mc_kbps < 100 && au_kbps > 100) order = 0;
            if (mc_kbps < TH_LEAST || au_kbps < 100) order = 0;
        }
        CHECK(big ? "camera 2 big: the main video down to its lowest first, then camera 2"
                  : "camera 2 small: down to its lowest first, then the main video", order);
        CHECK("both lowest do not fit: camera 2 at its least, never none", mc_kbps == TH_LEAST && au_kbps == 100);
    }
    both(100, 300, 100, 200);
    link_of(99999, 30);
    link_of(420, 60);
    CHECK("0,3 / 0,2 on a link of 0,42: the main video whole, camera 2 gives", au_kbps == 300 && mc_kbps >= 100 && mc_kbps < 200);
    link_of(220, 60);
    CHECK("…on 0,22: camera 2 at its lowest, not at the floor", mc_kbps == 100 && au_kbps < 300 && au_kbps >= 100);
    link_of(99999, 300);
    CHECK("…a good link again: both back at their highest", au_kbps == 300 && mc_kbps == 200);
    both(100, 6144, 100, 3037);
    link_of(99999, 60);
    int bad = 0;
    for (int i = 0; i < 600; i++) { bad += au_kbps + mc_kbps > 7000; link_of(7000, 1); }
    CHECK("a link short by a little: the main video stays whole, few lossy seconds in 10 minutes",
          au_kbps == 6144 && bad < 30);
}

static void test_the_swap_moves_what_the_link_carries(void) {
    both(100, 6144, 100, 3037);
    au_kbps = 3000; mc_kbps = 100;
    th_big = 1;
    th_swapped(W, H);
    CHECK("a link that never failed: a swap takes nothing from anyone", au_kbps == 3000 && mc_kbps == 100);
    mc_hold = MC_HOLD_FIRST;
    mc_ok = 100;
    th_swapped(W, H);
    clean(TH_SWAP_CALM_S);
    CHECK("camera 2 has all it can use: the main video still waits a moment", mc_kbps == 3037 && au_kbps == 100);
    both(100, 6144, 100, 3037);
    au_kbps = 3000; mc_kbps = mc_ok = 100; mc_hold = MC_HOLD_FIRST;
    th_big = 1;
    th_swapped(W, H);
    CHECK("camera 2 on the full screen: it gets the rate, the main video keeps its lowest", mc_kbps == 3000 && au_kbps == 100);
    clean(2);
    CHECK("…and what is over goes to it first", mc_kbps == 3037 && au_kbps == 100);
    th_big = 0;
    int sum = au_kbps + mc_kbps;
    th_swapped(W, H);
    CHECK("back: the main video gets it, camera 2 its lowest, the sum the same", mc_kbps == 100 && au_kbps + mc_kbps == sum);
    both(100, 300, 100, 200);
    link_of(99999, 30);
    th_big = 1;
    th_swapped(W, H);
    CHECK("a good link: a swap changes nothing", au_kbps == 300 && mc_kbps == 200);
    both(100, 6144, 100, 3037);
    au_on = 0;
    th_big = 1;
    th_swapped(W, H);
    CHECK("the main video on a step by hand: whole after a swap", au_kbps == 6144 && mc_kbps == MC_START);
}

static void mc(int loss100, int ping, int n) {
    rep_lost = 0; rep_loss100 = loss100; rep_jitter = 1; rep_ping = ping;
    for (int i = 0; i < n; i++) mc_second(3037);
}

/* Review of PR 965: bad seconds the bitrate has nothing to do with (a satellite handover, a gust of losses), after a real
 * failure. One in `every` seconds, for 20 minutes; what both have on average in the last 10. */
static void gusts(int every, int *one, int *two) {
    long a = 0, b = 0;
    for (int t = 1; t <= 1200; t++) {
        figures(t % every ? 0 : 500, 20, 0);
        if (t > 600) { a += au_kbps; b += mc_kbps; }
    }
    *one = (int)(a / 600);
    *two = (int)(b / 600);
}

static void test_lone_bad_seconds_do_not_push_down(void) {
    static const int every[] = {8, 12, 15, 20, 30, 45, 60};
    int one, two;
    for (int i = 0; i < (int)(sizeof every / sizeof every[0]); i++) {
        both(100, 6144, 100, 3037);
        clean(60);
        for (int n = 0; n < 5; n++) figures(500, 20, 0);
        gusts(every[i], &one, &two);
        CHECK("5 s of loss, then lone bad seconds: camera 2 small keeps its rate", one >= 5800 && two > 2500);
        if (every[i] < 12) continue;  /* the main video itself climbs only on 10 clean seconds */
        both(100, 6144, 100, 3037);
        th_big = 1;
        clean(60);
        for (int n = 0; n < 45; n++) figures(500, 20, 0);
        gusts(every[i], &one, &two);
        CHECK("45 s of loss, camera 2 big: both climb back between lone bad seconds", one >= 2787 && two > 2500);
        both(100, 6144, 100, 3037);
        au_on = 0;
        mc(0, 20, 60);
        mc(500, 20, 5);
        long sum = 0;
        for (int t = 1; t <= 1200; t++) { mc(t % every[i] ? 0 : 500, 20, 1); if (t > 600) sum += mc_kbps; }
        CHECK("beside a step by hand: the same", sum / 600 > 2500);
    }
    both(100, 6144, 100, 3037);
    clean(60);
    figures(500, 20, 0); clean(5); figures(500, 20, 0);
    gusts(15, &one, &two);
    CHECK("two bad seconds 6 s apart, then lone ones: camera 2 keeps its rate", two > 2500);
}

static void test_the_small_one_climbs_beside_a_big_one_that_is_held(void) {
    both(100, 6144, 100, 3037);
    clean(60);
    for (int n = 0; n < 45; n++) figures(500, 20, 0);
    for (int t = 1; t <= 940; t++) figures(t % 50 ? 0 : 500, 20, 0);
    CHECK("a bad second every 50: camera 2 does not wait for ever for the main video", au_kbps >= 5800 && mc_kbps > 2500);
    both(100, 6144, 100, 3037);
    au_kbps = 2816; au_fail_k = 3000; au_fail_hold = 480; au_since_fail = 100; mc_kbps = mc_ok = 1000;
    clean(10);
    CHECK("held under a rate that failed: it takes what camera 2 has, the sum stays", au_kbps == 3072 && mc_kbps == 744);
    au_kbps = 2816; mc_kbps = mc_ok = 100;
    au_good = 0;
    clean(60);
    CHECK("camera 2 at its lowest: nothing to take, and it does not climb while the wait goes on",
          au_kbps == 2816 && mc_kbps == 100);
    /* The station's figures come 2 s late: a weak link stays the big one's. */
    both(100, 300, 100, 200);
    clean(60);
    int sums[2] = {0, 0};
    long one = 0;
    for (int t = 0; t < 1500; t++) {
        int late = sums[t % 2];
        sums[t % 2] = au_kbps + mc_kbps;
        figures(late > 420 ? 500 : 0, 20, 0);
        if (t >= 300) one += au_kbps;
    }
    CHECK("0,3 / 0,2 on 0,42 with late figures: the main video keeps 250 or more", one / 1200 >= 250);
}

/* What vp_loop does with a silent station, second by second (th_big_look and th_swapped as there). */
static void loop_ms(int64_t from, int64_t to, int heard, int big) {
    for (int64_t t = from; t < to; t += 100) {
        if (heard) th_big_heard_ms = big ? t : -1;
        int was = th_big;
        th_big_look(t);
        if (th_big != was) th_swapped(W, H);
    }
}

static void test_an_outage_is_no_swap(void) {
    for (int had = 0; had < 3; had++) {
        both(100, 6144, 100, 3037);
        clean(60);
        for (int n = 0; n < (had == 2 ? 5 : had); n++) figures(500, 20, 0);
        clean(60);
        loop_ms(0, 3000, 1, 1);
        clean(60);
        CHECK("camera 2 big, both at their highest", th_big && au_kbps == 6144 && mc_kbps == 3037);
        loop_ms(3000, 5000, 0, 0);
        au_kbps = lim_min_k; au_reason = AR_NO_STATION; au_bad = au_good = 0;  /* vp_loop: no station */
        th_outage();
        mc_kbps = TH_LEAST;
        au_clean_run = au_episode_short = 0;
        loop_ms(5000, 15000, 0, 0);
        au_reason = AR_NONE; au_trend = 0; au_fast = 1; au_target = au_good_k;  /* heard again */
        for (int s = 0; s < 12; s++) { loop_ms(15000 + s * 1000, 16000 + s * 1000, 1, 1); clean(1); }
        CHECK("silent 12 s, also after bad seconds before: both back within 12 clean ones", au_kbps == 6144 && mc_kbps == 3037);
    }
    /* A station that comes back with the other camera big (another pilot): a real swap, but in the middle of a return. */
    both(100, 6144, 100, 3037);
    clean(60);
    for (int n = 0; n < 5; n++) figures(500, 20, 0);
    clean(60);
    au_kbps = lim_min_k; au_reason = AR_NO_STATION; th_outage(); mc_kbps = TH_LEAST;
    th_big = 1;
    th_swapped(W, H);
    CHECK("swapped with no station: nothing is given over", au_kbps == 100 && mc_kbps == TH_LEAST);
    au_reason = AR_NONE; au_fast = 1; au_target = au_good_k;
    clean(1);
    th_big = 0;
    th_swapped(W, H);
    clean(12);
    CHECK("…and in the middle of the return: both back as without it", au_kbps == 6144 && mc_kbps == 3037);
}

static void test_a_swap_while_climbing(void) {
    for (int big = 0; big < 2; big++) {
        both(100, 6144, 100, 3037);
        clean(60);
        for (int n = 0; n < 12; n++) figures(500, 20, 0);
        if (big) {
            clean(30);
        } else {
            th_big = 1;
            for (int n = 0; n < 60; n++) figures(500, 20, 0);
            clean(40);
        }
        int one = au_kbps, two = mc_kbps, i;
        th_big = big;
        th_swapped(W, H);
        for (i = 0; i < 60 && (au_kbps < one || mc_kbps < two); i++) clean(1);
        CHECK("a swap while one still climbs, a clean link: neither is under its rate of before for a minute", i < 60);
    }
    both(100, 6144, 100, 3037);
    link_of(99999, 60);
    link_of(5000, 300);
    th_big = 1;
    th_swapped(W, H);
    int bad = 0;
    for (int i = 0; i < 600; i++) { bad += au_kbps + mc_kbps > 5000; link_of(5000, 1); }
    CHECK("a swap on a link of 5000: camera 2 at its highest, few lossy seconds in 10 minutes", mc_kbps >= 2700 && bad < 30);
    th_big = 0;
    th_swapped(W, H);
    bad = 0;
    for (int i = 0; i < 600; i++) { bad += au_kbps + mc_kbps > 5000; link_of(5000, 1); }
    CHECK("…and back: the main video first again, few lossy seconds", au_kbps >= 3500 && bad < 30);
}

static void test_the_order_after_a_swap_ends(void) {
    for (int big = 0; big < 2; big++) {
        both(100, 6144, 100, 3037);
        clean(60);
        for (int n = 0; n < 5; n++) figures(500, 20, 0);
        clean(5);
        th_big = big;
        th_swapped(W, H);
        clean(90);
        CHECK("a swap long over, both at their highest: its order is over too", !th_order && au_kbps == 6144 && mc_kbps == 3037);
    }
}

static void test_both_after_an_outage(void) {
    for (int big = 0; big < 2; big++) {
        both(100, 4096, 100, 3037);
        th_big = big;
        clean(40);
        for (int i = 0; i < 20; i++) figures(0, 20, 1);
        CHECK("no video for 20 s: camera 2 has given way", big ? au_kbps < 4096 : mc_kbps <= 100);
        clean(20);
        CHECK("20 clean seconds later both are back", au_kbps == 4096 && mc_kbps == 3037);
    }
}

/* A firmware without «cap» (Uhiles up to 2.1.51): the same order by its levels; 0 may be its pause. */
static void test_an_older_firmware_by_levels(void) {
    CHECK("the highest level that fits, never its pause", th_fit(500, 1229) == 1 && th_fit(700, 1229) == 2 &&
          th_fit(1229, 1229) == 3 && th_fit(64, 6144) == 1);
    for (int big = 0; big < 2; big++) {
        fresh(2048);
        usb_th_on = pip_auto = 1; pip_full = 1229; th_big = big; th_level = TH_LEVEL_TOP;
        int order = 1;
        for (int i = 0; i < 90; i++) {
            figures(500, 20, 0);
            if (th_level < (big ? TH_LEVEL_TOP : 1) && au_kbps > lim_min_k) order = 0;
            if (!big && au_kbps < 2048 && th_level > 1) order = 0;
        }
        CHECK("an older firmware: the small one first, its last level only with the main video at its lowest",
              order && th_level == 0 && au_kbps == lim_min_k);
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

int main(void) {
    snprintf(au_good_path, sizeof au_good_path, "%s", "uhauto-test.good");
    test_video_lost_steps_down_step_by_step();
    test_figures_back_climb_quickly();
    test_figures_stop();
    test_handover_forgiven_loss_kept();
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
    test_each_camera_its_own_limits();
    usb_th_on = 0; th_level = TH_LEVEL_TOP; fresh(4096);
    test_a_weak_link_the_small_one_first();
    usb_th_on = 0; th_level = TH_LEVEL_TOP; fresh(4096);
    test_the_swap_moves_what_the_link_carries();
    usb_th_on = 0; th_level = TH_LEVEL_TOP; fresh(4096);
    test_lone_bad_seconds_do_not_push_down();
    test_the_small_one_climbs_beside_a_big_one_that_is_held();
    test_an_outage_is_no_swap();
    test_a_swap_while_climbing();
    test_the_order_after_a_swap_ends();
    test_both_after_an_outage();
    usb_th_on = 0; th_level = TH_LEVEL_TOP; fresh(4096);
    test_an_older_firmware_by_levels();
    usb_th_on = 0; th_level = TH_LEVEL_TOP; fresh(4096);
    test_the_cap_moves_calmly();
    test_which_camera_is_big();
    test_a_step_by_hand_of_a_big_camera_two();
    usb_th_on = 0; th_level = TH_LEVEL_TOP; fresh(4096);
    test_camera_two_beside_a_step_by_hand();
    test_a_raised_limit_climbs_quickly();
    remove(au_good_path);
    printf("%d failure(s)\n", failures);
    return failures;
}
