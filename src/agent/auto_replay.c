/* «Авто» of the camera on a recorded link, second by second (tools/auto_replay.py builds and runs this; the profiles of
 * a real Starlink flight are tools/virtual_camera/profiles). uhagent.c is included whole with its main renamed, as in
 * test_auto_loop.c: the very functions the camera runs, with the figures the station would have reported.
 *
 *     auto_replay <lowest kbps> <highest kbps> <ping limit ms> <reaction 0..2> <gap as loss 0|1> <both ways 0|1>  < seconds
 *
 * stdin: one second of the link a line, "lost loss100 ping jitter". stdout: one second a line, "kbps fps reason why
 * pause". Between the link and «Авто» stands what the station and the agent's own loop do with the figures:
 *   - the ping goes as unknown for 6 s after the video was lost or paused (video_presets.py, PING_AFTER_PAUSE_S);
 *   - with <gap as loss> 1 the second the video returns in carries the packets of the outage as loss, as RtpStats
 *     counts them (rtp_relay.py; a jump of 3000 packets and more is a new stream, not loss: video_fec.JUMP). Whether
 *     the station still says «lost» in that second is not known without a real outage, so both ways can be run;
 *   - after «Авто» asked for a pause the loop takes no figures for AU_PAUSE_MS + AU_PAUSE_SKIP_MS (vp_loop);
 *   - a profile knows only the way drone -> pilot. With <both ways> 0 the way up lives through every outage (the camera
 *     hears the station say «no video»: the quiet path, au_quiet_second). With 1 it dies with the video: after
 *     VP_LINK_OUT_MS the camera goes to the lowest at once («no station», the same lines as in vp_loop) and climbs
 *     quickly when it hears the station again. Which of the two a Starlink outage is, the logs do not say.
 * The link here never answers the bitrate: a recorded second is as bad at 100 kbit/s as at 6 Mbit/s. */
#define main uhagent_main
#include "uhagent.c"
#undef main

enum { W = 1280, H = 720 };

enum { PING_AFTER_PAUSE_S = 6, SEQ_JUMP = 3000, PACKET_BYTES = 1200 };

/* The camera has not heard the station for VP_LINK_OUT_MS: vp_loop's own lines, kept word for word. */
static void no_station(void) {
    int fhigh = lim_max_f < fps_cap_for(W, H) ? lim_max_f : fps_cap_for(W, H);
    if (au_kbps != tot_low() || au_reason != AR_NO_STATION) {
        au_kbps = tot_low();
        int c = fps_ceiling(au_kbps, lim_min_f, fhigh);
        if (au_fps > c) au_fps = c;
        au_reason = AR_NO_STATION; au_why = 0; au_trend = 1; au_bad = au_good = 0;
        th_outage();
        th_level = 0;
        au_clean_run = au_episode_short = 0;
    }
    au_quiet = au_figs_seen = 0;
}

static void station_again(void) {
    if (au_reason != AR_NO_STATION) return;
    au_reason = AR_NONE;
    au_trend = 0;
    au_fast = 1;
    au_target = au_good_k;
    au_trip = 0;
}

int main(int argc, char **argv) {
    if (argc != 7) {
        fprintf(stderr, "auto_replay <lowest kbps> <highest kbps> <ping limit ms> <reaction 0..2> <gap as loss 0|1> <both ways 0|1>\n");
        return 2;
    }
    snprintf(au_good_path, sizeof au_good_path, "/tmp/uh-auto-replay-%d.good", (int)getpid());
    lim_min_k = atoi(argv[1]); lim_max_k = atoi(argv[2]); lim_delay = atoi(argv[3]); lim_react = atoi(argv[4]);
    int gap_as_loss = atoi(argv[5]), both_ways = atoi(argv[6]);
    lim_min_f = 10; lim_max_f = 60;
    sensor_fps = 0;
    au_since_fail = AU_FAIL_MEMORY;
    au_start(0, 0, W, H);  /* a camera just switched on: no rate proven yet */
    int lost, loss100, ping, jitter;
    int skip = 0, out_run = 0, gap = 0, since_out = PING_AFTER_PAUSE_S;
    while (scanf("%d %d %d %d", &lost, &loss100, &ping, &jitter) == 4) {
        if (skip > 0) {  /* the video is paused, then its figures are skipped: «Авто» is not asked */
            if (skip-- > AU_PAUSE_SKIP_MS / 1000) since_out = 0;  /* the station sees the pause itself only */
            else since_out++;
            out_run = gap = 0;
            printf("%d %d %d %d 0\n", au_kbps, au_fps, au_reason, au_why);
            continue;
        }
        if (lost) since_out = 0; else since_out++;
        if (since_out < PING_AFTER_PAUSE_S) ping = -1;
        int pps = au_kbps * 125 / PACKET_BYTES > au_fps ? au_kbps * 125 / PACKET_BYTES : au_fps;
        if (lost) {
            gap += pps;  /* the camera goes on sending at its bitrate of this second */
            if (both_ways && ++out_run * 1000 > VP_LINK_OUT_MS) {
                no_station();
                printf("%d %d %d %d 0\n", au_kbps, au_fps, au_reason, au_why);
                continue;
            }
            if (!both_ways) out_run++;
        } else {
            if (out_run && gap_as_loss && gap < SEQ_JUMP && 10000 * gap / (gap + pps) > loss100)
                loss100 = 10000 * gap / (gap + pps);
            out_run = gap = 0;
            station_again();
        }
        rep_valid = 1;
        rep_lost = lost; rep_loss100 = loss100; rep_ping = ping; rep_jitter = jitter;
        au_pause_req = 0;
        au_second(W, H);
        printf("%d %d %d %d %d\n", au_kbps, au_fps, au_reason, au_why, au_pause_req);
        if (au_pause_req) skip = (AU_PAUSE_MS + AU_PAUSE_SKIP_MS) / 1000;
    }
    unlink(au_good_path);
    return 0;
}
