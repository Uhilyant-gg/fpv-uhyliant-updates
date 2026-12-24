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
    remove(au_good_path);
    printf("%d failure(s)\n", failures);
    return failures;
}
