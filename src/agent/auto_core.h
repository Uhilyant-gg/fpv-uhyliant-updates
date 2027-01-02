/* The new «Авто» for the live video: the controller alone, no I/O, no clock of its own, no global state (task of
 * 2026-12-25; NOT wired into uhagent.c, NOT in any build, never seen a camera or a Starlink: only tools/auto_bench).
 *
 * Two halves. The METER is what the station would do with every packet of the camera (here in C as the reference and
 * for the simulator; the station would have it in Python). The CONTROLLER is what the camera would do with the
 * station's reports, several a second. What today's «Авто» (au_second) cannot do and this one can:
 *  - the link's speed is MEASURED: a frame leaves the camera at once and arrives spread out by the slowest link on the
 *    way; bytes / spread = that link's speed (the idea of SQP, arXiv 2207.11857), so it need not fill the link to find it;
 *  - a queue is seen when it starts (delay over the lowest), not when packets are lost;
 *  - a jump of the delay while the link is much quicker than what is sent = the route changed (a Starlink
 *    reconfiguration), waited out; else the camera sends too much, lowered at once. Delay up in BOTH directions says the
 *    same, but weaker: needed only where the speed is not known;
 *  - losses at the frames' very ends = a rate limit or a short queue: lowered at once, no spares; any other losses
 *    without a queue get spare packets; whether a lower bitrate helps is tried once.
 * It is off until ac_switch(). An old station sends no such reports: ac_usable() stays 0 all the same and the agent goes on with au_second as today. */
#ifndef AUTO_CORE_H
#define AUTO_CORE_H

#include <stdint.h>

/* ---- the station's half ---- */

typedef struct {
    int span_ms;    /* the time it covers */
    int expected;   /* the main video's packets by their numbers… */
    int lost;       /* …and how many of them did not come (before the spares mended any) */
    int recv_k;     /* everything of the camera's that arrived, kbit/s on the wire */
    int link_k;     /* the link's speed by the frames' spread, kbit/s; 0 = no frame long enough */
    int gap_ms;     /* the longest silence between two packets */
    int up_ms;      /* the camera's way to the station: delay over the lowest; -1 = not known */
    int down_ms;    /* the station's way to the camera, the same; -1 = not known */
    int tail;       /* of the lost ones: at a frame's very end, none of its spares came either. A short queue or a rate
                     * limit drops just these; a link that loses by itself drops any */
    int qp;         /* the picture's coarseness, 0 = not known (see tools/auto_bench/REPORT_UA.md) */
} ac_report;

#define AC_BASE_N 10 /* the lowest delay is looked for in the last 10 s, a second a slot */
typedef struct {
    int64_t low[AC_BASE_N];
    int64_t slot;
    int n;
} ac_base;
/* A one-way delay (the two clocks need not agree: only its change counts) → over the lowest of the last 10 s, µs. */
int64_t ac_over_base(ac_base *b, int64_t now_us, int64_t delay_us);

/* The frame of one camera whose packets are coming. */
typedef struct {
    uint32_t frame;
    int64_t first_us, last_us;
    int bytes, since, packets;
} ac_train;

typedef struct {
    ac_base base;
    int64_t from_us, last_us;
    int64_t gap_us, up_us;
    int64_t bytes;
    int seen, lost, tail, started, numbered, spares;
    uint32_t last_frame;
    uint32_t next_seq;
    ac_train train[2]; /* the main video's, camera 2's */
    int64_t sum_bytes, sum_us;
} ac_meter;

void ac_meter_start(ac_meter *m);
enum { AC_OTHER, AC_VIDEO, AC_SPARE, AC_CAMERA2 };
/* Every packet of the camera's: the main video's (seq = its number), a spare of that frame, camera 2's, anything else
 * (telemetry, sound: it only fills the link). sent_us: when the camera sent it, by the camera's clock; < 0 = the agent
 * does not say. */
void ac_meter_packet(ac_meter *m, int64_t now_us, int64_t sent_us, int kind, uint32_t frame, uint32_t seq, int bytes);
/* The figures since the last call. down_ms / qp are the caller's. */
ac_report ac_meter_take(ac_meter *m, int64_t now_us);

/* ---- repeats: a lost packet is asked for again ----
 * The station's half: what is missing and whether its frame is worth waiting for. A long hole is not asked for: a fresh
 * full frame is quicker than all of its packets. */
#define AC_ASK_MAX 64
#define AC_AGAIN_SHARE 0.2 /* the camera: repeats take this much of the video's bitrate at most */
typedef struct {
    uint32_t seq;
    int64_t missed_us, asked_us;
} ac_hole;
typedef struct {
    ac_hole hole[AC_ASK_MAX];
    int n, started;
    uint32_t next;
    int64_t last_us;
} ac_asker;
void ac_ask_packet(ac_asker *a, int64_t now_us, uint32_t seq);           /* a video packet or a repeat came */
void ac_ask_done(ac_asker *a, uint32_t from, uint32_t to);               /* these are not needed: the frame is whole */
int ac_ask_take(ac_asker *a, int64_t now_us, int rtt_ms, int wait_ms, uint32_t *out); /* → how many to ask for now */
int ac_ask_waits(const ac_asker *a, int64_t now_us, int wait_ms, uint32_t from, uint32_t to); /* is the frame waited for? */

/* ---- the camera's half ---- */

