/* Unit tests of the new «Авто»'s core (auto_core.c; src/app/test_agent_auto_core.py builds and runs this). Reports are
 * made by hand, time is only a number: no camera, no station, no network. The whole on links: tools/auto_bench. */
#include "auto_core.c"

#include <stdio.h>

static int failures = 0;
static ac_ctl c;
static int64_t t;

#define CHECK(name, cond)                                                                                     \
    do {                                                                                                      \
        int ok_ = (cond);                                                                                     \
        printf("%s %s (est %.0f enc %d two %d fps %d spares %d why %d)\n", ok_ ? "ok  " : "FAIL", name, c.est, \
               c.out.enc_k, c.out.two_k, c.out.fps, c.out.spares, c.out.why);                                 \
        if (!ok_) failures++;                                                                                 \
    } while (0)

static const ac_limits ONE = {.low_k = 100, .high_k = 6144, .low_f = 10, .high_f = 60, .spares_max = 35, .reserve_k = 60};
static const ac_limits TWO = {.low_k = 100, .high_k = 6144, .low_f = 10, .high_f = 60, .low2_k = 200, .high2_k = 3000,
                              .spares_max = 35, .reserve_k = 60};

static void fresh(const ac_limits *lim, int proven) {
    t = 1000000;
    ac_start(&c, lim, t, proven);
    ac_switch(&c, 1);
    ac_tick(&c, t);
}

/* A report of a link that carries link_k: what is sent arrives, up to that. */
static ac_report calm(int link_k) {
    int sent = c.out.main_k + c.out.two_k;
    return (ac_report){.span_ms = 200, .expected = 100, .recv_k = sent < link_k ? sent : link_k, .link_k = link_k,
                       .gap_ms = 30, .up_ms = 1, .down_ms = 1};
}

static void send(const ac_report *r) {
    t += 100;
    ac_tick(&c, t);
    t += 100;
    ac_feed(&c, t, r);
    ac_tick(&c, t);
}

static void go(int seconds, int link_k) {
    for (int i = 0; i < seconds * 5; i++) {
        ac_report r = calm(link_k);
        send(&r);
    }
}

static void test_base(void) {
    ac_base b = {0};
    ac_over_base(&b, 1000000, -500000);  /* the clocks need not agree: a negative delay is a delay */
    CHECK("the delay is counted over the lowest", ac_over_base(&b, 1500000, -460000) == 40000);
    CHECK("…a new lowest is the base at once", ac_over_base(&b, 2500000, -510000) == 0);
    for (int s = 3; s < 14; s++) ac_over_base(&b, s * 1000000LL, -400000);
    CHECK("a longer route is the usual one after 10 s", ac_over_base(&b, 14000000, -400000) == 0);
    CHECK("a clock set back starts it anew", ac_over_base(&b, 1000000, 7) == 0);
}

