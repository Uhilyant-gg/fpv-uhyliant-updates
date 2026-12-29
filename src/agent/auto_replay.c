/* «Авто» of the camera on a recorded link, second by second (tools/auto_replay.py builds and runs this; the profiles of
 * a real Starlink flight are tools/virtual_camera/profiles). uhagent.c is included whole with its main renamed, as in
 * test_auto_loop.c: the very functions the camera runs, with the figures the station would have reported.
 *
 *     auto_replay <lowest kbps> <highest kbps> <ping limit ms> <reaction 0..2>  < seconds
 *
 * stdin: one second a line, "lost loss100 ping jitter". stdout: one second a line, "kbps fps reason why pause".
 * The link here never answers the bitrate: a recorded second is as bad at 100 kbit/s as at 6 Mbit/s. */
#define main uhagent_main
#include "uhagent.c"
#undef main

enum { W = 1280, H = 720 };

int main(int argc, char **argv) {
    if (argc != 5) {
        fprintf(stderr, "auto_replay <lowest kbps> <highest kbps> <ping limit ms> <reaction 0..2>\n");
        return 2;
    }
    snprintf(au_good_path, sizeof au_good_path, "/tmp/uh-auto-replay-%d.good", (int)getpid());
    lim_min_k = atoi(argv[1]); lim_max_k = atoi(argv[2]); lim_delay = atoi(argv[3]); lim_react = atoi(argv[4]);
    lim_min_f = 10; lim_max_f = 60;
    sensor_fps = 0;
    au_since_fail = AU_FAIL_MEMORY;
    au_start(0, 0, W, H);  /* a camera just switched on: no rate proven yet */
    int lost, loss100, ping, jitter;
    while (scanf("%d %d %d %d", &lost, &loss100, &ping, &jitter) == 4) {
        rep_valid = 1;
        rep_lost = lost; rep_loss100 = loss100; rep_ping = ping; rep_jitter = jitter;
        au_pause_req = 0;
        au_second(W, H);
        printf("%d %d %d %d %d\n", au_kbps, au_fps, au_reason, au_why, au_pause_req);
    }
    unlink(au_good_path);
    return 0;
}