typedef struct {
    int low_k, high_k;    /* the main video's «Авто», kbit/s, its spares inside */
    int low_f, high_f;    /* its frames */
    int low2_k, high2_k;  /* camera 2's «Авто» (what its picture can use already in high2_k); high2_k 0 = none */
    int big2;             /* camera 2 is on the full screen */
    int spares_max;       /* % the spares may take, 0 = «Захист від втрат» off */
    int reserve_k;        /* the telemetry's, the controls' and the sound's share, taken off first */
} ac_limits;

enum { AC_START, AC_HOLD, AC_UP, AC_TOP, AC_DOWN_LINK, AC_DOWN_QUEUE, AC_DOWN_LOSS, AC_ROUTE, AC_BACK, AC_NO_VIDEO,
       AC_NO_STATION };

typedef struct {
    int main_k;   /* the main video with its spares */
    int enc_k;    /* …without them: what the encoder is told */
    int two_k;    /* camera 2, 0 = there is none; never under AC_LEAST2 while there is one */
    int spares;   /* % */
    int fps;
    int why;      /* AC_* */
    int writes;   /* how many times enc_k or fps changed, ever: each may cost a full frame (REPORT_UA.md) */
} ac_out;

#define AC_LEAST2 64

typedef struct {
    ac_limits lim;
    ac_out out;
    int64_t now, heard, wrote, calm_since, settle_until, cut_at, freeze_since, spare_ms, dead_since;
    int on;             /* ac_switch */
    int have;           /* reports usable for this controller came */
    double est;         /* what the link carries, all of the camera's together, kbit/s */
    double link;        /* the measured speed, smoothed; 0 = not yet */
    double link_was[3]; /* the last measured ones: one odd frame changes nothing */
    int link_n;
    double link_last, recv;
    double ceil, ceil_link; /* sent more than this lately and it did not fit; the measured speed at that time */
    double fail_k;
    int loss_steps, by_loss, hold;      /* …seen by losses, not by a queue; how long it is not tried again, ms */
    double loss, tails; /* tails: how many of the last reports lost frames' ends */
    int up_off, up_last, cut_up;
    double cut_from;
    int cut_open;
    /* does a lower bitrate help against the losses? */
    int trial;
    int64_t trial_at, random_until, queue_since, steady_since, link_at, lossy_since;
    double pre_lost, pre_seen, trial_from, trial_loss, trial_lost, trial_seen, trial_recv, trial_ms;
    double before;      /* the estimate before the station went silent */
    double qp;
    int64_t qp_since, fps_since;
    int fps_qp;
    int every;          /* ms between two reports */
    int deep;           /* the queue was so deep that nearly nothing was sent; back at once when it is gone */
    int gone;           /* there was no station or no video: the first good report brings the rate back */
    double noise;       /* how much the delay jumps by itself from report to report, ms (a Starlink: 10…40) */
    double link_mem;    /* the last measured speed; at a low rate a frame is one packet and measures nothing */
    int64_t mem_at;
    int was_gap;        /* the last report had an outage in it: its losses may be told by this one */
    int64_t ctl_heard;  /* the pilot's last command that was on time, 0 = none comes */
    int64_t ctl_any;    /* …the last one of all… */
    int ctl_ms;         /* …and how late it was */
    int ctl_late;       /* 1 = they stand in our queue: nearly nothing is sent… */
    double ctl_from;    /* …instead of this… */
    int64_t ctl_since;  /* …since then */
    int64_t ctl_not_until; /* it was not our queue: not tried until then */
    double ctl_slow;    /* the share of the commands that wait a little, of late */
    int64_t slow_since;
    int shares;         /* 1 = tried: do they wait less with half of the link free? 2 = they do, so it stays free */
    double shares_was;  /* …their share before it */
    int64_t shares_at;
    int64_t shares_not_until; /* it did not help: not tried until then */
    int hushed;         /* lowered because no report came… */
    double hush_from;   /* …from this */
    double grow_n, grow_x, grow_y, grow_xx, grow_xy; /* of the lossy reports of late: logs of what was sent and what arrived */
    int64_t grow_at, grow_lost; /* looked at; the last lossy report */
    double lossy_top;   /* while there are losses, more than this only makes more of them; 0 = nothing says so */
} ac_ctl;

/* proven_k: the last rate the link held in this boot, 0 = none. */
void ac_start(ac_ctl *c, const ac_limits *lim, int64_t now_ms, int proven_k);
void ac_set_limits(ac_ctl *c, const ac_limits *lim);
void ac_feed(ac_ctl *c, int64_t now_ms, const ac_report *r);
/* A command of the pilot's came, this much later than the quickest one. They come 50 times a second: that they get later
 * is seen here, on the camera, sooner than any report tells it. On a medium both ways share they stand in our own queue. */
void ac_control(ac_ctl *c, int64_t now_ms, int late_ms);
/* Every 100 ms or so; what to send now. */
const ac_out *ac_tick(ac_ctl *c, int64_t now_ms);
/* The switch: OFF after every ac_start. Off, it reckons all the same (its figures can be logged beside today's «Авто» and
 * compared on a real link), but ac_usable() stays 0, so today's goes on driving the encoder. */
void ac_switch(ac_ctl *c, int on);
int ac_usable(const ac_ctl *c, int64_t now_ms); /* 1 = the encoder follows ac_tick, 0 = today's «Авто» */
int ac_may_repeat(const ac_ctl *c); /* 0 while our own queue is being emptied: the controls come first */

/* The room for both cameras → each one's: the small one gives first down to its own lowest, then the big one to its own,
 * and only then camera 2 goes under its own, to AC_LEAST2; back in the opposite order. */
void ac_split(int room, const ac_limits *lim, int *main_k, int *two_k);

#endif