static void test_meter(void) {
    ac_meter m;
    ac_meter_start(&m);
    int64_t now = 5000000;
    uint32_t seq = 0xFFFFFFF0u;  /* the numbers wrap on the way */
    ac_meter_take(&m, now);
    for (int f = 0; f < 10; f++) {
        for (int i = 0; i < 5; i++) {  /* 1250 bytes every 2 ms = 5 Mbit/s, 25 kbytes a frame every 33 ms */
            if (!(f == 4 && i == 2)) ac_meter_packet(&m, now + i * 2000, now - 20000, AC_VIDEO, (uint32_t)f, seq, 1250);
            seq++;
        }
        now += 33000;
    }
    ac_report r = ac_meter_take(&m, now);
    CHECK("the link's speed by the spread of the frames", r.link_k > 4700 && r.link_k < 5300);
    CHECK("the lost one is counted, over the wrap too", r.expected == 50 && r.lost == 1);
    CHECK("the way down is the caller's", r.down_ms == -1 && r.up_ms == 0);
    CHECK("a packet from the middle is no frame's end", r.tail == 0);
    ac_meter_packet(&m, now, now - 20000, AC_VIDEO, 99, seq + 1, 1250);
    ac_meter_packet(&m, now + 100, now - 20000, AC_VIDEO, 99, seq, 1250);
    r = ac_meter_take(&m, now + 200000);
    CHECK("a late packet is not a lost one", r.lost == 0 && r.expected == 2);
    /* 100: three of five came; 101: four of five, but its spare came too */
    ac_meter t2;
    ac_meter_start(&t2);
    for (uint32_t i = 0; i < 3; i++) ac_meter_packet(&t2, now + i, 0, AC_VIDEO, 100, i, 1250);
    for (uint32_t i = 5; i < 9; i++) ac_meter_packet(&t2, now + 100 + i, 0, AC_VIDEO, 101, i, 1250);
    ac_meter_packet(&t2, now + 110, 0, AC_SPARE, 101, 0, 1250);
    ac_meter_packet(&t2, now + 200, 0, AC_VIDEO, 102, 10, 1250);
    ac_report r2 = ac_meter_take(&t2, now + 200000);
    CHECK("a frame's end lost with its spares is told from any other loss", r2.lost == 3 && r2.tail == 2);
    ac_meter_packet(&m, now + 300000, -1, AC_VIDEO, 100, seq + 2, 1250);
    r = ac_meter_take(&m, now + 400000);
    CHECK("an agent that does not say when it sent: not known", r.up_ms == -1);
    CHECK("the silence is seen", r.gap_ms >= 100);
}

static void test_split(void) {
    int one, two, was = 1 << 30, was2 = 1 << 30, falls = 1, never = 1, fits = 1, order = 1;
    for (int big = 0; big < 2; big++) {
        ac_limits lim = TWO;
        lim.big2 = big;
        was = was2 = 1 << 30;
        for (int room = 10000; room >= 0; room -= 10) {
            ac_split(room, &lim, &one, &two);
            /* the order between giving way of the two is strict, so one of them may not fall while it is the other's turn */
            if (one > was || (two > was2 && room >= lim.low_k + lim.low2_k)) falls = 0;
            if (two < AC_LEAST2 || one < lim.low_k) never = 0;
            if (room >= lim.low_k + AC_LEAST2 && one + two > room) fits = 0;
            if (!big && two > lim.low2_k && one < lim.high_k) order = 0;
            if (big && one > lim.low_k && two < lim.high2_k) order = 0;
            was = one;
            was2 = two;
        }
    }
    CHECK("less room is never more for anybody", falls);
    CHECK("no camera is ever paused or under its lowest", never);
    CHECK("together never over the room", fits);
    CHECK("the small window gives way first, the full screen comes back first", order);
    ac_split(2000, &ONE, &one, &two);
    CHECK("no camera 2: all to the main one", one == 2000 && two == 0);
}

static void test_up_and_limits(void) {
    fresh(&ONE, 0);
    CHECK("starts low, frames by the table", c.out.enc_k == 1000 && c.out.fps == 30);
    go(8, 50000);
    CHECK("a good link: the owner's highest in 8 s", c.out.enc_k == 6144 && c.out.fps == 60 && c.out.why == AC_TOP);
    int writes = c.out.writes;
    go(20, 50000);
    CHECK("…and not a write more", c.out.writes == writes);
    fresh(&ONE, 3000);
    CHECK("starts from the rate proven before", c.out.enc_k == 3000);
    fresh(&ONE, 0);
    go(10, 3000);
    CHECK("under the measured speed, the controls' share first", c.est <= 3000 * 0.85 - 60 + 1 && c.est > 2000);
    ac_limits lim = ONE;
    lim.high_k = 1500;
    lim.high_f = 25;
    ac_set_limits(&c, &lim);
    go(1, 3000);
    CHECK("a limit moved in flight is obeyed at once", c.out.main_k <= 1500 && c.out.fps <= 25);
}

static void test_link_slower(void) {
    fresh(&ONE, 0);
    go(6, 8000);
    ac_report r = calm(2000);
    r.up_ms = 40;
    r.recv_k = 1900;
    send(&r);
    r.up_ms = 90;
    send(&r);
    CHECK("a queue on the way out: under the speed in two reports", c.out.main_k < 2000 && c.out.why == AC_DOWN_QUEUE);
    CHECK("…and not to the bottom", c.out.main_k >= 800);
    CHECK("…the frames not at the same moment: the cut's full frame would be bigger", c.out.fps == 60);
    for (int i = 0; i < 16; i++) ac_tick(&c, t += 100);
    CHECK("…then by the table", c.out.fps == 30);
    go(8, 8000);
    CHECK("back up when the link is", c.out.main_k > 5000);
}

static void test_route(void) {
    fresh(&ONE, 0);
    go(6, 8000);
    int was = c.out.enc_k, writes = c.out.writes;
    for (int i = 0; i < 10; i++) {
        ac_report r = calm(8000);
        r.up_ms = 80;
        r.down_ms = 70;
        send(&r);
        if (i == 5) CHECK("later both ways: a new route, wait", c.out.why == AC_ROUTE);
    }
    CHECK("…nothing changed", c.out.enc_k == was && c.out.writes == writes);
    fresh(&ONE, 0);
    go(6, 8000);
    for (int i = 0; i < 20; i++) {  /* the medium is shared: our queue makes the way down late too */
        ac_report r = calm(1500);
        r.up_ms = 40 + i * 20;
        r.down_ms = 30 + i * 15;
        send(&r);
    }
    CHECK("later both ways but less arrives: no route, down", c.out.main_k <= 1500);
}

static void test_outage(void) {
    fresh(&ONE, 0);
    go(6, 8000);
    int was = c.out.enc_k;
    ac_report r = calm(8000);
    r.gap_ms = 900;
    r.lost = 60;
    r.up_ms = 300;
    r.recv_k = 900;
    send(&r);
    r = calm(8000);
    r.up_ms = 90;
    send(&r);
    r.up_ms = 30;
    send(&r);
    go(3, 8000);
    CHECK("a break under 1.5 s leaves the quality and the spares", c.out.enc_k >= was && !c.out.spares);
}

/* pct of whatever is sent, or (carries_k) all that is over the link's rate, without a queue. */
static void lossy(int seconds, int pct, int carries_k) {
    for (int i = 0; i < seconds * 5; i++) {
        ac_report r = calm(9000);
        r.expected = 100;
        r.lost = !carries_k ? pct : c.out.main_k > carries_k ? 100 - 100 * carries_k / c.out.main_k : 0;
        r.recv_k = r.recv_k * (100 - r.lost) / 100;
        send(&r);
    }
}

static void test_losses(void) {
    fresh(&ONE, 0);
    go(6, 9000);
    int was = c.out.main_k;
    lossy(15, 5, 0);  /* whatever is sent */
    CHECK("losses a cut does not lessen: the bitrate is back", c.out.main_k >= was * 0.95);
    CHECK("…with more spares, inside the limit", c.out.spares >= 18 && c.out.main_k <= ONE.high_k && c.out.enc_k < c.out.main_k);
    int writes = c.out.writes;
    lossy(20, 5, 0);
    CHECK("…and it is not tried again and again", c.out.writes <= writes + 1);
    fresh(&ONE, 0);
    go(6, 9000);
    lossy(8, 0, 4500);
    CHECK("losses over some rate only: under it", c.est < 4500 && c.est > 3000);
    lossy(15, 0, 4500);
    CHECK("…and it stays there", c.est < 4500);
    ac_limits lim = ONE;
    lim.spares_max = 0;
    fresh(&lim, 0);
    lossy(10, 5, 0);
    CHECK("«Захист від втрат» off: no spares", c.out.spares == 0);
}

static void test_ends_lost(void) {
    fresh(&ONE, 0);
    go(6, 9000);
    int64_t from = t;
    while (t - from < 5000 && c.out.main_k > 4500) {  /* a rate limit: over 4500 the ends of the frames are dropped */
        ac_report r = calm(9000);
        r.lost = r.tail = 100 - 100 * 4500 / c.out.main_k;
        r.recv_k = 4500;
        send(&r);
    }
    CHECK("frames' ends lost: under the limit in a second, without a trial", t - from <= 1200 && c.est > 3000);
    CHECK("…and not the most spares, they would be dropped too", c.out.spares < ONE.spares_max);
}

static void test_no_reports(void) {
    fresh(&ONE, 0);
    go(8, 3000);
    double was = c.est;
    for (int i = 0; i < 3; i++) ac_tick(&c, t += 100);
    CHECK("0.3 s without a report: nothing", c.est == was);
    ac_tick(&c, t += 100);
    CHECK("0.4 s on a nearly full link: down before the news comes", c.est < was * 0.7);
    ac_report r = calm(3000);
    send(&r);
    CHECK("…it was only a break: back at once", c.est >= was * 0.99);
    fresh(&ONE, 0);
    go(8, 50000);
    for (int i = 0; i < 15; i++) ac_tick(&c, t += 100);
    CHECK("the same with room to spare: the quality stays (up to 2.2 s)", c.out.main_k == 6144);
}

static void test_deep_queue(void) {
    fresh(&ONE, 0);
    go(8, 6000);
    for (int i = 1; i <= 3; i++) {
        ac_report r = calm(1500);
        r.up_ms = i * 150;
        r.recv_k = 1400;
        send(&r);
    }
    CHECK("a deep queue: nearly nothing is sent until it is gone", c.est < 400);
    for (int i = 0; i < 3; i++) {
        ac_report r = calm(1500);
        r.recv_k = 400;
        send(&r);
    }
    CHECK("…then at once to what the link carries, never over it", c.est > 800 && c.est <= 1500);
}

static void test_jump_with_room(void) {
    fresh(&ONE, 0);
    go(8, 30000);
    int writes = c.out.writes;
    for (int i = 0; i < 4; i++) {
        ac_report r = calm(30000);
        r.up_ms = 100 - i * 20;
        r.down_ms = 5;
        send(&r);
    }
    CHECK("the way out jumps, the link is five times what is sent: waited out", c.out.main_k == 6144 && c.out.writes == writes);
}

static void test_long_way(void) {
    fresh(&ONE, 0);
    go(6, 9000);
    for (int i = 0; i < 40; i++) {
        ac_report r = calm(9000);
        r.up_ms = 45;
        send(&r);
    }
    CHECK("only the way out longer, all arrives: at most one cut, then back", c.est > 5000);
}

static void test_silence(void) {
    fresh(&TWO, 0);
    go(8, 20000);
    int two = c.out.two_k;
    CHECK("both cameras at their highest", c.out.main_k == 6144 && two == 3000);
    for (int i = 0; i < 21; i++) ac_tick(&c, t += 100);
    CHECK("2.1 s of silence: not yet", c.out.main_k == 6144);
    for (int i = 0; i < 2; i++) ac_tick(&c, t += 100);
    CHECK("2.2 s: the lowest at once, no camera paused", c.out.main_k == 100 && c.out.two_k == AC_LEAST2 && c.out.why == AC_NO_STATION);
    go(4, 20000);
    CHECK("the station is back: the rate too", c.out.main_k > 5000);
    ac_report none = {.span_ms = 200, .up_ms = -1, .down_ms = -1, .gap_ms = 200};
    for (int i = 0; i < 40; i++) send(&none);
    CHECK("the station is there, the video is not: down by steps", c.out.main_k < 200 && c.out.why == AC_NO_VIDEO);
    CHECK("…such reports count as usable", ac_usable(&c, t));
}

static void test_switch(void) {
    fresh(&ONE, 0);
    ac_start(&c, &ONE, t, 0);
    go(6, 9000);
    CHECK("off by itself: it reckons, today's «Авто» drives", !ac_usable(&c, t) && c.out.main_k > 5000);
    ac_switch(&c, 1);
    CHECK("…switched on: this one, from where it is", ac_usable(&c, t));
    ac_switch(&c, 0);
    CHECK("…and off again", !ac_usable(&c, t));
}

/* Telemetry is the first to come after an outage; the video's hole is told by the report after that. */
static void test_outage_told_late(void) {
    fresh(&ONE, 0);
    go(8, 9000);
    for (int i = 0; i < 30; i++) ac_tick(&c, t += 100);
    ac_report none = {.span_ms = 200, .up_ms = -1, .down_ms = -1, .gap_ms = 200};
    send(&none);
    for (int i = 0; i < 3; i++) {
        ac_report r = calm(9000);
        r.expected = 400;
        r.lost = i ? 0 : 350;
        send(&r);
    }
    go(5, 9000);
    CHECK("an outage's hole told a report later is no loss: the rate is back", c.out.main_k > 5000 && !c.ceil && !c.trial);
}

static void commands(int n, int late_ms) {  /* 20 ms apart, reports as ever */
    for (int i = 0; i < n; i++) {
        t += 20;
        ac_control(&c, t, late_ms);
        if (i % 10 == 9) {
            ac_report r = calm(10000);
            ac_feed(&c, t, &r);
        }
        if (i % 5 == 4) ac_tick(&c, t);
    }
}

static void test_commands(void) {
    fresh(&ONE, 0);
    go(8, 10000);
    commands(50, 5);
    double was = c.est;
    for (int i = 0; i < 10; i++) ac_tick(&c, t += 100);
    CHECK("the commands just stop (a break): nothing is given up", c.est == was && !c.ctl_late);

    commands(50, 5);
    was = c.est;
    for (int late = 20; late <= 120; late += 20) {
        t += 40;
        ac_control(&c, t, late);
        ac_tick(&c, t);
    }
    CHECK("later and later, not late yet: nothing yet", c.est == was);
    for (int i = 0; i < 3; i++) ac_tick(&c, t += 100);
    CHECK("…and then none: they stand in our queue, nearly nothing is sent", c.ctl_late && c.est < was * 0.1);
    commands(25, 5);
    CHECK("…on time again: back within half a second", !c.ctl_late && c.est > was * 0.7);

    fresh(&ONE, 0);
    go(8, 10000);
    commands(50, 5);
    was = c.est;
    commands(20, 250);
    CHECK("late steadily: our queue is emptied first", c.est < was * 0.1);
    commands(70, 250);
    CHECK("…they are late without it too: somebody else's, the picture is back", c.est >= was);
    commands(500, 250);
    CHECK("…and it is not tried again and again", c.est >= was);
}

/* A medium both ways share, 3000 kbit/s: a command waits a little behind our frames, if so (or whatever we send). */
/* The link became six times slower: the reports stand in the same queue and still tell of the time before it. */
static void test_commands_stale_reports(void) {
    fresh(&ONE, 0);
    go(20, 6000);
    double was = c.est;
    c.shares = 2;  /* half of the link stays free… */
    c.shares_at = t;
    set_est(&c, c.link * 0.45);
    commands(10, 15);
    int fps = c.out.fps, together = 0;
    for (int late = 60; late < 1500 && !c.ctl_late; late += 20) commands(1, late), ac_tick(&c, t);
    CHECK("…the commands are late all the same: nearly nothing is sent", c.ctl_late && c.est < was * 0.1);
    double low = c.est;
    for (int i = 0; i < 60; i++) {
        t += 20;
        ac_control(&c, t, 1500);
        if (i % 10 == 9) {
            ac_report r = calm(6000);
            r.recv_k = 3000;
            ac_feed(&c, t, &r);
        }
        ac_tick(&c, t);
        if (i < 40 && c.out.fps < fps) together = 1;
    }
    CHECK("old good reports raise nothing", c.ctl_late && c.est <= low);
    CHECK("…and do not say yet that it was not our queue", c.ctl_not_until <= t);
    CHECK("fewer frames only some time after the lower bitrate", !together);
}

/* Lossy reports while the bitrate goes up and down: carries_k = what gets through at most, 0 = a third is lost of any. */
static void losing(int seconds, int carries_k) {
    for (int i = 0; i < seconds * 5; i++) {
        int sent = i / 10 % 2 ? 3000 : 1000;
        ac_report r = calm(8000);
        r.recv_k = !carries_k ? sent * 2 / 3 : sent < carries_k ? sent * 9 / 10 : carries_k;
        r.lost = 100 - 100 * r.recv_k / sent;
        send(&r);
    }
}

static void test_losses_grow(void) {
    fresh(&ONE, 0);
    losing(60, 0);
    CHECK("the sky takes a third of any bitrate: no ceiling for it", c.lossy_top == 0);
    fresh(&ONE, 0);
    losing(60, 900);
    CHECK("no more arrives however much is sent: a ceiling", c.lossy_top > 0 && c.lossy_top < 1500 && c.est < 1700);
    go(300, 8000);
    double top = c.lossy_top;
    go(30, 8000);
    CHECK("the losses are gone: free again in half a minute", c.est > 5000);
    losing(2, 900);
    CHECK("…they are back: at once to what was learned", c.est < top * 2);
    go(1800, 8000);
    CHECK("…and forgotten in the end", c.lossy_top == 0);
}

static void test_breaking(void) {
    fresh(&ONE, 0);
    go(10, 8000);
    int tried = 0;
    for (int i = 0; i < 100; i++) {  /* a break every 1.6 s, a tenth lost between them */
        ac_report r = calm(8000);
        r.lost = 10;
        if (i % 8 == 0) r.gap_ms = 600, r.lost = 60;
        send(&r);
        tried |= c.trial;
    }
    CHECK("a link that keeps breaking: the losses between the breaks are looked at", tried);
}

static void crowded(int seconds, int ours) {
    for (int i = 0; i < seconds * 50; i++) {
        t += 20;
        ac_control(&c, t, !ours || c.out.main_k > 1800 ? 15 : 1);
        if (i % 10 == 9) {
            ac_report r = calm(3000);
            ac_feed(&c, t, &r);
        }
        if (i % 5 == 4) ac_tick(&c, t);
    }
}

static void test_half_free(void) {
    fresh(&ONE, 0);
    go(20, 3000);
    double was = c.est;
    CHECK("no command waits: the link is filled", was > 3000 * 0.6);
    crowded(15, 1);
    CHECK("they wait behind our frames: half of the link stays free", c.est < 3000 * 0.55 && c.est > 3000 * 0.3);
    crowded(60, 1);
    CHECK("…and it stays so, since it helps", c.shares == 2 && c.est < 3000 * 0.55);

    fresh(&ONE, 0);
    go(20, 3000);
    crowded(40, 0);
    CHECK("they wait as much without it: the link is filled again", !c.shares && c.est > was * 0.9);
}

static void test_repeats(void) {
    ac_asker a = {0};
    uint32_t want[AC_ASK_MAX];
    int64_t us = 1000000;
    ac_ask_packet(&a, us, 65530);
    ac_ask_packet(&a, us, 65533);
    CHECK("two packets missing: maybe only changed over, not asked yet", ac_ask_take(&a, us + 1000, 40, 120, want) == 0);
    int n = ac_ask_take(&a, us + 6000, 40, 120, want);
    CHECK("…then both are asked for", n == 2 && want[0] + want[1] == 65531 + 65532);
    CHECK("…once in a round trip", ac_ask_take(&a, us + 30000, 40, 120, want) == 0);
    CHECK("the frame waits for them", ac_ask_waits(&a, us + 30000, 120, 65530, 65534));
    ac_ask_packet(&a, us + 40000, 65531);
    n = ac_ask_take(&a, us + 70000, 40, 120, want);
    CHECK("one came: only the other again", n == 1 && want[0] == 65532);
    ac_ask_done(&a, 65530, 65534);
    CHECK("the spares mended the frame: nothing is asked", ac_ask_take(&a, us + 200000, 40, 120, want) == 0 && a.n == 0);
    ac_ask_packet(&a, us + 210000, 65540);
    CHECK("not come in time: given up", ac_ask_take(&a, us + 400000, 40, 120, want) == 0 && a.n == 0);
    ac_ask_packet(&a, us + 900000, 65560);
    CHECK("a long hole is an outage: a full frame, not its packets", a.n == 0);
    ac_ask_packet(&a, us + 901000, 65700);
    CHECK("too many at once: the same", a.n == 0);
}

static void test_old_station(void) {
    fresh(&ONE, 2000);
    CHECK("no report yet: today's «Авто» goes on", !ac_usable(&c, t));
    for (int i = 0; i < 50; i++) {
        ac_report r = calm(9000);
        r.up_ms = -1;
        send(&r);
    }
    CHECK("reports without the camera's times: the same", !ac_usable(&c, t) && c.out.main_k == 2000);
    go(1, 9000);
    CHECK("whole reports: this one", ac_usable(&c, t));
    CHECK("…1.5 s without them: today's again", !ac_usable(&c, t + AC_REPORT_OLD + 1));
}

static void test_frames(void) {
    static const struct { int k, f; } want[] = {{150, 10}, {300, 15}, {1000, 30}, {4000, 30}, {5000, 60}};
    int ok = 1;
    for (int i = 0; i < 5; i++) {
        fresh(&ONE, want[i].k);
        if (c.out.fps != want[i].f) ok = 0;
    }
    CHECK("frames by the station's table when the clarity is not known", ok);
    fresh(&ONE, 0);
    for (int i = 0; i < 40; i++) {
        ac_report r = calm(2000);
        r.qp = 46;
        send(&r);
    }
    CHECK("a coarse picture: fewer frames", c.out.fps < 30 && c.out.fps >= 10);
    for (int i = 0; i < 200; i++) {
        ac_report r = calm(2000);
        r.qp = 24;
        send(&r);
    }
    CHECK("a fine one: more, up to the limit", c.out.fps == 60);
}

/* Any reports whatever: inside the limits, never a pause, the same answer twice. */
static void test_anything(void) {
    int ok = 1, same = 1;
    uint64_t sum[2] = {0, 0};
    for (int run = 0; run < 2; run++) {
        uint32_t x = 12345;
#define ANY(n) ((int)((x = x * 1664525u + 1013904223u) >> 8) % (n))
        ac_limits lim = TWO;
        fresh(&lim, 0);
        for (int i = 0; i < 20000; i++) {
            ac_report r = {ANY(1500), ANY(300), 0, ANY(200000), ANY(3) ? ANY(100000) : 0, ANY(2500), ANY(900) - 1, ANY(900) - 1, 0, ANY(52)};
            r.tail = ANY(3) ? 0 : ANY(5);
            if (r.expected) r.lost = ANY(r.expected + 1);
            if (!ANY(50)) {
                lim.low_k = 64 + ANY(500);
                lim.high_k = lim.low_k + ANY(8000);
                lim.low2_k = 64 + ANY(300);
                lim.high2_k = ANY(3) ? lim.low2_k + ANY(3000) : 0;
                lim.big2 = ANY(2);
                ac_set_limits(&c, &lim);
            }
            ac_feed(&c, t += ANY(3000), &r);
            const ac_out *o = ac_tick(&c, t);
            if (o->enc_k <= 0 || o->fps < 10 || o->fps > 60 || o->spares < 0 || o->spares > 35) ok = 0;
            if (lim.high2_k > 0 ? o->two_k < AC_LEAST2 : o->two_k != 0) ok = 0;
            if (!(c.est >= least(&c) && c.est <= most(&c))) ok = 0;
            if (o->main_k > lim.high_k || o->two_k > (lim.high2_k > AC_LEAST2 ? lim.high2_k : AC_LEAST2) || o->enc_k > o->main_k) ok = 0;
            sum[run] = sum[run] * 31 + (uint64_t)(o->enc_k + o->fps * 7 + o->two_k * 3);
        }
    }
    same = sum[0] == sum[1];
    CHECK("any reports: inside the limits, never a pause", ok);
    CHECK("the same reports, the same answers", same);
}

int main(void) {
    fresh(&ONE, 0);
    test_base();
    test_meter();
    test_split();
    test_up_and_limits();
    test_link_slower();
    test_route();
    test_outage();
    test_losses();
    test_ends_lost();
    test_no_reports();
    test_deep_queue();
    test_jump_with_room();
    test_long_way();
    test_silence();
    test_switch();
    test_outage_told_late();
    test_commands();
    test_commands_stale_reports();
    test_losses_grow();
    test_breaking();
    test_half_free();
    test_repeats();
    test_old_station();
    test_frames();
    test_anything();
    printf("%d failure(s)\n", failures);
    return failures;
}
