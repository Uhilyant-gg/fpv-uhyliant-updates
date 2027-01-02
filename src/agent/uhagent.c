/*
 * FPV Uhyliant camera agent (P0.12): the camera's status for the station and the drone's controls over IP.
 *
 * The station starts the agent whenever it connects the camera (owner, 2026-12-05: «агент завжди, керування
 * окремо»): it answers the station's status requests with its own state, the chip's temperature, the load and
 * what the video encoder really sends (majestic's /metrics lines about venc, read on the camera itself). It
 * writes to the flight controller only when the config says control=1, which the station sets only when the
 * pilot switched «Керування дроном через станцію» on, on the ground.
 *
 * The station sends the radio's channels (µs) over UDP; the agent passes them to the flight controller's
 * UART 50 times a second (MSP_SET_RAW_RC, MAVLink RC_CHANNELS_OVERRIDE, or CRSF RC_CHANNELS_PACKED on the flight
 * controller's receiver port: owner 2026-12-10, «на польотнику режим crsf, тож камера має автоматично це виявити і
 * посилати сигнал crsf»; the camera's boot scan names that port, rc_port= below). When the station's frames stop
 * for longer than the timeout, the failsafe chosen by the pilot applies, like a radio receiver's:
 *   stop   - send nothing: the flight controller's own failsafe takes over (recommended);
 *   hold   - keep the last channels for hold_ms, then stop;
 *   values - send the pilot's failsafe channels.
 *
 * Frames are accepted only with a valid HMAC-SHA256 tag made with the session key the station wrote over
 * SSH (/etc/uhagent.conf, 0600, deleted by the station once the agent has read it); the key itself never
 * goes on the wire. The sequence number must grow for the whole session (one key = one session), so an
 * old frame can never be played again. Status answers (type 2) tell the station the agent's state and the
 * camera's health and are tagged the same way.
 *
 * The station sends every control frame twice, ≈5 ms apart (owner, 2026-12-05, «К1»): the copy carries the same
 * sequence number and tag, so it is dropped quietly here (counted as a copy, never as an error) and a frame is
 * never applied twice or late.
 *
 * Spare packets for the video (FEC, owner, 2026-12-05, «В1»): the agent watches the RTP video majestic sends
 * out (a packet socket, outgoing UDP that looks like RTP video) and after each frame sends a few Reed–Solomon
 * parity packets to the same address and port, from the same source port (a raw socket), so they pass the same
 * routers and firewalls as the video. The video itself is never touched or delayed. How many: the percent the
 * station asks for in every status request (0 = none, the packet socket is closed then). Format and math:
 * the station's video_fec.py.
 *
 * The video encoder's own controls (protocol type 3, «міст до енкодера»): on our own firmware the encoder (Waybeam)
 * has a local HTTP API without a login that listens on the camera itself only. The station sends the path of one
 * request ("/api/v1/set?video0.bitrate=4096", "/request/idr"; nothing else is passed), tagged like every frame; the
 * agent makes the request on the camera in its own thread and answers with the HTTP status and the start of the body.
 * With watch=1 the agent also counts the bytes of the video it watches and reports that bitrate when the encoder
 * has no /metrics of its own (Waybeam).
 *
 * The flight controller's data (protocol v5, owner, 2026-12-07, «запускай»): the station used to read the FC's UART
 * through an SSH session running `cat` (≈10 % of the camera's CPU in dropbear). Now the agent reads the port named in
 * its config (the port and speed the station found) while the station's status requests ask for it, and sends the
 * bytes as they come, in tagged numbered pieces (type 0x84, ≤1200 bytes), to the station's address. It never changes
 * the port's speed (the station's search set it; a port at another speed is not read: the station falls back to
 * SSH). It writes to the port only (a) the channels with control=1, as before, and (b) MSP "read" questions the
 * station asks (type 4: command ids only, each checked against a fixed list of read-only MSP commands; the agent
 * builds the frame itself, with no payload). MAVLink and CRSF are only read. (Beside the agent the boot scan's holding
 * process writes one zero byte every few minutes to the CRSF receiver input: sc_wake.) The port is closed again when the
 * station stops asking (3 s), so the station's own UART check can use it.
 *
 * Config, one key=value per line:
 *   key=<32 hex>  udp=5770  control=0|1|2   (2: off until the station's status request switches it on)
 *   id=<16 hex>  name=<text>  keys=/tmp/uhagent.keys   (the starting station = the first pilot; other stations'
 *                                                        key files: see struct slot)
 *   port=/dev/ttyS2  baud=115200  protocol=msp|mavlink|crsf   (the flight controller: read on request; written
 *                                                              only with control on and the MSP questions above)
 *   rc_port=/dev/ttyS3  rc_baud=420000  rc_protocol=crsf|msp|mavlink   (where the channels go when not as `port`'s
 *                         protocol on `port`: the flight controller's CRSF receiver input the boot scan found. The
 *                         agent never sets its speed (the scan did, and holds it): at another speed it gets nothing)
 *   held=/tmp/uh-uart-boot   (the ports the boot scan holds open: their line settings are never touched)
 *   heard=/tmp/uhagent.heard (the last signed status request, «at=<uptime s>», at most every HEARD_EVERY_MS: Uhiles'
 *                             uhguard counts the station as there while it comes; empty = not written)
 *   start=1                   (direct tunnels, PR 3: this station knows «a key of its own per start»: see struct slot.
 *                              Also a line of a station's key file. Without it: the key as it is, as before)
 *   armed=/tmp/uhagent.armed  (what the flight controller itself says, «armed=1|0|u», «at=<uptime s>», «fly=1|0», for Uhiles'
 *                              uhwg: see «Is the drone armed?»; empty = not written)
 *   take=1                    (the agent the image starts at boot, S97uhagent: status only, but the station whose key it
 *                              has may give it the controls, type 11: see «the controls after a restart in flight»)
 *   failsafe=stop|hold|values  timeout_ms=500  hold_ms=3000  hold_long_ms=  fs=1500,1500,1000,1500,...
 *   metrics=127.0.0.1:80  temp_cmd=ipcinfo --temp      (tests point them elsewhere)
 *   heat=870,1000             (the chip's temperatures, 0.1 °C, from which the video is eased: see «heat» below)
 *   fec=0                     (spares in %, until the station asks otherwise)
 *   encoder=127.0.0.1:80      (the encoder's local HTTP API for type 3; empty = none)
 *   zone=127.0.0.1:5771       (Uhiles' uh_zone fast path for type 6; default: the encoder's host, port 5771; empty
 *                              = none)
 *   watch=0|1                 (1: watch the outgoing video even without spares, to count its bitrate)
 *   prio=1                    (0: no priority for the telemetry and the controls: tools/virtual_camera/net_priority.py's
 *                              «before» only)
 *   presets=/etc/uhpresets.conf  (where the station's video presets are kept on the camera; with encoder= only)
 *   fec_test=<udp port>  fec_to=<ipv4>:<port>   (tests only: the video comes to this port instead of being
 *                                                 watched, the spares go to fec_to over plain UDP)
 *
 * Telemetry and control first (owner, 2026-12-16, «телеметрія має мати максимальний пріоритет і відвалюватись
 * остання»): the agent's socket (the channels in, the flight controller's data and the status out) is marked EF
 * (DSCP 46) on the wire and gets the kernel's «interactive» priority, so on the camera's own network queue (pfifo_fast:
 * three bands) it always leaves ahead of the main video (band 1) and the second stream (band 2, Waybeam's uh_thermal).
 * The agent's main thread (this socket, the flight controller's port) runs at nice AGENT_NICE, above Waybeam and the
 * USB grabber on a camera at 90 %+ CPU; its helpers (the encoder's HTTP, «Авто», the tracker) stay at 0. The spares
 * (FEC) are read in small bursts so a key frame never holds the channels back. Inside WireGuard the kernel drops
 * the marks (the tunnel's packets are one flow): there «Авто» keeps the video under what the link carries, and as
 * its very last step pauses the main video for AU_PAUSE_MS (see AU_PAUSE_AFTER) so the telemetry gets through.
 *
 * Build: zig cc -target arm-linux-musleabihf -Os -static (tools/build_agent.py). Tests run it natively.
 */
#define _GNU_SOURCE
#ifdef __ARM_NEON
#include <arm_neon.h>
#endif
#include <arpa/inet.h>
#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <glob.h>
#include <linux/filter.h>
#include <linux/if_ether.h>
#include <linux/if_packet.h>
#include <netinet/in.h>
#include <poll.h>
#include <pthread.h>
#include <signal.h>
#include <stdint.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/resource.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <sys/uio.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

#define VERSION 5
#define METRICS_MAX 700 /* bytes of /metrics lines in one status answer */
#define METRICS_OWN 230 /* room kept at the end for the agent's own lines (uh_cpu_busy_pct, uh_fps, uh_zone_fast, uh_roam, uh_boot, uh_lat, uh_heat) */
#define ENC_PATH_MAX 64  /* bytes of an encoder request's path */
#define ENC_BODY_MAX 1400 /* bytes of the encoder's answer passed back (the USB devices list: ≤ 1400) */
#define MAX_CH 16
#define KEY_LEN 16
#define MAC_LEN 16
#define TICK_MS 20
#define IDLE_TICK_MS 50 /* the loop's clock with no controls and no spares (only the video counted) */
#define FC_CHUNK 1200   /* bytes of the flight controller's data in one packet */
#define PRIO_DSCP 0xB8  /* the TOS byte: DSCP 46 «EF» (expedited forwarding) on the wire */
#define PRIO_SKB 6      /* TC_PRIO_INTERACTIVE: pfifo_fast band 0, ahead of the video's band 1 */
#define AGENT_NICE -10  /* the main thread (telemetry and control) above Waybeam's 0 */
#define FC_FLUSH_MS 10  /* the bytes read go out at least this often (fewer, bigger packets) */
#define FC_IDLE_MS 3000 /* no status request asking for the data this long: the port is let go */
#define FC_ASK_MAX 8    /* MSP questions in one request */
#define FC_ASK_PER_S 40 /* MSP questions at most per second */

enum { FS_STOP, FS_HOLD, FS_VALUES };
enum { ST_IDLE, ST_ACTIVE, ST_HOLD, ST_FAILSAFE };

static char port[128] = "";
static int baud = 115200, mavlink = 0, crsf = 0, udp_port = 5770, failsafe = FS_STOP;
/* Where the channels go: the port, its speed and the protocol (MSP_SET_RAW_RC, MAVLink RC override or CRSF
 * RC_CHANNELS_PACKED). None in the config = `port` in its own protocol (CRSF on a CRSF port too). */
enum { RC_MSP, RC_MAVLINK, RC_CRSF };
static char rc_path[128] = "";
static int rc_baud = 0, rc_proto = RC_MSP, rc_proto_set = 0;
/* The boot scan's list of the ports it holds open (see port_held). */
static char held_path[128] = "/tmp/uh-uart-boot";
/* The station is there (uhguard, Uhiles 0.2.21): the camera's uptime at the last signed status request. */
static char heard_path[128] = "/tmp/uhagent.heard";
/* boot=/tmp/uhboot: «firstframe=<uptime s>», written by the camera's uhwbwatch when the encoder first delivered frames
 * (power-on → first frame; the line «uh_boot»). tape=/tmp/uhtape: the camera's numbers every 10 s, the last TAPE_LINES
 * lines (RAM; uhlastlog copies them to the flash with the log: the «black box» of numbers). */
static char boot_path[96] = "/tmp/uhboot";
static char tape_path[96] = "/tmp/uhtape";
#define TAPE_LINES 30
/* Heat (audit 2026-12-15, №9; NOT verified on hardware: the thresholds are a cautious guess until the «нагрів» test on
 * the drone). The chip's temperature (read every 5 s) eases the video, never stops anything, in flight or not:
 *   level 1 from HEAT_WARM_DC: the bitrate × HEAT_WARM_PCT %, at most HEAT_FPS frames;
 *   level 2 from HEAT_HOT_DC:  the bitrate × HEAT_HOT_PCT %,  at most HEAT_FPS frames;
 * a level is left only HEAT_BACK_DC under its threshold (no flapping). Never under the pilot's lowest limit, never
 * higher than what was asked. The camera keeps sending; the station shows the level on the OSD (uh_heat). The
 * thresholds can be changed without a new agent: heat=<warm>,<hot> in the config (0.1 °C). The station's own colours
 * (camera_temp.py: amber from 80 °C, red from 90 °C; EASE_C 87 °C = HEAT_WARM_DC). Owner 2026-12-16 («Автоперевірка
 * 2.1.31»): level 1 from 87 °C, not 90 °C (E3822A ran 87–88 °C with peaks at 90), back under 82 °C. */
#define HEAT_WARM_DC 870
#define HEAT_HOT_DC 1000
#define HEAT_BACK_DC 50
#define HEAT_WARM_PCT 75
#define HEAT_HOT_PCT 50
#define HEAT_FPS 30
#define HEARD_EVERY_MS 5000
/* The 30-fps cap while Waybeam composed a USB camera's picture into the main video is gone with the composing (owner
 * 2026-12-16: «видали з прошивки камери накладення відео юсб камери одним потоком»: the USB camera is only its own
 * second stream, encoded by the hardware). A camera whose encoder fps an older agent lowered for it (the note at
 * usbfps_path) gets it back once (usb_own_tick). */
/* hold_ms: the pilot's «Тримати останні команди» (owner 2026-12-10: typed in seconds, 3 s recommended; up to 600 s
 * since 2026-12-24); the station also sends it in every status request (value 11), taken at once: no restart, in the air
 * too. Older agents know HOLD_OLD_MAX_MS at most and refuse the controls (type 11) with more. So a longer time comes
 * beside it, where they do not look: value 13 (in 0.1 s; value 12 = 0 without a port) and the line hold_long_ms=. It counts
 * only while hold_ms itself is at that old limit and it is within HOLD_MAX_MS; anything else (over the
 * limit, not a number) = hold_ms alone, the shorter one. */
#define HOLD_OLD_MAX_MS 10000
#define HOLD_MAX_MS 600000
#define HOLD_UNSAID_MS 3000 /* a new pilot that has not said its time yet (an older station): the default at most */
static int timeout_ms = 500, hold_ms = 3000;

static int hold_of(int ms, int64_t longer) {
    if (ms < 0) ms = 0;
    if (ms > HOLD_OLD_MAX_MS) ms = HOLD_OLD_MAX_MS;
    return ms == HOLD_OLD_MAX_MS && longer > ms && longer <= HOLD_MAX_MS ? (int)longer : ms;
}

/* A line's number of milliseconds, -1 = not a plain number (atoi of a too long one is not defined). */
static int64_t ms_of(const char *v) {
    int64_t n = 0;
    int digits = 0;
    while (*v == ' ') v++;
    for (; *v >= '0' && *v <= '9'; v++, digits++)
        if (digits < 9) n = n * 10 + (*v - '0');
    while (*v == ' ' || *v == '\r' || *v == '\n') v++;
    return digits && digits <= 9 && !*v ? n : -1;
}
static int have_key = 0;
/* Stations of a group (owner 2026-12-11, «А»): ONE pilot steers the drone, the others only read its state. Every
 * station has a slot with a key of its own: slot 0 is the one from the config (the station that started the agent),
 * the others come as files in keys_dir (root only: a group station writes its key there over its own SSH login, the
 * same login every group station has = the group membership). A reader's packets are tagged with its own key; it gets
 * the status and, when it asks, the flight controller's data (the same pieces the pilot gets, tagged with its own
 * key; its MSP questions are not taken while the pilot steers, it hears the answers to the pilot's; once the pilot
 * has said nothing, or not steered, for a sixth of TAKEOVER_MS they are taken (see pilot_quiet): read-only as the
 * pilot's, and without them the arm state and the channels are gone before the drone may be taken), nothing it sends changes the spares, the presets or the controls, its channels are never taken. The pilot changes only (a) when the pilot offers the drone to a reader
 * (type 7) and that reader accepts within OFFER_MS (type 10): no gap, the new pilot already sends its channels, or
 * (b) when a reader whose radio gives channels takes it (type 8) after the pilot's station said NOTHING for TAKEOVER_MS,
 * or is on the line but no channels of its were taken for as long (audit 2026-12-31, M2: its status requests alone kept
 * a drone nobody steered; the owner chose one time, 20 s, for both cases), or (c) when a reader opens its flight
 * (type 9) while the pilot sits on its home screen, see pilot_home: nobody can grab a drone that is being steered. The
 * failsafe in between is the pilot's own one, unchanged. */
#define SLOT_MAX 8
#define SLOT_ID 16
#define SLOT_NAME 60
#define TAKEOVER_MS 20000
static int takeover_ms = TAKEOVER_MS; /* config takeover_ms= (tests; never below 1 s) */
#define TAKER_CH_MS 1000  /* who takes the drone sent channels this lately: never a station without a radio */
#define OFFER_MS 15000
#define READER_SEEN_MS 10000
#define SLOT_TEXT_MAX (512 + 16 + 56 + 10)  /* + «uh_hold 600000», + «uh_armed», «uh_start», + «uh_steer» */
#define STEER_SAID_MAX 9999999 /* ms; more is said as this: the line stays short */
/* A key of its own per start (direct tunnels, PR 3). A station whose config or key file says start=1 is «fresh»: every
 * start of the agent makes a number for itself (start_nonce, told to everybody as «uh_start» in the status answer) and
 * that station's packets are taken only with the key HMAC(its key, "uh-start" + the number): what was recorded in an
 * earlier start, when the numbers began from zero too, is worth nothing in this one. Its first packet after a start
 * cannot know the number yet: a status request tagged with the key as the station wrote it (`base`) is a «hello»: it
 * is answered (with `base`, so the station can check it) and CHANGES NOTHING here: it is not counted, sets nothing,
 * and does not count as the station being heard. One round trip, once per start of the agent.
 * A station that did not say start=1 (2.1.49 and older) is taken with its key as it is, for one more release.
 *
 * A station forgotten (a file with «gone=<id>» in keys_dir, written by the camera itself when that station was taken
 * out of the group; the camera names it by its place in the group, which the station says as «node=»): its slot
 * is freed at once and its key is refused from the next packet on; also slot 0. The
 * pilot's slot is never freed while the drone is armed, or may be (unknown, and its channels go out): the file stays
 * and is looked at again every second. With no pilot left the controls are off and any reader may take them at once. */
struct slot {
    int used;
    int fresh;                /* start=1: `key` is this start's own, `base` the one the station wrote */
    uint8_t key[KEY_LEN];
    uint8_t base[KEY_LEN];
    int64_t ch_ms;            /* a reader's last channels (never applied), 0 = none: see TAKER_CH_MS */
    char id[SLOT_ID + 1];
    char node[SLOT_ID + 1];   /* its place in the group, as the camera names it («gone=<node>»); "" = not said */
    char name[SLOT_NAME + 1]; /* percent-encoded: no spaces or control characters */
    uint32_t last_seq;        /* everything but the channels: status, questions, offers, claims */
    uint8_t last_tag[MAC_LEN];
    /* The channel frames' own count (audit 2.1.26 A10): the station numbers all its packets from one counter, so a
     * status request or path probe that overtook a channel frame on the way no longer drops it. Each kind still only
     * takes numbers above its own last: no replay. */
    uint32_t ch_seq;
    uint8_t ch_tag[MAC_LEN];
    int64_t heard_ms;
    /* The flight controller's data for this station (protocol v5; owner 2026-12-11: readers see the flight too): it
     * asks in its status requests, the pieces go to the address of its last such request, tagged with its own key. */
    int fc_want;
    int64_t fc_want_ms;
    struct sockaddr_storage fc_to;
    socklen_t fc_tolen;
};
static struct slot slots[SLOT_MAX];
static volatile int pilot = 0;
static int64_t steer_ms = 0;       /* the pilot's last channels taken (dropped ones, with the controls off, do not count) */
static int steered = 0;            /* this pilot has steered through this agent, or took the drone to do so (pilot_left) */
static int64_t pilot_asked_ms = 0; /* the pilot's last question to the flight controller */
static char keys_dir[128] = "/tmp/uhagent.keys";
static int offer_to = -1;
static int64_t offer_until = 0;
static uint32_t pilot_changes = 0;
static uint16_t fs_ch[MAX_CH];
static int fs_count = 0;
static int control = 0;
/* control=2 in the config: the station switches the controls on and off by a bit of its signed status request, the
 * agent and the flight controller's port stay as they are (real camera 2026-12-08: every restart to switch control
 * touched the UART while Betaflight streamed and the SSC30KQ hung). Starts off: nothing is written until it is on. */
static int control_cap = 0;
/* take=1: this start's own number (hex), told in every status answer («uh_take»); "" = the controls cannot be taken. */
#define TAKE_NONCE 16
static int take_ok = 0;
static int pilot_flies = 0;  /* the pilot's last status request said that its flight is open (bit 3, stations from 2.1.54) */
/* The status-only agent the image starts at boot, its controls not taken yet: slot 0 is who prepared the camera, not who
 * flies it (a camera restarted in flight). Who flies is known once that station says its flight is open, or a pilot
 * change happened here. */
static int boot_unknown(void) { return take_ok && !control && !control_cap && !pilot_changes && !pilot_flies; }
/* Until then, for so long after the start (more than the stations' READER_YIELD_S: the one that flew puts its own agent
 * here meanwhile), the video is neither moved nor paused for a station that sits at home. */
static int boot_quiet_ms = 120000;
static int64_t agent_start_ms = 0; /* this agent's start: a time given at the start is no word of the pilot's */
static int boot_quiet(int64_t now) { return boot_unknown() && now - agent_start_ms < boot_quiet_ms; }
static int start_cfg = 0;  /* start=1 in the config: slot 0 is fresh */
static char start_nonce[2 * TAKE_NONCE + 1] = "";  /* this start's own number («uh_start»), always made */
static uint32_t hellos = 0, hello_window = 0;
static int64_t hello_window_ms = 0;
#define HELLOS_PER_S 20
static char armed_path[128] = "/tmp/uhagent.armed";
static char take_nonce[2 * TAKE_NONCE + 1] = "";
static uint8_t take_tag[MAC_LEN];  /* the one request looked at in this start: its copy is answered again */
static int take_seen = 0;
static char session_path[128] = "/tmp/uhagent.session";
static char *conf_arg = NULL;  /* argv[1], as the station reads it in the command line */
static char metrics_host[64] = "127.0.0.1";
static int metrics_port = 80;
static char temp_cmd[128] = "ipcinfo --temp";
static int heat_warm_dc = HEAT_WARM_DC, heat_hot_dc = HEAT_HOT_DC;
/* 0 none, 1 warm, 2 hot: written by the health thread only, read by the presets thread (an int: no lock needed). */
static volatile int heat_level = 0;
/* The USB device's OWN second stream (Waybeam's uh_thermal: its own port, owner 2026-12-16). Owner decision A: on a
 * weak link it gives way FIRST — its level (3 full … 1 fewer frames, 0 a crawl; firmware up to 2.1.50: paused) goes down before the main video's
 * bitrate, and comes back by itself once the link is clean. That is a step by hand and an older firmware; with both
 * cameras on «Авто» th_two divides (below). */
static volatile int usb_th_on = 0, usb_th_kbps = 0, usb_th_paused = 0;
static int th_level = 3, th_sent = -1;
static int64_t th_sent_ms = 0;
#define TH_LEVEL_TOP 3
/* Each camera keeps the limits of the «Авто» IT is on (owner 2026-12-25: «не має бути Авто 1 спільне для двох камер»), but
 * there is ONE link and ONE «Авто» looking for what it carries: au_kbps is the total of both, between the sum of the lowest
 * limits and the sum of the highest (tot_low, tot_high). th_two divides it, from the limits alone and with no memory: a
 * swap, heat, an outage or a failure is only another total or another division. Camera 2 is told its part as a cap («cap=»
 * of /api/v1/pip, unsaved, only its bitrate: the encoder is not opened anew); a firmware without it is given the highest
 * level that fits. A step by hand is whole and no part of the total. */
#define TH_LEAST 64           /* camera 2's least, 5 frames a second: slowed, never paused */
#define TH_HOLD_MS 500        /* the camera that gives lowers first, the other rises this much later */
#define TH_BIG_CALM_MS 1000   /* swapped to and fro: only what stays this long counts */
static volatile int pip_there = 0, pip_cap_ok = 0, pip_auto = 0, pip_full = 0, pip_low = 0;  /* read_usb_pic */
static int th_big = 0, th_big_raw = 0;
static int64_t th_big_heard_ms = -1, th_big_since_ms = 0;
static int th_cap = 0;         /* the cap camera 2 was given last… */
static int64_t th_cap_ms = 0;  /* …and when it was last lowered */

/* Both cameras on «Авто» (the main one's is asked by the caller): one total for both. */
static int th_shared(void) { return usb_th_on && pip_auto && pip_full > 0; }
/* The lowest of camera 2's «Авто» (0 = a firmware that names none), never over what its picture can use. A firmware
 * without «cap»: a quarter is its lowest real level, under that comes only its last one (up to 2.1.50 a pause). */
static int two_low(void) {
    int low = pip_full > 0 && pip_low > pip_full ? pip_full : pip_low;
    if (!pip_cap_ok && low < pip_full / 4) low = pip_full / 4;
    return low < TH_LEAST ? TH_LEAST : low;
}
/* Camera 2's part of a total, the main video gets the rest: each its lowest first, then the camera on the full screen up
 * to its highest, then the small one. Not enough for both lowest: camera 2 goes down to TH_LEAST, the main video keeps its
 * own lowest. */
static int th_split(int total, int big, int low1, int high1, int low2, int high2) {
    int over = total - low1 - low2, room1 = high1 - low1, room2 = high2 - low2;
    if (over <= 0) return total - low1 > TH_LEAST ? total - low1 : TH_LEAST;
    if (big) return low2 + (over < room2 ? over : room2);
    over -= room1;
    return low2 + (over <= 0 ? 0 : over < room2 ? over : room2);
}

/* A firmware without «cap»: the highest level whose bitrate fits (3 all, 2 half, 1 a quarter). Never 0: up to 2.1.50
 * that is a pause. */
static int th_fit(int budget, int full) {
    if (full <= budget) return TH_LEVEL_TOP;
    return full / 2 <= budget ? 2 : 1;
}

/* Camera 2's cap to send now. Lower: at once. Higher: not before the main video has lowered (wait), and not for a trifle,
 * unless it is time to say it again anyway (due). */
static int th_cap_next(int want, int was, int wait, int full, int due) {
    if (was <= 0 || want <= was) return want;
    if (wait || (!due && want != full && want * 100 < was * 115)) return was;
    return want;
}

/* Which camera is on the full screen, as the pilot's station says it with every request (under vp_lock). A silent station
 * says nothing: it stays as it was. An outage that counted as two swaps took both cameras' rates away (review of PR 965). */
static void th_big_look(int64_t now) {
    int raw = th_big_heard_ms >= 0;
    if (raw != th_big_raw) { th_big_raw = raw; th_big_since_ms = now; }
    if (th_big != raw && now - th_big_since_ms >= TH_BIG_CALM_MS) th_big = raw;
}
#define TH_UP_EVERY 5  /* clean seconds between its steps back up (after AU_CLEAN_BEFORE clean ones) */
/* After an outage (no station, no figures) that is not what the link showed: it goes back to the level it had before
 * (th_back) a step every TH_BACK_EVERY clean seconds, once the main video is back at its rate of then (th_main; bench 2.1.50:
 * the main video was back in 1–2 s after 15 s without a link, camera 2 only 12–18 s later). A step down for losses or
 * ping ends it: from then on the usual wait. 0 = none. */
#define TH_BACK_EVERY 2
static int th_back = 0, th_main = 0;
static int au_good_k = 0, au_kbps = 0, lim_min_k = 100;  /* «Авто» (below): its proven rate, its rate now, the lowest */
/* Camera 2 on a step by hand has a level to give before the main video steps down: the small one at once, on the full screen
 * only when nothing else is left. On «Авто» it is in the total (th_split). */
static int th_gives(void) {
    if (!usb_th_on || th_level <= 0 || th_shared()) return 0;
    return !th_big || au_kbps <= lim_min_k;
}
static int one_was = 0, two_was = 0;    /* each camera's highest in the last second judged... */
static int th_keep1 = 0, th_keep2 = 0;  /* ...and before the limit being climbed to was raised (th_two; 0 = none) */
/* An outage takes the second stream down: what it goes back to, and the main video's proven rate before it. */
static void th_outage(void) {
    th_keep1 = 0;
    if (th_shared()) return;  /* it is in the total */
    if (th_level > th_back) th_back = th_level;
    if (au_good_k > th_main) th_main = au_good_k;
}
static char usbfps_path[128] = "/etc/uhusbfps";
static uint32_t heat_rises = 0;  /* how many times a level went up, ever (the station's report) */
static int fec_pct = 0, fec_test_port = 0;
static char enc_host[64] = "";
static int enc_port = 80, watch_always = 0;
static int prio_on = 1;  /* prio=0: as before 2026-12-16 (the priority bench's «before» only) */
/* The station's own pause of the main video (owner 2026-12-16, bench 2.1.32: after «Вийти» the camera kept sending
 * 4.7 Mbit/s at 84–85 °C on the ground). The pilot station asks for it with bit 2 of its status request's flags while
 * its home screen shows, no flight open; the video stops (Waybeam's outgoing off, its encoder idle) only while that
 * station keeps asking: VP_ST_LEASE_MS without its status request (a station that died or was closed, a restarted one,
 * another pilot) = the video back by itself. The bit cleared («▶ Політ») = back at once, with a full frame. */
#define VP_ST_LEASE_MS 4000
#define VP_ST_AGAIN_MS 5000 /* the pause told again this often (another thread may have turned the video on) */
static int vp_st_want = 0;           /* the pilot station's last status request asked for the pause (vp_lock) */
static int64_t vp_st_heard_ms = -1;  /* … and when (vp_lock) */
static volatile int vp_st_now = 0;   /* bit 0 the pause is wanted now, bit 1 the video is paused (the station's report) */
static uint32_t vp_st_pauses = 0;    /* how many times it paused, ever */
/* «Зона» (type 6, owner 2026-12-10): the station's target every video frame, passed at once to Uhiles' uh_zone on
 * UDP (the same query text its HTTP API takes, one per datagram). Its own sequence (never the controls' one: a target
 * that overtakes a control frame on the way must not make that frame «old»); an older or repeated one is dropped. */
static char zone_host[64] = "";
static int zone_port = 5771, zone_set = 0, zone_sock = -1;
static struct sockaddr_in zone_to;
static uint32_t zone_seq = 0, zone_fwd = 0, zone_old = 0;
/* The camera's own tracker (owner 2026-12-15, Uhiles uh_zone + uh_track): uh_zone answers each tracked frame with a
 * line «trk s=<state> x=<0..10000> y=<0..10000> q=<match %> n=<its count>» to this agent's zone socket; the agent passes
 * it at once to the pilot's station (the address its type 6 came from) as type 0x86, tagged like the FC data. */
static struct sockaddr_storage trk_to;
static socklen_t trk_tolen = 0;
static uint32_t trk_seq = 0, trk_fwd = 0;
/* Our own firmware: the IR-cut filter's two GPIO pins (config ircut=P1,P2, from the station). None given: the camera's
 * own (`uhircut`, firmware v0.2.8: U-Boot uh_ircut or the board's pins), asked at the first «night on/off».
 * -1 = still unknown: «night on/off» answers 404. Night mode is manual only (owner, 2026-12-09). IR LEDs: only when
 * the camera names their pin (uhircut's «led=N»): on at night, off by day. */
static int ircut_pin1 = -1, ircut_pin2 = -1, irled_pin = -1;
static char fec_to_host[64] = "";
static char vp_path_conf[128] = "";  /* presets=<file>: where the camera keeps the station's video presets */
/* auto_good=<file>: «Авто»'s last good rate in this boot (tmpfs: kept across the agent's restarts, gone at a reboot). */
static char au_good_path[128] = "/tmp/uhauto.good";
/* encfloor=<file> / encfloor_seen=<file>: the image's Waybeam floor and the one Waybeam fell back to (tests). */
static char floor_path[128] = "/usr/share/uhyliant/venc-min-kbps";
static char floor_seen_path[128] = "/tmp/uhvenc-floor";
/* mi_proc=<dir> / uhfps=<file>: SigmaStar's MI proc files (the frames really delivered) and our Waybeam's frame-rate
 * watcher (image v0.2.15+, uh_fps: keeps the sensor at its rate); the virtual camera points them elsewhere. */
static char mi_proc[96] = "/proc/mi_modules";
static char uhfps_path[96] = "/tmp/uhfps";
/* modules=<file> / sensors=<dir> / snrkick=<link>: which sensor driver runs (sensor_<name>_mipi), where its ISP bins
 * are, and the link the agent hands Waybeam to make it reload the same bin (fps_kick_sensor). */
static char modules_path[96] = "/proc/modules";
static char sensors_dir[96] = "/etc/sensors";
static char kick_link[96] = "/tmp/uh-snr-kick.bin";
static int fec_to_port = 0;

static uint16_t ch[MAX_CH];
static int ch_count = 0;
static int64_t last_frame_ms = -1;
static uint32_t frames = 0, rejected = 0, sent = 0, copies = 0;
static uint8_t mav_seq = 0;

static int64_t now_ms(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (int64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

/* The agent's own socket: ahead of the video on the camera's queue, EF on the wire (see «Telemetry and control first»).
 * SO_PRIORITY after IP_TOS, which sets the priority from the TOS byte. A refused option changes nothing else. */
static void prio_socket(int s) {
    int tos = PRIO_DSCP, prio = PRIO_SKB;
    setsockopt(s, IPPROTO_IP, IP_TOS, &tos, sizeof tos);
    setsockopt(s, IPPROTO_IPV6, IPV6_TCLASS, &tos, sizeof tos);
    setsockopt(s, SOL_SOCKET, SO_PRIORITY, &prio, sizeof prio);
}

static int64_t now_us(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (int64_t)t.tv_sec * 1000000 + t.tv_nsec / 1000;
}

static int hexval(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

static int parse_key(const char *v, uint8_t *out) {
    if (strlen(v) != KEY_LEN * 2) return 0;
    for (int i = 0; i < KEY_LEN; i++) {
        int a = hexval(v[2 * i]), b = hexval(v[2 * i + 1]);
        if (a < 0 || b < 0) return 0;
        out[i] = (uint8_t)(a * 16 + b);
    }
    return 1;
}

/* A station's id: up to 16 hex digits (camera_agent.owner_of), anything else dropped. */
static void slot_id(char *out, const char *v) {
    int n = 0;
    for (; *v && n < SLOT_ID; v++)
        if (hexval(*v) >= 0) out[n++] = (char)tolower((unsigned char)*v);
    out[n] = 0;
}

/* A station's name as the station wrote it (UTF-8), kept percent-encoded so a status line stays one word. */
static void slot_name(char *out, const char *v) {
    static const char hex[] = "0123456789ABCDEF";
    int n = 0;
    for (const unsigned char *c = (const unsigned char *)v; *c && n + 3 <= SLOT_NAME; c++) {
        if (*c <= ' ' || *c == '%' || *c == 0x7f) {
            out[n++] = '%'; out[n++] = hex[*c >> 4]; out[n++] = hex[*c & 15];
        } else out[n++] = (char)*c;
    }
    out[n] = 0;
}

static void load_config(const char *path) {
    int64_t hold_long = -1;
    FILE *f = fopen(path, "r");
    char line[512];
    if (!f) { perror("uhagent: config"); exit(2); }
    while (fgets(line, sizeof line, f)) {
        char *v = strchr(line, '=');
        if (!v) continue;
        *v++ = 0;
        v[strcspn(v, "\r\n")] = 0;
        if (!strcmp(line, "port")) snprintf(port, sizeof port, "%s", v);
        else if (!strcmp(line, "control")) { control = atoi(v) == 1; control_cap = atoi(v) == 2; }
        else if (!strcmp(line, "temp_cmd")) snprintf(temp_cmd, sizeof temp_cmd, "%s", v);
        else if (!strcmp(line, "metrics")) {
            char *colon = strrchr(v, ':');
            if (colon) { *colon = 0; metrics_port = atoi(colon + 1); }
            snprintf(metrics_host, sizeof metrics_host, "%s", v);
        }
        else if (!strcmp(line, "fec")) fec_pct = atoi(v);
        else if (!strcmp(line, "watch")) watch_always = atoi(v) == 1;
        else if (!strcmp(line, "prio")) prio_on = atoi(v) != 0;
        else if (!strcmp(line, "ircut")) {
            int a = -1, b = -1;
            if (sscanf(v, "%d,%d", &a, &b) == 2 && a >= 0 && a < 512 && b >= 0 && b < 512 && a != b) {
                ircut_pin1 = a;
                ircut_pin2 = b;
            }
        }
        else if (!strcmp(line, "encoder")) {
            char *colon = strrchr(v, ':');
            if (colon) { *colon = 0; enc_port = atoi(colon + 1); }
            snprintf(enc_host, sizeof enc_host, "%s", v);
        }
        else if (!strcmp(line, "zone")) {
            char *colon = strrchr(v, ':');
            if (colon) { *colon = 0; zone_port = atoi(colon + 1); }
            snprintf(zone_host, sizeof zone_host, "%s", v);
            zone_set = 1;
        }
        else if (!strcmp(line, "presets")) snprintf(vp_path_conf, sizeof vp_path_conf, "%s", v);
        else if (!strcmp(line, "auto_good")) snprintf(au_good_path, sizeof au_good_path, "%s", v);
        else if (!strcmp(line, "usbfps")) snprintf(usbfps_path, sizeof usbfps_path, "%s", v);
        else if (!strcmp(line, "encfloor")) snprintf(floor_path, sizeof floor_path, "%s", v);
        else if (!strcmp(line, "encfloor_seen")) snprintf(floor_seen_path, sizeof floor_seen_path, "%s", v);
        else if (!strcmp(line, "mi_proc")) snprintf(mi_proc, sizeof mi_proc, "%s", v);
        else if (!strcmp(line, "heat")) {
            int a = 0, b = 0;
            if (sscanf(v, "%d,%d", &a, &b) == 2 && a >= 300 && a < b && b <= 1400) { heat_warm_dc = a; heat_hot_dc = b; }
        }
        else if (!strcmp(line, "uhfps")) snprintf(uhfps_path, sizeof uhfps_path, "%s", v);
        else if (!strcmp(line, "modules")) snprintf(modules_path, sizeof modules_path, "%s", v);
        else if (!strcmp(line, "sensors")) snprintf(sensors_dir, sizeof sensors_dir, "%s", v);
        else if (!strcmp(line, "snrkick")) snprintf(kick_link, sizeof kick_link, "%s", v);
        else if (!strcmp(line, "fec_test")) fec_test_port = atoi(v);
        else if (!strcmp(line, "fec_to")) {
            char *colon = strrchr(v, ':');
            if (colon) { *colon = 0; fec_to_port = atoi(colon + 1); }
            snprintf(fec_to_host, sizeof fec_to_host, "%s", v);
        }
        else if (!strcmp(line, "baud")) baud = atoi(v);
        else if (!strcmp(line, "rc_port")) snprintf(rc_path, sizeof rc_path, "%s", v);
        else if (!strcmp(line, "rc_baud")) rc_baud = atoi(v);
        else if (!strcmp(line, "held")) snprintf(held_path, sizeof held_path, "%s", v);
        else if (!strcmp(line, "heard")) snprintf(heard_path, sizeof heard_path, "%s", v);
        else if (!strcmp(line, "boot")) snprintf(boot_path, sizeof boot_path, "%s", v);
        else if (!strcmp(line, "tape")) snprintf(tape_path, sizeof tape_path, "%s", v);
        else if (!strcmp(line, "rc_protocol")) {
            rc_proto = !strcmp(v, "mavlink") ? RC_MAVLINK : !strcmp(v, "msp") ? RC_MSP : RC_CRSF;
            rc_proto_set = 1;
        }
        else if (!strcmp(line, "protocol")) { mavlink = !strcmp(v, "mavlink"); crsf = !strcmp(v, "crsf"); }
        else if (!strcmp(line, "udp")) udp_port = atoi(v);
        else if (!strcmp(line, "take")) take_ok = atoi(v) == 1;
        else if (!strcmp(line, "start")) start_cfg = atoi(v) == 1;
        else if (!strcmp(line, "armed")) snprintf(armed_path, sizeof armed_path, "%s", v);
        else if (!strcmp(line, "session")) snprintf(session_path, sizeof session_path, "%s", v);
        else if (!strcmp(line, "timeout_ms")) timeout_ms = atoi(v);
        else if (!strcmp(line, "hold_ms")) hold_ms = atoi(v);
        else if (!strcmp(line, "hold_long_ms")) hold_long = ms_of(v);
        else if (!strcmp(line, "failsafe")) failsafe = !strcmp(v, "hold") ? FS_HOLD : !strcmp(v, "values") ? FS_VALUES : FS_STOP;
        else if (!strcmp(line, "key")) have_key = parse_key(v, slots[0].key);
        else if (!strcmp(line, "id")) slot_id(slots[0].id, v);
        else if (!strcmp(line, "node")) slot_id(slots[0].node, v);
        else if (!strcmp(line, "name")) slot_name(slots[0].name, v);
        else if (!strcmp(line, "keys")) snprintf(keys_dir, sizeof keys_dir, "%s", v);
        else if (!strcmp(line, "takeover_ms")) takeover_ms = atoi(v) < 1000 ? 1000 : atoi(v);
        else if (!strcmp(line, "boot_quiet_ms")) boot_quiet_ms = atoi(v) < 1000 ? 1000 : atoi(v); else if (!strcmp(line, "fs")) {
            fs_count = 0;
            for (char *p = strtok(v, ","); p && fs_count < MAX_CH; p = strtok(NULL, ","))
                fs_ch[fs_count++] = (uint16_t)atoi(p);
        }
    }
    fclose(f);
    if (timeout_ms < 100) timeout_ms = 100;
    hold_ms = hold_of(hold_ms, hold_long);
    if (fec_pct < 0) fec_pct = 0;
    if (fec_pct > 50) fec_pct = 50;
    if (!rc_path[0] && port[0]) {  /* the channels go to the flight controller's own port, in its protocol */
        snprintf(rc_path, sizeof rc_path, "%s", port);
        rc_baud = baud;
        rc_proto = mavlink ? RC_MAVLINK : crsf ? RC_CRSF : RC_MSP;
    } else if (rc_path[0] && !rc_proto_set) {
        rc_proto = RC_CRSF;  /* a port of its own for the channels: the flight controller's receiver input */
    }
    if (rc_path[0] && rc_baud <= 0) rc_baud = !strcmp(rc_path, port) ? baud : 420000;
    if (!rc_path[0]) control_cap = 0;
    slots[0].used = have_key;
    if (!slots[0].id[0]) snprintf(slots[0].id, sizeof slots[0].id, "0");
    if (!have_key || (control && !rc_path[0])) { fprintf(stderr, "uhagent: config needs a key (and a port for control)\n"); exit(2); }
}

static speed_t speed_of(int b) {
    switch (b) {
    case 9600: return B9600;
    case 19200: return B19200;
    case 38400: return B38400;
    case 57600: return B57600;
    case 115200: return B115200;
    case 230400: return B230400;
    case 460800: return B460800;
    case 921600: return B921600;
    default: return B0;  /* 420000 and the like: no termios code to compare with */
    }
}

/* The ports the camera's boot scan holds open (Uhiles S00uhfc, `uhagent --scan-fc --hold`: «<port> <speed>» each, the
 * scan's /tmp/uh-uart-boot). The scan set them raw at that speed and keeps them open for the whole boot, so the agent's
 * open of one is never the first (no driver start-up) and the agent NEVER changes its line settings: on the SSC30KQ
 * any tcsetattr reprograms the UART's divisor and LCR, and under a flight controller's stream that is the race that
 * hung the camera (ms_uart DLAB/IRQ). A held port that is not raw is left as it is and not used (marked bad). */
static int held_speed(const char *path) {
    FILE *f = fopen(held_path, "r");
    if (!f) return -1;
    char p[128];
    int s, held = -1;
    while (fscanf(f, "%127s %d", p, &s) == 2)
        if (!strcmp(p, path)) { held = s; break; }
    fclose(f);
    return held;
}

static int port_held(const char *path) { return held_speed(path) >= 0; }

/* Raw enough for the agent: no byte changed or swallowed either way (no XON/XOFF, no CR/LF, no echo, no line editing),
 * 8 bits, no parity, receiving, no modem lines. Exactly what cfmakeraw + CLOCAL | CREAD gives; nothing else counts. */
static int line_is_raw(const struct termios *t) {
    return !(t->c_iflag & (IGNBRK | BRKINT | PARMRK | ISTRIP | INLCR | IGNCR | ICRNL | IXON)) && !(t->c_oflag & OPOST) &&
           !(t->c_lflag & (ECHO | ECHONL | ICANON | ISIG | IEXTEN)) && (t->c_cflag & (CSIZE | PARENB)) == CS8 &&
           (t->c_cflag & (CREAD | CLOCAL)) == (CREAD | CLOCAL);
}

/* A port just opened to raw mode, its speed untouched. Already raw (the scan's or the station's stty): nothing is
 * written to the UART at all. Returns -1 for a held port that is not raw (left alone), else 0. */
static int make_raw(int fd, const char *path) {
    struct termios t;
    if (tcgetattr(fd, &t) != 0 || line_is_raw(&t)) return 0;  /* a pty or a file in the tests: nothing to change */
    if (port_held(path)) return -1;
    struct termios raw = t;
    cfmakeraw(&raw);  /* the speed bits are left as they are */
    raw.c_cflag |= CLOCAL | CREAD;
    tcsetattr(fd, TCSANOW, &raw);
    return 0;
}

/* The flight controller's port, opened for reading and writing. Its SPEED IS NEVER CHANGED here (the camera's UART
 * driver reprograms its clock, divisor and DMA on a speed change, which hung the owner's SSC30KQ): only the raw
 * mode when it is not raw yet (make_raw). A port at another speed than the config's is marked and never read. */
static int fc_speed_bad = 0, fc_open_failed = 0;

static int open_port(void) {
    int fd = open(port, O_RDWR | O_NOCTTY | O_NONBLOCK);
    if (fd < 0) { fc_open_failed = 1; return -1; }
    fc_open_failed = 0;
    struct termios t;
    if (tcgetattr(fd, &t) == 0) {
        speed_t want = speed_of(baud);
        fc_speed_bad = want != B0 && cfgetispeed(&t) != want;
    } else {
        fc_speed_bad = 0;
    }
    if (make_raw(fd, port) < 0) fc_speed_bad = 1;
    return fd;
}

static int write_msp(int fd, const uint16_t *c, int n) {
    uint8_t buf[6 + 2 * MAX_CH];
    uint8_t size = (uint8_t)(2 * n), sum = 0;
    buf[0] = '$'; buf[1] = 'M'; buf[2] = '<'; buf[3] = size; buf[4] = 200;
    for (int i = 0; i < n; i++) { buf[5 + 2 * i] = c[i] & 0xff; buf[6 + 2 * i] = c[i] >> 8; }
    for (int i = 3; i < 5 + size; i++) sum ^= buf[i];
    buf[5 + size] = sum;
    return (int)write(fd, buf, 6 + size);
}

/* CRSF's CRC-8 (DVB-S2, polynomial 0xD5), over a frame's type and payload. */
static uint8_t crc8_dvb_s2(uint8_t crc, uint8_t a) {
    crc ^= a;
    for (int i = 0; i < 8; i++) crc = (crc & 0x80) ? (uint8_t)((crc << 1) ^ 0xD5) : (uint8_t)(crc << 1);
    return crc;
}

/* A channel in µs as CRSF's 11-bit value, so that the flight controller reads the same µs as over MSP: Betaflight,
 * INAV, ArduPilot and ExpressLRS all take µs = 1500 + (value − 992) · 5/8 (1000 → 192, 1500 → 992, 2000 → 1792).
 * Kept to CRSF's 172…1811 (988…2012 µs, a radio's ends). */
static uint16_t crsf_value(uint16_t us) {
    int d = ((int)us - 1500) * 8;
    int v = 992 + (d >= 0 ? (d + 2) / 5 : -((-d + 2) / 5));
    return (uint16_t)(v < 172 ? 172 : v > 1811 ? 1811 : v);
}

/* CRSF RC_CHANNELS_PACKED (0x16): sync 0xC8 (to the flight controller), length 24, type, 16 channels × 11 bits
 * little endian, CRC-8 DVB-S2 over type + payload. Channels the station did not send stay in the middle (992). */
static int crsf_pack(uint8_t *buf, const uint16_t *c, int n) {
    uint8_t *p = buf + 3;
    memset(buf, 0, 26);
    buf[0] = 0xC8; buf[1] = 24; buf[2] = 0x16;
    uint32_t acc = 0;
    int bits = 0, at = 0;
    for (int i = 0; i < 16; i++) {
        acc |= (uint32_t)(i < n ? crsf_value(c[i]) : 992) << bits;
        bits += 11;
        while (bits >= 8) { p[at++] = (uint8_t)(acc & 0xff); acc >>= 8; bits -= 8; }
    }
    uint8_t crc = 0;
    for (int i = 2; i < 25; i++) crc = crc8_dvb_s2(crc, buf[i]);
    buf[25] = crc;
    return 26;
}

static int write_crsf(int fd, const uint16_t *c, int n) {
    uint8_t buf[26];
    crsf_pack(buf, c, n);
    return (int)write(fd, buf, sizeof buf);
}

static void crc_acc(uint8_t b, uint16_t *crc) {
    uint8_t t = b ^ (uint8_t)(*crc & 0xff);
    t ^= (uint8_t)(t << 4);
    *crc = (uint16_t)((*crc >> 8) ^ ((uint16_t)t << 8) ^ ((uint16_t)t << 3) ^ (t >> 4));
}

static int write_mavlink(int fd, const uint16_t *c, int n) {
    /* MAVLink 2 RC_CHANNELS_OVERRIDE (70): chan1..8, target system/component, chan9..18 (extensions). */
    uint8_t p[38], buf[12 + 38];
    memset(p, 0, sizeof p);
    for (int i = 0; i < 18; i++) {
        uint16_t v = i < n ? c[i] : (i < 8 ? 0 : 0xFFFF);  /* 0 = release (1–8), UINT16_MAX = ignore (9–18) */
        int off = i < 8 ? 2 * i : 18 + 2 * (i - 8);
        p[off] = v & 0xff; p[off + 1] = v >> 8;
    }
    p[16] = 1; p[17] = 1;  /* target system 1, autopilot component */
    int len = 38;
    while (len > 1 && p[len - 1] == 0) len--;  /* MAVLink 2 trims trailing zeros */
    buf[0] = 0xFD; buf[1] = (uint8_t)len; buf[2] = 0; buf[3] = 0; buf[4] = mav_seq++;
    buf[5] = 255; buf[6] = 190;  /* a ground station */
    buf[7] = 70; buf[8] = 0; buf[9] = 0;
    memcpy(buf + 10, p, len);
    uint16_t crc = 0xFFFF;
    for (int i = 1; i < 10 + len; i++) crc_acc(buf[i], &crc);
    crc_acc(124, &crc);  /* CRC_EXTRA of RC_CHANNELS_OVERRIDE */
    buf[10 + len] = crc & 0xff; buf[11 + len] = crc >> 8;
    return (int)write(fd, buf, 12 + len);
}

/* SHA-256 (FIPS 180-4) and HMAC (RFC 2104), small and plain: frames are under 128 bytes. */
typedef struct { uint32_t h[8]; uint8_t buf[64]; uint64_t len; int fill; } sha256_ctx;

static const uint32_t K256[64] = {
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2};

#define ROR(x, n) (((x) >> (n)) | ((x) << (32 - (n))))

static void sha256_block(sha256_ctx *c, const uint8_t *p) {
    uint32_t w[64], a, b, d, e, f, g, h, cc, t1, t2;
    for (int i = 0; i < 16; i++)
        w[i] = (uint32_t)p[4 * i] << 24 | (uint32_t)p[4 * i + 1] << 16 | (uint32_t)p[4 * i + 2] << 8 | p[4 * i + 3];
    for (int i = 16; i < 64; i++) {
        uint32_t s0 = ROR(w[i - 15], 7) ^ ROR(w[i - 15], 18) ^ (w[i - 15] >> 3);
        uint32_t s1 = ROR(w[i - 2], 17) ^ ROR(w[i - 2], 19) ^ (w[i - 2] >> 10);
        w[i] = w[i - 16] + s0 + w[i - 7] + s1;
    }
    a = c->h[0]; b = c->h[1]; cc = c->h[2]; d = c->h[3]; e = c->h[4]; f = c->h[5]; g = c->h[6]; h = c->h[7];
    for (int i = 0; i < 64; i++) {
        t1 = h + (ROR(e, 6) ^ ROR(e, 11) ^ ROR(e, 25)) + ((e & f) ^ (~e & g)) + K256[i] + w[i];
        t2 = (ROR(a, 2) ^ ROR(a, 13) ^ ROR(a, 22)) + ((a & b) ^ (a & cc) ^ (b & cc));
        h = g; g = f; f = e; e = d + t1; d = cc; cc = b; b = a; a = t1 + t2;
    }
    c->h[0] += a; c->h[1] += b; c->h[2] += cc; c->h[3] += d; c->h[4] += e; c->h[5] += f; c->h[6] += g; c->h[7] += h;
}

static void sha256_init(sha256_ctx *c) {
    static const uint32_t iv[8] = {0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
                                   0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19};
    memcpy(c->h, iv, sizeof iv);
    c->len = 0;
    c->fill = 0;
}

static void sha256_update(sha256_ctx *c, const uint8_t *p, size_t n) {
    for (size_t i = 0; i < n; i++) {
        c->buf[c->fill++] = p[i];
        if (c->fill == 64) { sha256_block(c, c->buf); c->fill = 0; }
    }
    c->len += n;
}

static void sha256_final(sha256_ctx *c, uint8_t out[32]) {
    uint64_t bits = c->len * 8;
    uint8_t pad = 0x80, zero = 0, lenb[8];
    sha256_update(c, &pad, 1);
    while (c->fill != 56) sha256_update(c, &zero, 1);
    for (int i = 0; i < 8; i++) lenb[i] = (uint8_t)(bits >> (56 - 8 * i));
    sha256_update(c, lenb, 8);
    for (int i = 0; i < 8; i++) {
        out[4 * i] = (uint8_t)(c->h[i] >> 24); out[4 * i + 1] = (uint8_t)(c->h[i] >> 16);
        out[4 * i + 2] = (uint8_t)(c->h[i] >> 8); out[4 * i + 3] = (uint8_t)c->h[i];
    }
}

static void hmac_sha256k(const uint8_t *key, const uint8_t *msg, size_t n, uint8_t out[32]) {
    uint8_t pad[64], inner[32];
    sha256_ctx c;
    memset(pad, 0x36, sizeof pad);
    for (int i = 0; i < KEY_LEN; i++) pad[i] ^= key[i];
    sha256_init(&c); sha256_update(&c, pad, 64); sha256_update(&c, msg, n); sha256_final(&c, inner);
    memset(pad, 0x5c, sizeof pad);
    for (int i = 0; i < KEY_LEN; i++) pad[i] ^= key[i];
    sha256_init(&c); sha256_update(&c, pad, 64); sha256_update(&c, inner, 32); sha256_final(&c, out);
}

/* Everything the agent sends by itself (the encoder's answers, the flight controller's data) goes to the pilot. */
static void hmac_sha256(const uint8_t *msg, size_t n, uint8_t out[32]) { hmac_sha256k(slots[pilot].key, msg, n, out); }

static int tag_ok(const uint8_t *key, const uint8_t *msg, size_t n, const uint8_t *tag) {
    uint8_t want[32], d = 0;
    hmac_sha256k(key, msg, n, want);
    for (int i = 0; i < MAC_LEN; i++) d |= want[i] ^ tag[i];  /* constant time */
    return d == 0;
}

/* The camera's health, read in a thread of its own so the 50 Hz control loop never waits for it. */
static pthread_mutex_t health_lock = PTHREAD_MUTEX_INITIALIZER;
static int16_t temp_dc = 0x7FFF;      /* chip temperature, 0.1 °C; 0x7FFF = unknown */
static uint16_t load_c = 0xFFFF;      /* 1-minute load average × 100; 0xFFFF = unknown */
static uint32_t uptime_s = 0;
/* CPU busy %, from /proc/stat over the last second; -1 = unknown. The load average is no measure of it: on the
 * SigmaStar chip the vendor's kernel threads (vif0_P0_MAIN, IspDriverThread…) sit in D state and keep it at 12–13
 * with ~40 % of the CPU idle. Sent as a line «uh_cpu_busy_pct N» after the /metrics lines (old stations skip it). */
static int cpu_busy = -1;
static int metrics_ok = 0;
/* No /metrics there (Waybeam answers 404): asked again only this rarely, not every second (each ask is a TCP
 * connection the encoder serves; real SSC30KQ 2026-12-09: the agent took 11 % of the CPU). */
#define METRICS_RETRY_S 60
static char metrics_text[METRICS_MAX + 1] = "";
#define ROAM_LEVEL 1 /* finding the station again (see roam_tick): the line «uh_roam» */
static uint32_t roam_hellos = 0, roam_follows = 0, follow_fails = 0;

/* The heat level from a new reading (see HEAT_WARM_DC). An unknown reading changes nothing: a failed `ipcinfo` must
 * neither ease the video nor give it back. */
static int heat_next(int level, int t, int warm, int hot) {
    if (t == 0x7FFF) return level;
    int want = t >= hot ? 2 : t >= warm ? 1 : 0;
    if (want >= level) return want;
    while (level > 0 && t < (level == 2 ? hot : warm) - HEAT_BACK_DC) level--;
    return level;
}

static void heat_note(int t) {
    int next = heat_next(heat_level, t, heat_warm_dc, heat_hot_dc);
    if (next == heat_level) return;
    if (next > heat_level) heat_rises++;
    fprintf(stderr, "uhagent: heat level %d -> %d at %d.%d C\n", heat_level, next, t / 10, t % 10);
    heat_level = next;
}

/* The video eased for the heat: the bitrate and frames the encoder is given (never higher than asked, never under the
 * pilot's lowest limit unless asked lower). */
static void heat_cap(int level, int low_kbps, int *kbps, int *fps) {
    if (level <= 0 || *kbps <= 0) return;
    int k = (int)((int64_t)*kbps * (level >= 2 ? HEAT_HOT_PCT : HEAT_WARM_PCT) / 100);
    if (k < low_kbps) k = low_kbps;
    if (k < *kbps) *kbps = k;
    if (*fps > HEAT_FPS) *fps = HEAT_FPS;
}

static void read_temp(void) {
    FILE *p = popen(temp_cmd, "r");
    char line[64] = "";
    int16_t t = 0x7FFF;
    if (p) {
        if (fgets(line, sizeof line, p)) {
            char *end;
            double v = strtod(line, &end);
            if (end != line && v > -40 && v < 150) t = (int16_t)(v * 10 + (v < 0 ? -0.5 : 0.5));
        }
        pclose(p);
    }
    pthread_mutex_lock(&health_lock);
    temp_dc = t;
    pthread_mutex_unlock(&health_lock);
    heat_note(t);
}

static void read_proc(void) {
    FILE *f = fopen("/proc/loadavg", "r");
    double load = -1, up = -1;
    if (f) { if (fscanf(f, "%lf", &load) != 1) load = -1; fclose(f); }
    f = fopen("/proc/uptime", "r");
    if (f) { if (fscanf(f, "%lf", &up) != 1) up = -1; fclose(f); }
    /* cpu  user nice system idle iowait irq softirq steal: idle + iowait = not busy */
    static unsigned long long last_total = 0, last_idle = 0;
    unsigned long long v[8] = {0}, total = 0, idle;
    int busy = -1, got = 0;
    f = fopen("/proc/stat", "r");
    if (f) {
        got = fscanf(f, "cpu %llu %llu %llu %llu %llu %llu %llu %llu", &v[0], &v[1], &v[2], &v[3], &v[4], &v[5],
                     &v[6], &v[7]);
        fclose(f);
    }
    if (got >= 4) {
        for (int i = 0; i < 8; i++) total += v[i];
        idle = v[3] + v[4];
        if (last_total && total > last_total && idle >= last_idle) {
            unsigned long long dt = total - last_total, di = idle - last_idle;
            busy = di >= dt ? 0 : (int)((dt - di) * 100 / dt);
        }
        last_total = total;
        last_idle = idle;
    }
    pthread_mutex_lock(&health_lock);
    cpu_busy = busy;
    load_c = load < 0 ? 0xFFFF : load * 100 > 65000 ? 65000 : (uint16_t)(load * 100 + 0.5);
    uptime_s = up < 0 ? 0 : (uint32_t)up;
    pthread_mutex_unlock(&health_lock);
}

static long uptime_whole(void) {
    double up = -1;
    FILE *f = fopen("/proc/uptime", "r");
    if (f) { if (fscanf(f, "%lf", &up) != 1) up = -1; fclose(f); }
    return up < 0 ? -1 : (long)up;
}

/* ---- Is the drone armed? (direct tunnels, PR 3) -----------------------------------------------------------------
 * Read out of the flight controller's data the agent carries anyway, never asked for just for this:
 *   MSP      the answers to MSP_STATUS (101) and MSP_STATUS_EX (150): flightModeFlags bit 0, the ARM box, which
 *            Betaflight and INAV always put first (the station's own rule, msp_runtime.py);
 *   MAVLink  the HEARTBEAT of the vehicle (the first sender whose autopilot is not «invalid», as the station's
 *            mavlink_runtime.py): base_mode bit 7, MAV_MODE_FLAG_SAFETY_ARMED (ArduPilot, PX4);
 *   CRSF     nothing says it: unknown.
 * Unknown is a normal answer: no flight controller, CRSF only, no station asking for the data (the port is read only
 * then), or nothing heard for ARMED_FRESH_MS. The camera's own scripts (Uhiles uhwg) read the note: «armed=1|0|u»,
 * «at=<uptime s>» and «fly=1|0», written whole at every change and every ARMED_EVERY_MS. */
#define ARMED_FRESH_MS 3000
#define ARMED_EVERY_MS 1000
static int armed_last = -1;  /* 1 armed, 0 disarmed, -1 never heard */
static int64_t armed_ms = 0;
static uint8_t arm_buf[768];
static int arm_len = 0, arm_sys = -1, arm_comp = -1;
static void crc_acc(uint8_t b, uint16_t *crc);
static int mav_extra_of(uint32_t id);

/* The pilot's slot is freed on a «disarmed» the flight controller said since his last channels, or on its word of
 * this very pass of the loop (armed_sure) while they keep coming. */
static int armed_word = 0;   /* a word was read since the loop last looked */
static int armed_sure = 0;   /* this pass: «disarmed» was read just now */
static int forget_waits = 0; /* a pilot to forget waits for the flight controller's next word (slot_forget) */

static int armed_now(int64_t now) { return armed_last >= 0 && now - armed_ms <= ARMED_FRESH_MS ? armed_last : -1; }

/* One frame at the start of p (p[0] is its first byte): its length when whole and good, 0 = not all here yet,
 * -1 = not a frame. */
static int armed_msp(const uint8_t *p, int n, int64_t now) {
    if (n < 2) return 0;
    if (p[1] != 'M') return -1;
    if (n < 3) return 0;
    if (p[2] != '>' && p[2] != '!' && p[2] != '<') return -1;
    if (n < 6) return 0;
    int len = p[3], total = 6 + len;
    if (n < total) return 0;
    uint8_t x = 0;
    for (int k = 3; k < 5 + len; k++) x ^= p[k];
    if (x != p[5 + len]) return -1;
    if (p[2] == '>' && (p[4] == 101 || p[4] == 150) && len >= 10) {
        armed_last = p[5 + 6] & 1;
        armed_ms = now;
        armed_word = 1;
    }
    return total;
}

/* The messages the station's data come from, and how often an ArduPilot that sends none of them is asked for each
 * (mav_streams_tick): about 1 KB/s together, 0,4 KB/s on a slow line (each once a second). */
static struct { uint16_t id, every_ms; int64_t seen_ms, asked_ms; int asked; } mav_streams[] = {
    {1, 500}, {33, 250}, {30, 100}, {24, 500}, {74, 250}, {65, 250}, {147, 1000},
};  /* SYS_STATUS, GLOBAL_POSITION_INT, ATTITUDE, GPS_RAW_INT, VFR_HUD, RC_CHANNELS, BATTERY_STATUS */
#define MAV_STREAMS_N ((int)(sizeof mav_streams / sizeof mav_streams[0]))
static int mav_ardupilot = 0;  /* the vehicle's heartbeat names ArduPilot */
static int mav_others = 0;     /* another vehicle was heard on this port too (a shared telemetry radio): which is ours? */

static int armed_mav(const uint8_t *p, int n, int64_t now) {
    int v2 = p[0] == 0xFD, head = v2 ? 10 : 6;
    if (n < head) return 0;
    int len = p[1], total = head + len + 2 + (v2 && (p[2] & 1) ? 13 : 0);
    if (n < total) return 0;
    uint32_t id = v2 ? (uint32_t)(p[7] | p[8] << 8 | p[9] << 16) : p[5];
    int extra = mav_extra_of(id);
    if (extra < 0) return -1;
    uint16_t crc = 0xFFFF;
    for (int k = 1; k < head + len; k++) crc_acc(p[k], &crc);
    crc_acc((uint8_t)extra, &crc);
    if ((crc & 0xff) != p[head + len] || (crc >> 8) != p[head + len + 1]) return -1;
    if (id == 0) {
        uint8_t beat[9] = {0};
        memcpy(beat, p + head, len < 9 ? (size_t)len : 9);
        int sys = p[v2 ? 5 : 3], comp = p[v2 ? 6 : 4];
        if (arm_sys < 0 && beat[5] != 8) { arm_sys = sys; arm_comp = comp; }
        if (beat[5] != 8 && (sys != arm_sys || comp != arm_comp)) mav_others = 1;
        if (sys == arm_sys && comp == arm_comp) {
            armed_last = beat[6] & 0x80 ? 1 : 0;
            armed_ms = now;
            armed_word = 1;
            mav_ardupilot = beat[5] == 3;
        }
    } else if (p[v2 ? 5 : 3] == arm_sys) {
        for (int i = 0; i < MAV_STREAMS_N; i++)
            if (mav_streams[i].id == id) { mav_streams[i].seen_ms = now; mav_streams[i].asked = 0; }
    }
    return total;
}

static void armed_feed(const uint8_t *p, int n, int64_t now) {
    if (crsf) return;
    while (n > 0) {
        int room = (int)sizeof arm_buf - arm_len, take = n < room ? n : room, at = 0;
        memcpy(arm_buf + arm_len, p, (size_t)take);
        arm_len += take; p += take; n -= take;
        while (at < arm_len) {
            uint8_t c = arm_buf[at];
            int used = -1;
            if (mavlink) { if (c == 0xFE || c == 0xFD) used = armed_mav(arm_buf + at, arm_len - at, now); }
            else if (c == '$') used = armed_msp(arm_buf + at, arm_len - at, now);
            if (used == 0) {
                if (at || arm_len < (int)sizeof arm_buf) break;  /* the rest of it comes with the next bytes */
                used = -1;                                         /* never: a «frame» longer than the buffer */
            }
            at += used > 0 ? used : 1;
        }
        memmove(arm_buf, arm_buf + at, (size_t)(arm_len - at));
        arm_len -= at;
    }
}

static void armed_note(int64_t now) {
    static int64_t last = 0, again_at = 0;
    static int said = -2, said_fly = -1;
    int a = armed_now(now);
    /* «fly»: armed cannot be asked here and a pilot holds the controls with his channels going out, so the drone may
     * be flying (the very rule that keeps the pilot's slot, slot_forget). It stays while his link is silent. */
    int fly = a < 0 && control && last_frame_ms >= 0;
    /* «pilot»: whose the camera's video is; empty once that station was silent long enough to lose the drone. Another
     * station looks here before it writes its own address into Waybeam (the station's camera_outgoing.py). Nobody is
     * named by a start alone, nor by the image's own agent while it does not know who flies: after a camera restart in flight its config
     * names who prepared the camera, not who flies, and the flying one must get its video back at once. */
    static char said_pilot[SLOT_ID + 1] = "-";
    int64_t spoke = slots[pilot].heard_ms;
    const char *who = slots[pilot].used && !boot_unknown() && spoke > agent_start_ms && now - spoke < takeover_ms
                          ? slots[pilot].id : "";
    if (!armed_path[0] || (a == said && fly == said_fly && !strcmp(who, said_pilot) && now - last < ARMED_EVERY_MS))
        return;
    /* It could not be written (no room, no folder): tried again in a second, not in every pass of the loop. */
    if (now < again_at) return;
    again_at = now + ARMED_EVERY_MS;
    long up = uptime_whole();
    if (up < 0) return;
    char tmp[160];
    snprintf(tmp, sizeof tmp, "%s.new", armed_path);
    FILE *f = fopen(tmp, "w");
    if (!f) return;
    fprintf(f, "armed=%s\nat=%ld\nfly=%d\npilot=%s\n", a < 0 ? "u" : a ? "1" : "0", up, fly, who);
    if (fclose(f) == 0 && rename(tmp, armed_path) == 0) {
        last = now; said = a; said_fly = fly; again_at = 0;
        snprintf(said_pilot, sizeof said_pilot, "%s", who);
    }
}

/* A signed status request came (from any station): its time for uhguard, «at=<uptime s>», written whole (a new file
 * renamed over the old one), at most every HEARD_EVERY_MS. The SSH note /tmp/uh_station can fail on a slow or lossy
 * link while these requests still get through, and the station is plainly there then. */
static void heard_note(int64_t now) {
    static int64_t last = -HEARD_EVERY_MS;
    if (!heard_path[0] || now - last < HEARD_EVERY_MS) return;
    last = now;
    long up = uptime_whole();
    if (up < 0) return;
    char tmp[160];
    snprintf(tmp, sizeof tmp, "%s.new", heard_path);
    FILE *f = fopen(tmp, "w");
    if (!f) return;
    fprintf(f, "at=%lu\n", (unsigned long)up);
    if (fclose(f) == 0) rename(tmp, heard_path);
}

/* One HTTP/1.0 GET on the camera itself: the status code (0 = no answer) and the body (NUL-terminated). */
static int http_get(const char *host, int port, const char *path, char *buf, size_t cap, int timeout_ms, char **body) {
    size_t got = 0;
    int status = 0, s = socket(AF_INET, SOCK_STREAM, 0);
    *body = buf;
    buf[0] = 0;
    if (s < 0) return 0;
    struct timeval tv = {timeout_ms / 1000, (timeout_ms % 1000) * 1000};
    setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
    setsockopt(s, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof tv);
    struct sockaddr_in a = {0};
    a.sin_family = AF_INET;
    a.sin_port = htons((uint16_t)port);
    if (inet_pton(AF_INET, host, &a.sin_addr) == 1 && connect(s, (struct sockaddr *)&a, sizeof a) == 0) {
        char req[256];
        int len = snprintf(req, sizeof req, "GET %s HTTP/1.0\r\nHost: localhost\r\nConnection: close\r\n\r\n", path);
        if (len > 0 && len < (int)sizeof req && write(s, req, (size_t)len) == len) {
            ssize_t n;
            while (got < cap - 1 && (n = read(s, buf + got, cap - 1 - got)) > 0) got += (size_t)n;
        }
    }
    close(s);
    buf[got] = 0;
    char *text = strstr(buf, "\r\n\r\n");
    if (got > 12 && !strncmp(buf, "HTTP/1.", 7)) status = atoi(buf + 9);
    *body = text ? text + 4 : buf + got;
    return status;
}

/* What the agent counted itself of the video it watches (bytes, ever) and the bitrate made of it each second. */
static int fec_sock;  /* defined with the spares below */
static pthread_mutex_t video_lock = PTHREAD_MUTEX_INITIALIZER;
static uint64_t video_bytes = 0, second_bytes = 0;
static int video_kbps = -1, second_kbps = -1;  /* the main video's; the USB camera's own stream's */

#define AUDIO_PT 98     /* Waybeam's Opus (the microphone, in the video's own stream): never protected */
#define THERMAL_PT 99   /* the USB camera's own H.265 (its own port): never protected */

/* One RTP packet (its first bytes, n of its payload): the two cameras apart (bench 2.1.51: both in one number, and
 * the station said «втрачається 54 %» with nothing lost). The microphone is no video. */
static void count_video(const uint8_t *rtp, int n) {
    int pt = n >= 2 ? rtp[1] & 0x7F : 0;
    if (pt == AUDIO_PT) return;
    pthread_mutex_lock(&video_lock);
    if (pt == THERMAL_PT) second_bytes += (uint64_t)n;
    else video_bytes += (uint64_t)n;
    pthread_mutex_unlock(&video_lock);
}

static void update_video_kbps(void) {
    static uint64_t last = 0, last2 = 0;
    static int64_t last_ms = -1;
    int64_t now = now_ms();
    pthread_mutex_lock(&video_lock);
    uint64_t bytes = video_bytes, bytes2 = second_bytes;
    pthread_mutex_unlock(&video_lock);
    if (last_ms >= 0 && now > last_ms) {
        video_kbps = (int)((bytes - last) * 8 / (uint64_t)(now - last_ms));
        second_kbps = (int)((bytes2 - last2) * 8 / (uint64_t)(now - last_ms));
    }
    last = bytes;
    last2 = bytes2;
    last_ms = now;
}

/* The frames the camera really gives (real SSC30KQ 2026-12-10: 5 fps for minutes while Waybeam's /api/v1/fps/live
 * and isp_fps said 30 — both give the configured number). SigmaStar's MI proc files: a line of names, the values on
 * the next line. fps_real10: the encoder's Fps_1s ×10, fps_sensor: the sensor pad's fps; -1 unknown. fps_want: the
 * frames the agent set (presets), fps_reason: FR_* (after FPS_LOW_S seconds low), fps_fixes: what was done about it
 * (our Waybeam's sensor kicks + the agent's re-binds). fps_watcher: 1 + kicks when uh_fps runs (image v0.2.15+). */
enum { FR_OK, FR_SENSOR_FIXING, FR_SENSOR_STUCK, FR_ENCODER };
#define FPS_LOW_S 3
#define FPS_REBINDS 2 /* the agent's own re-binds for one wanted rate, at most */
#define FPS_KICKS 3   /* the agent's own sensor kicks (ISP bin reload) for one wanted rate, at most */
static int fps_real10 = -1, fps_sensor = -1, fps_want = 0, fps_reason = FR_OK, fps_fixes = 0, fps_watcher = 0;
/* The latency's parts that the camera knows (the line «uh_lat»): the encoder's picture height and the intra-refresh
 * wave (rows a frame at what frame rate, from our Waybeam's watcher); the uptime at the first delivered frame. */
static int lat_height = -1, lat_ir_lines = 0, lat_ir_fps = 0, boot_first_s = -1;

/* The value under `column` (a whole word in a header line) on the next line of a SigmaStar proc file. */
static int mi_column(const char *path, const char *column, int plain, double *out) {
    static char text[16384];
    FILE *f = fopen(path, "r");
    if (!f) return -1;
    size_t n = fread(text, 1, sizeof text - 1, f);
    fclose(f);
    text[n] = 0;
    size_t clen = strlen(column);
    for (char *line = text; line && *line;) {
        char *eol = strchr(line, '\n');
        if (eol) *eol = 0;
        int idx = 0, found = -1;
        for (char *w = line; *w;) {
            while (*w == ' ' || *w == '\t') w++;
            if (!*w) break;
            char *e = w;
            while (*e && *e != ' ' && *e != '\t') e++;
            if ((size_t)(e - w) == clen && !strncmp(w, column, clen)) { found = idx; break; }
            idx++;
            w = e;
        }
        if (found >= 0) {
            if (!eol) return -1;
            char *next = eol + 1, *neol = strchr(next, '\n');
            if (neol) *neol = 0;
            idx = 0;
            for (char *w = next; *w;) {
                while (*w == ' ' || *w == '\t') w++;
                if (!*w) break;
                char *e = w;
                while (*e && *e != ' ' && *e != '\t') e++;
                if (idx++ == found) {
                    char *end;
                    double v = strtod(w, &end);
                    if (end != e || v < 0 || v > 1e6) return -1;
                    if (!plain && v >= 1000) v /= 1000; /* some SDKs give the sensor's rate ×1000 (30000 = 30) */
                    if (!plain && v > 240) return -1;
                    *out = v;
                    return 0;
                }
                w = e;
            }
            return -1;
        }
        line = eol ? eol + 1 : NULL;
    }
    return -1;
}

static void read_real_fps(void) {
    char path[160];
    double v = -1;
    int real10 = -1, sensor = -1, watcher = 0, height = -1, ir_lines = 0, ir_fps = 0, first = -1;
    snprintf(path, sizeof path, "%s/mi_venc/mi_venc0", mi_proc);
    if (mi_column(path, "Fps_1s", 0, &v) == 0) real10 = (int)(v * 10 + 0.5);
    if (mi_column(path, "Height", 1, &v) == 0 && v > 0) height = (int)v;
    snprintf(path, sizeof path, "%s/mi_sensor/mi_sensor0", mi_proc);
    if (mi_column(path, "fps", 0, &v) == 0) sensor = (int)(v + 0.5);
    FILE *f = fopen(uhfps_path, "r");
    if (f) {
        unsigned s = 0, w = 0, k = 0;
        int venc10 = 0;
        unsigned irl = 0, irf = 0;
        int got = fscanf(f, "sensor %u %u kicks %u venc %d ir %u %u", &s, &w, &k, &venc10, &irl, &irf);
        if (got >= 3) watcher = 1 + (int)k;
        if (got == 6) { ir_lines = (int)irl; ir_fps = (int)irf; }
        fclose(f);
    }
    if (boot_first_s < 0 && boot_path[0] && (f = fopen(boot_path, "r"))) {
        int sec = -1;
        if (fscanf(f, "firstframe=%d", &sec) == 1 && sec >= 0) first = sec;
        fclose(f);
    }
    pthread_mutex_lock(&health_lock);
    lat_height = height;
    lat_ir_lines = ir_lines;
    lat_ir_fps = ir_fps;
    if (first >= 0) boot_first_s = first;
    fps_real10 = real10;
    fps_sensor = sensor;
    fps_watcher = watcher;
    pthread_mutex_unlock(&health_lock);
}

/* majestic's /metrics (no login): only the lines about the video encoder go to the station. An encoder without
 * /metrics (Waybeam): the bitrate the agent counted itself, when it watches the video. */
static void read_metrics(void) {
    static char buf[65536];
    char kept[METRICS_MAX + 1] = "", *text;
    static int64_t next_ms = 0;
    size_t used = 0;
    int ok = 0, status = 0;
    if (now_ms() >= next_ms) {
        status = http_get(metrics_host, metrics_port, "/metrics", buf, sizeof buf, 400, &text);
        if (status != 200) next_ms = now_ms() + METRICS_RETRY_S * 1000;
    }
    if (status == 200) {
        char *save = NULL;
        for (char *line = strtok_r(text, "\n", &save); line; line = strtok_r(NULL, "\n", &save)) {
            size_t len = strcspn(line, "\r");
            if (line[0] == '#' || !strstr(line, "venc") || used + len + 1 > METRICS_MAX - METRICS_OWN) continue;
            memcpy(kept + used, line, len);
            used += len;
            kept[used++] = '\n';
        }
        kept[used] = 0;
        ok = used > 0;
    }
    update_video_kbps();
    if (!ok && fec_sock >= 0 && video_kbps >= 0) {
        used = (size_t)snprintf(kept, sizeof kept, "venc0_bitrate_kbps %d\nvenc1_bitrate_kbps %d\n", video_kbps,
                                second_kbps);
        ok = 1;
    }
    read_real_fps();
    pthread_mutex_lock(&health_lock);
    if (cpu_busy >= 0) used += (size_t)snprintf(kept + used, sizeof kept - used, "uh_cpu_busy_pct %d\n", cpu_busy);
    /* «uh_fps <delivered ×10> <sensor> <wanted> <reason> <fixes>», -1 unknown (old stations skip it: no «venc»). */
    if (fps_real10 >= 0 || fps_sensor >= 0)
        used += (size_t)snprintf(kept + used, sizeof kept - used, "uh_fps %d %d %d %d %d\n", fps_real10, fps_sensor,
                                 fps_want, fps_reason, fps_fixes);
    /* «uh_zone_fast <forwarded> <dropped as old>»: this agent takes type 6 (the station then sends the zone's target
     * every frame; without the line it uses the encoder bridge). */
    if (zone_sock >= 0)
        used += (size_t)snprintf(kept + used, sizeof kept - used, "uh_zone_fast %u %u %u\n", zone_fwd, zone_old, trk_fwd);
    /* «uh_roam <level> <video re-pointed> <hellos sent> <re-points refused>»: this agent calls the station when it is
     * quiet and moves the video to it (value 12 of the status request); old stations skip the line. */
    used += (size_t)snprintf(kept + used, sizeof kept - used, "uh_roam %d %u %u %u\n", ROAM_LEVEL, roam_follows,
                             roam_hellos, follow_fails);
    /* «uh_boot <uptime s at the first delivered frame, -1 not yet/unknown> <uptime s now>»: the time from power-on to the
     * first frame (the camera's own clock starts at power-on; the encoder waits up to 20 s for the flight controller
     * scan). Old stations skip it. */
    used += (size_t)snprintf(kept + used, sizeof kept - used, "uh_boot %d %u\n", boot_first_s, uptime_s);
    /* «uh_lat <frame interval ms×10> <intra-refresh wave ms, -1 unknown> <mean frame kbit×10>»: the parts of the
     * latency the camera itself can tell: how far apart the frames are, how long a damaged picture takes to heal, how
     * much one frame is on the wire at this bitrate. -1 when the frames or the rate are not known. */
    if (fps_real10 > 0) {
        int wave = -1;
        if (lat_ir_lines > 0 && lat_ir_fps > 0 && lat_height > 0) {
            int rows = (lat_height + 31) / 32, frames = (rows + lat_ir_lines - 1) / lat_ir_lines;
            wave = frames * 1000 / lat_ir_fps;
        }
        int kbit10 = video_kbps >= 0 ? (int)((int64_t)video_kbps * 100 / fps_real10) : -1;
        used += (size_t)snprintf(kept + used, sizeof kept - used, "uh_lat %d %d %d\n", 100000 / fps_real10, wave,
                                 kbit10);
    }
    /* «uh_heat <level 0|1|2> <warm 0.1 °C> <hot 0.1 °C> <rises>»: the video eased for the chip's heat (old stations skip it). */
    used += (size_t)snprintf(kept + used, sizeof kept - used, "uh_heat %d %d %d %u\n", heat_level, heat_warm_dc,
                             heat_hot_dc, heat_rises);
    /* «uh_pause <asked 0|1> <paused 0|1> <pauses>»: the station's own pause of the main video (old stations skip it). */
    used += (size_t)snprintf(kept + used, sizeof kept - used, "uh_pause %d %d %u\n", vp_st_now & 1, (vp_st_now >> 1) & 1,
                             vp_st_pauses);
    if (used > METRICS_MAX) used = METRICS_MAX;
    metrics_ok = ok;
    memcpy(metrics_text, kept, used + 1);
    pthread_mutex_unlock(&health_lock);
}

/* The encoder bridge: one request at a time, made in its own thread (the 50 Hz loop never waits). */
static pthread_mutex_t enc_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t enc_cond = PTHREAD_COND_INITIALIZER;
static int enc_pending = 0, enc_sock = -1;
static char enc_path[ENC_PATH_MAX + 1];
static uint8_t enc_seq[4];
static struct sockaddr_storage enc_from;
static socklen_t enc_fromlen;
static uint32_t enc_done = 0;

/* Answer (little endian): "UH" version 0x83 seq status(u16) blen(u16) then blen bytes of the body, then the tag. */
static void enc_answer(int sock, const uint8_t *seq, int status, const char *body, struct sockaddr_storage *to,
                       socklen_t tolen) {
    uint8_t r[12 + ENC_BODY_MAX + MAC_LEN], tag[32];
    size_t blen = body ? strlen(body) : 0;
    if (blen > ENC_BODY_MAX) blen = ENC_BODY_MAX;
    r[0] = 'U'; r[1] = 'H'; r[2] = VERSION; r[3] = 0x83;
    memcpy(r + 4, seq, 4);
    r[8] = (uint8_t)(status & 0xff); r[9] = (uint8_t)(status >> 8);
    r[10] = (uint8_t)(blen & 0xff); r[11] = (uint8_t)(blen >> 8);
    if (blen) memcpy(r + 12, body, blen);
    hmac_sha256(r, 12 + blen, tag);
    memcpy(r + 12 + blen, tag, MAC_LEN);
    sendto(sock, r, 12 + blen + MAC_LEN, 0, (struct sockaddr *)to, tolen);
}

static void *enc_loop(void *unused) {
    (void)unused;
    static char buf[8192];
    for (;;) {
        char path[ENC_PATH_MAX + 1];
        uint8_t seq[4];
        struct sockaddr_storage to;
        socklen_t tolen;
        pthread_mutex_lock(&enc_lock);
        while (!enc_pending) pthread_cond_wait(&enc_cond, &enc_lock);
        memcpy(path, enc_path, sizeof path);
        memcpy(seq, enc_seq, 4);
        to = enc_from;
        tolen = enc_fromlen;
        pthread_mutex_unlock(&enc_lock);
        char *body;
        int status = http_get(enc_host, enc_port, path, buf, sizeof buf, 3000, &body);
        enc_answer(enc_sock, seq, status, body, &to, tolen);
        pthread_mutex_lock(&enc_lock);
        enc_pending = 0;
        enc_done++;
        pthread_mutex_unlock(&enc_lock);
    }
    return NULL;
}

/* Only the encoder's own API and its key-frame request; printable, no spaces. */
static int enc_path_ok(const char *p) {
    if (strncmp(p, "/api/v1/", 8) && strcmp(p, "/request/idr")) return 0;
    for (; *p; p++)
        if (*p <= ' ' || *p > '~') return 0;
    return 1;
}

/* IR-cut filter («шторка», day/night): a short pulse on its two pins, like majestic does (day: pin1, night: pin2),
 * then both low so the coil is not left powered. In its own thread: the 50 Hz control loop never waits. */
static void gpio_write(int pin, const char *file, const char *value) {
    char path[64];
    snprintf(path, sizeof path, "/sys/class/gpio/gpio%d/%s", pin, file);
    FILE *f = fopen(path, "w");
    if (f) { fputs(value, f); fclose(f); }
}

static void gpio_out(int pin, int value) {
    char path[64];
    snprintf(path, sizeof path, "/sys/class/gpio/gpio%d", pin);
    if (access(path, F_OK)) {
        FILE *f = fopen("/sys/class/gpio/export", "w");
        if (f) { fprintf(f, "%d", pin); fclose(f); }
    }
    gpio_write(pin, "direction", "out");
    gpio_write(pin, "value", value ? "1" : "0");
}

static void *ircut_pulse(void *arg) {
    int night = arg != NULL;
    gpio_out(ircut_pin1, !night);
    gpio_out(ircut_pin2, night);
    usleep(150 * 1000);
    gpio_out(ircut_pin1, 0);
    gpio_out(ircut_pin2, 0);
    if (irled_pin >= 0) gpio_out(irled_pin, night);
    return NULL;
}

static void ircut_from_camera(void) {
    static int asked = 0;
    if (asked) return;
    asked = 1;
    FILE *p = popen("uhircut 2>/dev/null", "r");
    if (!p) return;
    int a = -1, b = -1, led = -1;
    if (fscanf(p, "%d %d", &a, &b) == 2 && a >= 0 && a < 512 && b >= 0 && b < 512 && a != b) {
        if (ircut_pin1 < 0) { /* the station's pins (config) win */
            ircut_pin1 = a;
            ircut_pin2 = b;
        }
        if (fscanf(p, " led=%d", &led) == 1 && led >= 0 && led < 512 && led != ircut_pin1 && led != ircut_pin2)
            irled_pin = led;
    }
    pclose(p);
}

static int ircut(int night) {
    ircut_from_camera();
    if (ircut_pin1 < 0 || ircut_pin2 < 0) return 404;
    pthread_t t;
    if (pthread_create(&t, NULL, ircut_pulse, night ? (void *)1 : NULL)) return 503;
    pthread_detach(t);
    return 200;
}

static int64_t tape_quiet_s(void); /* seconds since a station was last heard, -1 never (defined with the roaming) */

/* The camera's numbers every 10 s (the «black box» of numbers): the last TAPE_LINES lines in tape_path, rewritten whole
 * (a RAM file: costs no flash; uhlastlog copies it to the flash next to the log, so a hang the watchdog resets, which
 * clears RAM, still leaves the minutes before it). «up=<s> temp=<0.1 °C> load=<x100> cpu=<%> fps=<delivered x10>
 * sens=<sensor> kbps=<bitrate> quiet=<s since a station>», -1/32767 unknown. */
static void tape_note(void) {
    static char ring[TAPE_LINES][112];
    static int count = 0;
    if (!tape_path[0]) return;
    pthread_mutex_lock(&health_lock);
    char *slot = ring[count % TAPE_LINES];
    snprintf(slot, sizeof ring[0], "up=%u temp=%d load=%d cpu=%d fps=%d sens=%d kbps=%d quiet=%lld", uptime_s, temp_dc,
             load_c == 0xFFFF ? -1 : (int)load_c, cpu_busy, fps_real10, fps_sensor, video_kbps,
             (long long)tape_quiet_s());
    pthread_mutex_unlock(&health_lock);
    count++;
    char tmp[128];
    snprintf(tmp, sizeof tmp, "%s.new", tape_path);
    FILE *f = fopen(tmp, "w");
    if (!f) return;
    for (int n = count > TAPE_LINES ? count - TAPE_LINES : 0; n < count; n++) fprintf(f, "%s\n", ring[n % TAPE_LINES]);
    if (fclose(f) == 0) rename(tmp, tape_path);
}

/* A number after "key": inside text (0 when not there). */
static int json_int_after(const char *text, const char *key) {
    const char *v = text ? strstr(text, key) : NULL;
    if (!v) return 0;
    v = strchr(v, ':');
    return v ? atoi(v + 1) : 0;
}

static int json_true_after(const char *text, const char *key) {
    const char *v = text ? strstr(text, key) : NULL;
    if (v) v = strchr(v, ':');
    if (v) do v++; while (*v == ' ');
    return v && !strncmp(v, "true", 4);
}

static void read_usb_pic(void) {
    static char buf[2048];
    char *body;
    if (!enc_host[0]) return;
    int status = http_get(enc_host, enc_port, "/api/v1/pip", buf, sizeof buf, 1000, &body);
    if (status == 200) {
        const char *st = strstr(body, "\"stream\":{"), *preset = strstr(body, "\"preset\":");
        int level = strstr(body, "\"level\":") ? json_int_after(body, "\"level\":") : TH_LEVEL_TOP;
        int full = 0, step = 0;
        usb_th_on = json_true_after(st, "\"on\"");
        usb_th_kbps = usb_th_on ? json_int_after(st, "\"kbps\"") : 0;
        usb_th_paused = usb_th_on && json_true_after(st, "\"paused\"");
        if (preset) preset += strspn(preset + 9, " \"") + 9;  /* its value: auto, k2560… */
        /* What it can use at its best: the firmware says it («full»), else by its preset and its picture. */
        int is_auto = preset && !strncmp(preset, "auto\"", 5);
        if (strstr(body, "\"full\":")) {
            full = json_int_after(body, "\"full\":");
        } else if (preset && sscanf(preset, "k%d", &step) == 1) {
            full = step;
        } else if (usb_th_kbps > 0 && level > 0) {
            int most = json_int_after(body, "\"amax\":"), w = json_int_after(body, "\"width\":");
            int h = json_int_after(body, "\"height\":"), f = json_int_after(body, "\"fps\":");
            full = !is_auto ? usb_th_kbps : most > 0 ? most : usb_th_kbps << (TH_LEVEL_TOP - (level > 3 ? 3 : level));
            if (is_auto && w > 0 && h > 0 && w <= 8192 && h <= 8192) {
                int need = (int)((int64_t)w * h * (f <= 0 || f > 30 ? 25 : f) * 3 / 10 / 1024);
                if (need < 350) need = 350;
                if (full > need) full = need;
            }
        }
        if (full > 0) pip_full = full;
        pip_low = json_int_after(body, "\"amin\":");
        pip_auto = is_auto;
        pip_cap_ok = strstr(body, "\"cap\":") != NULL;
        pip_there = json_true_after(body, "\"present\"");
    }
    else if (status == 404) usb_th_on = usb_th_kbps = usb_th_paused = pip_there = pip_cap_ok = pip_full = 0;
}

static void *health_loop(void *unused) {
    (void)unused;
    for (int i = 0;; i++) {
        read_proc();
        read_metrics();
        if (i % 10 == 5) tape_note();
        if (i % 5 == 0) read_temp();  /* ipcinfo starts a process: every 5 s is enough for a temperature */
        if (i % 2 == 0) read_usb_pic();
        sleep(1);
    }
    return NULL;
}


/* ---- spare packets for the video (FEC) ------------------------------------------------------------------ */
#define FEC_MAX_K 48    /* data packets in one group (a big key frame is cut into several) */
#define FEC_MAX_M 16    /* spares in one group */
#define FEC_Y 16        /* Cauchy matrix: x_j = j, y_i = FEC_Y + i */
#define FEC_SYM 1504    /* a symbol: the packet's length (2 bytes) and up to 1502 bytes of it */
#define FEC_FLOWS 4
#define FEC_GROUP_MS 40 /* a group with no new packet this long is closed (its spares go out) */
#define ZT_PORT 9993    /* ZeroTier's own UDP: never taken for video */

static uint8_t gf_exp[512], gf_log[256], gf_mul[256][256];
static uint32_t fec_data = 0, fec_spares = 0;
static int fec_sock = -1, raw4 = -1, raw6 = -1, plain4 = -1, plain6 = -1, fec_raw_ok = 0;

typedef struct {
    int used, open, rows, k, maxlen;
    int64_t last_ms;
    int v6;
    uint8_t src[16], dst[16];
    uint16_t sport, dport, first, next;
    uint32_t ssrc, ts;
    uint8_t acc[FEC_MAX_M][FEC_SYM];
} fec_flow;
static fec_flow flows[FEC_FLOWS];

static void gf_init(void) {
    int x = 1;
    for (int i = 0; i < 255; i++) {
        gf_exp[i] = (uint8_t)x;
        gf_log[x] = (uint8_t)i;
        x <<= 1;
        if (x & 0x100) x ^= 0x11D;
    }
    for (int i = 255; i < 512; i++) gf_exp[i] = gf_exp[i - 255];
    for (int a = 0; a < 256; a++)
        for (int b = 0; b < 256; b++) gf_mul[a][b] = (a && b) ? gf_exp[gf_log[a] + gf_log[b]] : 0;
}

static uint8_t coef(int j, int i) { return gf_exp[255 - gf_log[j ^ (FEC_Y + i)]]; }

/* a[0..n) ^= c * s[0..n) in the field: every byte of the video, once for every spare. By the table, byte after byte, it
 * took ~12 % of the camera's only core at 12 Mbit/s, and the second camera fell from 23 to 12 pictures a second for it
 * (bench 2027-01-02, fault O6). c * s = c * (its high half) ^ c * (its low half): two tables of 16, 16 bytes at once. */
static void gf_add(uint8_t *a, const uint8_t *s, int n, uint8_t c) {
    const uint8_t *t = gf_mul[c];
    int b = 0;
#ifdef __ARM_NEON
    uint8_t high[16];
    for (int i = 0; i < 16; i++) high[i] = t[i << 4];
    uint8x8x2_t lo = {{vld1_u8(t), vld1_u8(t + 8)}}, hi = {{vld1_u8(high), vld1_u8(high + 8)}};
    uint8x16_t half = vdupq_n_u8(15);
    for (; b + 16 <= n; b += 16) {
        uint8x16_t v = vld1q_u8(s + b), l = vandq_u8(v, half), h = vshrq_n_u8(v, 4);
        uint8x16_t r = veorq_u8(vcombine_u8(vtbl2_u8(lo, vget_low_u8(l)), vtbl2_u8(lo, vget_high_u8(l))),
                                vcombine_u8(vtbl2_u8(hi, vget_low_u8(h)), vtbl2_u8(hi, vget_high_u8(h))));
        vst1q_u8(a + b, veorq_u8(vld1q_u8(a + b), r));
    }
#endif
    for (; b < n; b++) a[b] ^= t[s[b]];
}

static int spares_for(int k) {
    if (fec_pct <= 0 || k <= 0) return 0;
    int m = (k * fec_pct + 99) / 100;
    return m < 1 ? 1 : m > FEC_MAX_M ? FEC_MAX_M : m;
}

static uint16_t csum_add(uint32_t sum, const uint8_t *p, size_t n) {
    for (size_t i = 0; i + 1 < n; i += 2) sum += (uint32_t)(p[i] << 8 | p[i + 1]);
    if (n & 1) sum += (uint32_t)(p[n - 1] << 8);
    while (sum >> 16) sum = (sum & 0xFFFF) + (sum >> 16);
    return (uint16_t)sum;
}

/* One spare: UDP from the video's own source port when the raw socket works, else plain UDP. */
static void fec_send(fec_flow *f, const uint8_t *body, size_t n) {
    uint8_t pkt[8 + 12 + FEC_SYM];
    size_t len = 8 + n;
    pkt[0] = f->sport >> 8; pkt[1] = f->sport & 0xff; pkt[2] = f->dport >> 8; pkt[3] = f->dport & 0xff;
    pkt[4] = (uint8_t)(len >> 8); pkt[5] = (uint8_t)len; pkt[6] = 0; pkt[7] = 0;
    memcpy(pkt + 8, body, n);
    uint8_t pseudo[40];
    int alen = f->v6 ? 16 : 4;
    memcpy(pseudo, f->src, alen);
    memcpy(pseudo + alen, f->dst, alen);
    uint32_t sum = csum_add(0, pseudo, 2 * alen) + 17 + (uint32_t)len;
    uint16_t c = (uint16_t)~csum_add(sum, pkt, len);
    if (!c) c = 0xFFFF;
    pkt[6] = c >> 8; pkt[7] = c & 0xff;
    int sent_ok = 0;
    if (f->v6) {
        struct sockaddr_in6 a = {0};
        a.sin6_family = AF_INET6;
        memcpy(&a.sin6_addr, f->dst, 16);
        if (raw6 >= 0 && sendto(raw6, pkt, len, 0, (struct sockaddr *)&a, sizeof a) == (ssize_t)len) sent_ok = 1;
        a.sin6_port = htons(f->dport);
        if (!sent_ok && plain6 >= 0) sendto(plain6, body, n, 0, (struct sockaddr *)&a, sizeof a);
    } else {
        struct sockaddr_in a = {0};
        a.sin_family = AF_INET;
        memcpy(&a.sin_addr, f->dst, 4);
        if (raw4 >= 0 && sendto(raw4, pkt, len, 0, (struct sockaddr *)&a, sizeof a) == (ssize_t)len) sent_ok = 1;
        a.sin_port = htons(f->dport);
        if (!sent_ok && plain4 >= 0) sendto(plain4, body, n, 0, (struct sockaddr *)&a, sizeof a);
    }
    fec_raw_ok = sent_ok;
    fec_spares++;
}

static void fec_close(fec_flow *f) {
    if (!f->open) return;
    f->open = 0;
    int m = spares_for(f->k);
    if (m > f->rows) m = f->rows;
    size_t l = (size_t)f->maxlen + 2;
    uint8_t body[12 + FEC_SYM];
    for (int j = 0; j < m; j++) {
        body[0] = 'U'; body[1] = 'F'; body[2] = 1; body[3] = (uint8_t)j;
        body[4] = f->first >> 8; body[5] = f->first & 0xff; body[6] = (uint8_t)f->k; body[7] = (uint8_t)m;
        body[8] = f->ssrc >> 24; body[9] = (f->ssrc >> 16) & 0xff; body[10] = (f->ssrc >> 8) & 0xff;
        body[11] = f->ssrc & 0xff;
        memcpy(body + 12, f->acc[j], l);
        fec_send(f, body, 12 + l);
    }
}

/* One RTP packet on its way to the station: into its flow's group; the group's spares after its last packet. */
static void fec_packet(int v6, const uint8_t *src, const uint8_t *dst, uint16_t sport, uint16_t dport,
                       const uint8_t *rtp, int n, int64_t now) {
    if (n < 12 || n > FEC_SYM - 2 || (rtp[0] & 0xC0) != 0x80 || (rtp[1] & 0x7F) < 96) return;
    /* The microphone's Opus (type 98) rides the video's port: no spares for it (the station takes it apart). */
    if ((rtp[1] & 0x7F) == AUDIO_PT || (rtp[1] & 0x7F) == THERMAL_PT) return;
    int alen = v6 ? 16 : 4;
    uint16_t seq = (uint16_t)(rtp[2] << 8 | rtp[3]);
    uint32_t ts = (uint32_t)rtp[4] << 24 | rtp[5] << 16 | rtp[6] << 8 | rtp[7];
    uint32_t ssrc = (uint32_t)rtp[8] << 24 | rtp[9] << 16 | rtp[10] << 8 | rtp[11];
    fec_flow *f = NULL, *spare = &flows[0];
    for (int i = 0; i < FEC_FLOWS; i++) {
        fec_flow *g = &flows[i];
        if (g->used && g->v6 == v6 && g->ssrc == ssrc && g->dport == dport && !memcmp(g->dst, dst, alen)) { f = g; break; }
        if (!g->used || g->last_ms < spare->last_ms) spare = g;
    }
    if (!f) {
        f = spare;
        fec_close(f);
        memset(f, 0, sizeof *f - sizeof f->acc);
        f->used = 1; f->v6 = v6; f->ssrc = ssrc; f->dport = dport;
        memcpy(f->dst, dst, alen);
    }
    memcpy(f->src, src, alen);
    f->sport = sport;
    f->last_ms = now;
    fec_data++;
    if (f->open && (ts != f->ts || seq != f->next || f->k >= FEC_MAX_K)) fec_close(f);
    if (!f->open) {
        f->open = 1; f->k = 0; f->maxlen = 0; f->first = seq; f->ts = ts;
        f->rows = spares_for(FEC_MAX_K);
        for (int j = 0; j < f->rows; j++) memset(f->acc[j], 0, FEC_SYM);
    }
    uint8_t lenb[2] = {(uint8_t)(n >> 8), (uint8_t)n};
    for (int j = 0; j < f->rows; j++) {
        uint8_t c = coef(j, f->k);
        const uint8_t *t = gf_mul[c];
        uint8_t *a = f->acc[j];
        a[0] ^= t[lenb[0]]; a[1] ^= t[lenb[1]];
        gf_add(a + 2, rtp, n, c);
    }
    if (n > f->maxlen) f->maxlen = n;
    f->k++;
    f->next = (uint16_t)(seq + 1);
    if (rtp[1] & 0x80) fec_close(f);  /* the marker: the frame's last packet */
}

static void fec_tick(int64_t now) {
    for (int i = 0; i < FEC_FLOWS; i++)
        if (flows[i].open && now - flows[i].last_ms >= FEC_GROUP_MS) fec_close(&flows[i]);
}

static int fec_flows_live(int64_t now) {
    int n = 0;
    for (int i = 0; i < FEC_FLOWS; i++) n += flows[i].used && now - flows[i].last_ms < 2000;
    return n;
}

/* Only outgoing UDP that looks like RTP video (version 2, a dynamic payload type), never ZeroTier's own. While no
 * spares are wanted the video is only counted (watch=1): the kernel then keeps just the packet's headers
 * (WATCH_HEAD bytes, the lengths are in the IP header) and the agent takes them in batches every tick instead of
 * waking for every packet. With spares the whole packet, read at once. */
#define WATCH_HEAD 128
#define WATCH_FULL 2048
static int watch_full = -1;  /* what the filter on fec_sock keeps now: 1 whole packets, 0 headers only */

static int fec_filter(int s, int full) {
    static struct sock_filter code[] = {
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, SKF_AD_OFF + SKF_AD_PKTTYPE),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, PACKET_OUTGOING, 0, 31),
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, SKF_AD_OFF + SKF_AD_PROTOCOL),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, ETH_P_IP, 1, 0),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, ETH_P_IPV6, 15, 28),
        /* IPv4 (4) */
        BPF_STMT(BPF_LD | BPF_B | BPF_ABS, 9),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, 17, 0, 26),
        BPF_STMT(BPF_LD | BPF_H | BPF_ABS, 6),
        BPF_JUMP(BPF_JMP | BPF_JSET | BPF_K, 0x1FFF, 24, 0),
        BPF_STMT(BPF_LDX | BPF_B | BPF_MSH, 0),
        BPF_STMT(BPF_LD | BPF_H | BPF_IND, 0),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, ZT_PORT, 21, 0),
        BPF_STMT(BPF_LD | BPF_H | BPF_IND, 2),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, ZT_PORT, 19, 0),
        BPF_STMT(BPF_LD | BPF_B | BPF_IND, 8),
        BPF_STMT(BPF_ALU | BPF_AND | BPF_K, 0xC0),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, 0x80, 0, 16),
        BPF_STMT(BPF_LD | BPF_B | BPF_IND, 9),
        BPF_STMT(BPF_ALU | BPF_AND | BPF_K, 0x7F),
        BPF_JUMP(BPF_JMP | BPF_JGE | BPF_K, 96, 12, 13),
        /* IPv6 (20) */
        BPF_STMT(BPF_LD | BPF_B | BPF_ABS, 6),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, 17, 0, 11),
        BPF_STMT(BPF_LD | BPF_H | BPF_ABS, 40),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, ZT_PORT, 9, 0),
        BPF_STMT(BPF_LD | BPF_H | BPF_ABS, 42),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, ZT_PORT, 7, 0),
        BPF_STMT(BPF_LD | BPF_B | BPF_ABS, 48),
        BPF_STMT(BPF_ALU | BPF_AND | BPF_K, 0xC0),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, 0x80, 0, 4),
        BPF_STMT(BPF_LD | BPF_B | BPF_ABS, 49),
        BPF_STMT(BPF_ALU | BPF_AND | BPF_K, 0x7F),
        BPF_JUMP(BPF_JMP | BPF_JGE | BPF_K, 96, 0, 1),
        BPF_STMT(BPF_RET | BPF_K, WATCH_FULL), /* 32: accept (how many bytes: set below) */
        BPF_STMT(BPF_RET | BPF_K, 0),          /* 33: drop */
    };
    code[32].k = full ? WATCH_FULL : WATCH_HEAD;
    struct sock_fprog prog = {sizeof code / sizeof code[0], code};
    return setsockopt(s, SOL_SOCKET, SO_ATTACH_FILTER, &prog, sizeof prog);
}

static int fec_open_watch(int full) {
    int s = socket(AF_PACKET, SOCK_DGRAM | SOCK_NONBLOCK, htons(ETH_P_ALL));
    if (s < 0) return -1;
    if (fec_filter(s, full) < 0) { close(s); return -1; }
    /* Room for a tick of video while it is only counted (a packet's memory counts whole, even cut to its headers). */
    int room = 1 << 19;
    if (setsockopt(s, SOL_SOCKET, SO_RCVBUFFORCE, &room, sizeof room) < 0)
        setsockopt(s, SOL_SOCKET, SO_RCVBUF, &room, sizeof room);
    watch_full = full;
    return s;
}

static void fec_open_senders(void) {
    if (raw4 < 0) raw4 = socket(AF_INET, SOCK_RAW, IPPROTO_UDP);
    if (raw6 < 0) raw6 = socket(AF_INET6, SOCK_RAW, IPPROTO_UDP);
    if (plain4 < 0) plain4 = socket(AF_INET, SOCK_DGRAM, 0);
    if (plain6 < 0) plain6 = socket(AF_INET6, SOCK_DGRAM, 0);
}

/* The station's percent: the watch opens when spares are wanted and closes (no cost at all) at 0. */
static void fec_set(int pct) {
    if (pct < 0) pct = 0;
    if (pct > 50) pct = 50;
    if (pct == fec_pct && (pct == 0) == (fec_sock < 0)) return;
    for (int i = 0; i < FEC_FLOWS; i++) fec_close(&flows[i]);
    fec_pct = pct;
    if (fec_test_port) return;  /* tests: the test socket stays open */
    if (pct > 0 && fec_sock < 0) {
        fec_sock = fec_open_watch(1);
        fec_open_senders();
    } else if (pct == 0 && fec_sock >= 0 && !watch_always) {
        close(fec_sock);
        fec_sock = -1;
    } else if (fec_sock >= 0 && watch_full != (pct > 0)) {
        if (pct > 0) fec_open_senders();
        if (fec_filter(fec_sock, pct > 0) == 0) watch_full = pct > 0;
    }
}

/* The UDP payload's length from the IP header (the kernel may have kept only the headers): -1 not IPv4/6 UDP. */
static int udp_payload(const uint8_t *b, int n, int v6) {
    if (!v6) {
        if (n < 28 || (b[0] >> 4) != 4 || b[9] != 17) return -1;
        int ihl = (b[0] & 0x0F) * 4, total = b[2] << 8 | b[3];
        return n < ihl + 8 || total < ihl + 8 ? -1 : total - ihl - 8;
    }
    if (n < 48 || (b[0] >> 4) != 6 || b[6] != 17) return -1;
    int plen = b[4] << 8 | b[5];
    return plen < 8 ? -1 : plen - 8;
}

/* Only counting (no spares wanted): everything the socket holds, in batches, headers only. Called every tick. */
static void watch_drain(void) {
    enum { BATCH = 32 };
    static uint8_t head[BATCH][WATCH_HEAD];
    struct iovec iov[BATCH];
    struct mmsghdr m[BATCH];
    struct sockaddr_ll from[BATCH];
    for (int round = 0; round < 64; round++) {
        memset(m, 0, sizeof m);
        for (int i = 0; i < BATCH; i++) {
            iov[i].iov_base = head[i];
            iov[i].iov_len = WATCH_HEAD;
            m[i].msg_hdr.msg_iov = &iov[i];
            m[i].msg_hdr.msg_iovlen = 1;
            if (!fec_test_port) {
                m[i].msg_hdr.msg_name = &from[i];
                m[i].msg_hdr.msg_namelen = sizeof from[i];
            }
        }
        /* MSG_TRUNC: a plain UDP socket (tests) says the whole length even when only the start fits. */
        int got = recvmmsg(fec_sock, m, BATCH, MSG_DONTWAIT | MSG_TRUNC, NULL);
        if (got <= 0) return;
        for (int i = 0; i < got; i++) {
            int n = (int)m[i].msg_len;
            if (fec_test_port) { count_video(head[i], n); continue; }
            if (from[i].sll_pkttype != PACKET_OUTGOING) continue;
            int v6 = ntohs(from[i].sll_protocol) == ETH_P_IPV6;
            if (!v6 && ntohs(from[i].sll_protocol) != ETH_P_IP) continue;
            int len = udp_payload(head[i], n < WATCH_HEAD ? n : WATCH_HEAD, v6);
            /* past the IP header (IPv6: 40 bytes, no extensions, as the filter reads it) and UDP's 8 bytes */
            if (len >= 0) count_video(head[i] + (v6 ? 40 : (head[i][0] & 0x0F) * 4) + 8, len);
        }
        if (got < BATCH) return;
    }
}

/* At most FEC_BURST packets a wake: the loop turns back to the channels and the flight controller's data at once. */
#define FEC_BURST 16
static void fec_read(int64_t now) {
    uint8_t b[2048];
    for (int burst = 0; burst < FEC_BURST; burst++) {
        if (fec_test_port) {
            int n = (int)recv(fec_sock, b, sizeof b, MSG_DONTWAIT);
            if (n <= 0) return;
            count_video(b, n);
            if (!fec_pct) continue;
            uint8_t src[16] = {127, 0, 0, 1}, dst[16] = {0};
            inet_pton(AF_INET, fec_to_host, dst);
            fec_packet(0, src, dst, (uint16_t)fec_test_port, (uint16_t)fec_to_port, b, n, now);
            continue;
        }
        struct sockaddr_ll from;
        socklen_t fl = sizeof from;
        int n = (int)recvfrom(fec_sock, b, sizeof b, MSG_DONTWAIT, (struct sockaddr *)&from, &fl);
        if (n <= 0) return;
        if (from.sll_pkttype != PACKET_OUTGOING) continue;
        int v6 = ntohs(from.sll_protocol) == ETH_P_IPV6;
        if (!v6 && ntohs(from.sll_protocol) != ETH_P_IP) continue;
        int len = udp_payload(b, n, v6);
        if (len < 0) continue;
        int ihl = v6 ? 40 : (b[0] & 0x0F) * 4;
        count_video(b + ihl + 8, len);
        /* Kept before the spares were wanted (headers only): counted, never protected. */
        if (!fec_pct || n < ihl + 8 + len) continue;
        const uint8_t *u = b + ihl;
        fec_packet(v6, v6 ? b + 8 : b + 12, v6 ? b + 24 : b + 16, (uint16_t)(u[0] << 8 | u[1]),
                   (uint16_t)(u[2] << 8 | u[3]), u + 8, len, now);
    }
}

static int fec_start(void) {
    gf_init();
    if (fec_test_port) {
        struct sockaddr_in a = {0};
        a.sin_family = AF_INET;
        a.sin_port = htons((uint16_t)fec_test_port);
        a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
        fec_sock = socket(AF_INET, SOCK_DGRAM, 0);
        if (fec_sock < 0 || bind(fec_sock, (struct sockaddr *)&a, sizeof a) < 0) return -1;
        plain4 = socket(AF_INET, SOCK_DGRAM, 0);
        return 0;
    }
    int pct = fec_pct;
    fec_pct = -1;
    fec_set(pct);
    if (watch_always && fec_sock < 0) fec_sock = fec_open_watch(0);
    return 0;
}

/* ---- the flight controller's data for the station (protocol v5) ---------------------------------------- */
static int fc_fd = -1;                /* the port (also used for the channels with control=1) */
static uint8_t fc_buf[FC_CHUNK];
static int fc_len = 0;
static int64_t fc_first_ms = 0, fc_next_ms = 0;
static uint32_t fc_seq = 0, fc_bytes = 0, fc_packets = 0, fc_asks = 0, fc_refused = 0;
static int64_t fc_ask_window_ms = 0;
static int fc_ask_in_window = 0;

/* MSP v1 commands that only READ the flight controller's state (Betaflight/INAV/MultiWii numbering): nothing else is
 * ever asked. 1 API_VERSION, 2 FC_VARIANT, 3 FC_VERSION, 4 BOARD_INFO, 5 BUILD_INFO, 10 NAME, 32 BATTERY_CONFIG, 101 STATUS, 102 RAW_IMU,
 * 103 SERVO, 104 MOTOR, 105 RC, 106 RAW_GPS, 107 COMP_GPS, 108 ATTITUDE, 109 ALTITUDE, 110 ANALOG, 111 RC_TUNING,
 * 75 FAILSAFE_CONFIG (what it does without a signal), 130 BATTERY_STATE, 134 ESC_SENSOR_DATA, 150 STATUS_EX. */
static const uint8_t MSP_READS[] = {1, 2, 3, 4, 5, 10, 32, 34, 101, 102, 103, 104, 105, 106, 107, 108, 109, 110, 111, 130, 134, 150, 75};

static int msp_read_ok(int cmd) {
    for (size_t i = 0; i < sizeof MSP_READS; i++)
        if (MSP_READS[i] == cmd) return 1;
    return 0;
}

/* This slot asked for the data lately (its last status request said so, ≤ FC_IDLE_MS ago). */
static int fc_slot_wants(int i, int64_t now) {
    return slots[i].used && slots[i].fc_want && slots[i].fc_tolen && now - slots[i].fc_want_ms <= FC_IDLE_MS;
}

static void fc_flush(int sock) {
    if (!fc_len) return;
    /* Data (little endian): "UH" version 0x84 seq(u32, own count of these pieces) len(u16) then len bytes, then the
     * tag. The same piece (one number) to every station that asks — the pilot and the group's readers — each tagged
     * with that station's own key. */
    uint8_t r[10 + FC_CHUNK + MAC_LEN], tag[32];
    int64_t now = now_ms();
    int counted = 0;
    for (int i = 0; i < SLOT_MAX; i++) {
        if (!fc_slot_wants(i, now)) continue;
        if (!counted) {
            r[0] = 'U'; r[1] = 'H'; r[2] = VERSION; r[3] = 0x84;
            fc_seq++;
            memcpy(r + 4, &fc_seq, 4);
            r[8] = (uint8_t)(fc_len & 0xff); r[9] = (uint8_t)(fc_len >> 8);
            memcpy(r + 10, fc_buf, (size_t)fc_len);
            counted = 1;
            fc_packets++;
        }
        hmac_sha256k(slots[i].key, r, 10 + (size_t)fc_len, tag);
        memcpy(r + 10 + fc_len, tag, MAC_LEN);
        sendto(sock, r, 10 + (size_t)fc_len + MAC_LEN, 0, (struct sockaddr *)&slots[i].fc_to, slots[i].fc_tolen);
    }
    fc_len = 0;
}

static int fc_reading(int64_t now) {
    if (!port[0]) return 0;
    for (int i = 0; i < SLOT_MAX; i++)
        if (fc_slot_wants(i, now)) return 1;
    return 0;
}

/* A status request's wish for the flight controller's data (bit 0 of its second value), for the station that sent it. */
static void fc_wish(struct slot *sl, const uint8_t *b, int count, struct sockaddr_storage *from, socklen_t fromlen,
                    int64_t now) {
    int was = fc_reading(now);
    sl->fc_want = count >= 2 && (b[11] & 1);
    sl->fc_want_ms = now;
    if (sl->fc_want) { memcpy(&sl->fc_to, from, sizeof sl->fc_to); sl->fc_tolen = fromlen; }
    if (fc_reading(now) && !was && fc_fd >= 0) tcflush(fc_fd, TCIFLUSH);  /* only what comes from now on */
}

/* The port is read on a clock, every FC_FLUSH_MS, everything it gathered in one read, and sent as one piece (a byte
 * waits at most FC_FLUSH_MS, as before). Woken by the port for every byte instead, the agent spent most of its time in
 * the kernel (real SSC30KQ 2026-12-09: Betaflight's OSD at 3.3 KB/s, the agent 11 % of the CPU). */
static int fc_watch(int64_t now) {
    return fc_reading(now) && fc_fd >= 0 && !fc_speed_bad;
}

/* Opens the port while the station asks for the data (or for the channels); lets it go when neither is wanted. */
static void fc_keep(int sock, int64_t now) {
    int want = fc_reading(now);
    if (want && fc_fd < 0) {
        fc_fd = open_port();
        if (fc_fd >= 0) tcflush(fc_fd, TCIFLUSH);  /* old bytes in the kernel's buffer: not news */
    }
    /* Not wanted: the data stop going out, but the port stays OPEN (each open sets the line up again in the camera's
     * UART driver; real camera 2026-12-08). Closed only when reading it fails. */
    if (!want) fc_flush(sock);
}

static void fc_read(int sock, int64_t now) {
    if (fc_fd < 0 || fc_speed_bad) return;
    for (;;) {
        size_t room = (size_t)(FC_CHUNK - fc_len);
        ssize_t n = read(fc_fd, fc_buf + fc_len, room);
        if (n < 0 && (errno == EAGAIN || errno == EINTR)) break;
        if (n <= 0) { close(fc_fd); fc_fd = -1; break; }  /* gone (or hung up): opened again when wanted */
        if (!fc_len) fc_first_ms = now;
        armed_feed(fc_buf + fc_len, (int)n, now);
        fc_len += (int)n;
        fc_bytes += (uint32_t)n;
        if ((size_t)n < room) break;  /* a tty gives all it has at once: no second read just to hear «nothing» */
        fc_flush(sock);               /* a full piece: out, and read on */
    }
}

/* ArduPilot parameters the station READS (audit 2.1.37 Є: ARM switch, rudder arming, battery limits): id
 * MAV_PARAM_BASE + the index here (= fc_switches.MAV_PARAM_NAMES, same order). Only PARAM_REQUEST_READ by one of these
 * names is ever written; nothing sets a parameter. */
#define MAV_PARAM_BASE 0x100
static const char *const MAV_PARAMS[] = {
    "FLTMODE_CH", "ARMING_RUDDER", "RCMAP_YAW", "BATT_LOW_VOLT", "BATT_LOW_MAH", "BATT_CAPACITY",
    "RC1_OPTION", "RC2_OPTION", "RC3_OPTION", "RC4_OPTION", "RC5_OPTION", "RC6_OPTION", "RC7_OPTION", "RC8_OPTION",
    "RC9_OPTION", "RC10_OPTION", "RC11_OPTION", "RC12_OPTION", "RC13_OPTION", "RC14_OPTION", "RC15_OPTION", "RC16_OPTION",
    "RC1_REVERSED", "RC2_REVERSED", "RC3_REVERSED", "RC4_REVERSED", "RC5_REVERSED", "RC6_REVERSED", "RC7_REVERSED",
    "RC8_REVERSED", "RC9_REVERSED", "RC10_REVERSED", "RC11_REVERSED", "RC12_REVERSED", "RC13_REVERSED",
    "RC14_REVERSED", "RC15_REVERSED", "RC16_REVERSED",
    "FS_THR_ENABLE", "THR_FAILSAFE", "FS_LONG_ACTN", "FS_ACTION", "Q_ENABLE",
    "MODE_CH", "TUNE", "TUNE_CHAN", "ICE_START_CHAN"};  /* new ones only at the end: an index means the same to every station */
#define MAV_PARAMS_N ((int)(sizeof MAV_PARAMS / sizeof MAV_PARAMS[0]))

/* MAVLink 2 PARAM_REQUEST_READ (20) for one of MAV_PARAMS: param_index −1 (by name), target 0/0 (any system: the
 * flight controller answers whatever its SYSID_THISMAV). Out: the frame's length. */
static int mav_param_frame(uint8_t *buf, int which) {
    uint8_t p[20];
    memset(p, 0, sizeof p);
    p[0] = 0xFF; p[1] = 0xFF;  /* int16 −1 */
    size_t nl = strlen(MAV_PARAMS[which]);
    memcpy(p + 4, MAV_PARAMS[which], nl < 16 ? nl : 16);
    int len = 20;
    while (len > 1 && p[len - 1] == 0) len--;
    buf[0] = 0xFD; buf[1] = (uint8_t)len; buf[2] = 0; buf[3] = 0; buf[4] = mav_seq++;
    buf[5] = 255; buf[6] = 190;  /* a ground station */
    buf[7] = 20; buf[8] = 0; buf[9] = 0;
    memcpy(buf + 10, p, (size_t)len);
    uint16_t crc = 0xFFFF;
    for (int i = 1; i < 10 + len; i++) crc_acc(buf[i], &crc);
    crc_acc(214, &crc);  /* CRC_EXTRA of PARAM_REQUEST_READ */
    buf[10 + len] = crc & 0xff; buf[11 + len] = crc >> 8;
    return 12 + len;
}

/* The line's own time: until when what this agent wrote is still going out at the port's speed (0 = speed unknown).
 * Kept here because not every UART driver tells its queue's length. */
static int64_t rc_line_us = 0;

static void rc_line_took(int bytes) {
    if (rc_baud <= 0 || bytes <= 0) return;
    int64_t now = now_us();
    if (rc_line_us < now) rc_line_us = now;
    rc_line_us += (int64_t)bytes * 10 * 1000000 / rc_baud;
}

/* An ArduPilot whose telemetry rates are 0 (SRn_*) sends nothing but heartbeats: no battery, height or GPS. Each message
 * of mav_streams that did not come for MAV_MISS_MS while its heartbeats do is asked for with COMMAND_LONG (76)
 * MAV_CMD_SET_MESSAGE_INTERVAL (511): for this port only and until the controller is switched off; no parameter is
 * written (REQUEST_DATA_STREAM may save the rates). What comes already, at its own rate or the one a pilot's ground
 * station set, is never touched. One question (44 bytes) a second and never while the line still carries a frame: the
 * channels may share it. Only with one vehicle on the port: the controller may pass on another aircraft's heartbeats from
 * its telemetry radio, and nothing is ever written to a foreign one. MAV_ASKS times without an answer (an old version): no more, until the port is read anew. */
#define MAV_MISS_MS 5000
#define MAV_ASK_EVERY_MS 1000
#define MAV_ASK_AGAIN_MS 10000
#define MAV_ASKS 3

static void mav_streams_tick(int64_t now) {
    static int64_t since = -1, asked_ms = 0;
    if (!mavlink || !fc_watch(now) || !mav_ardupilot || mav_others || armed_now(now) < 0) { since = -1; return; }
    if (since < 0) {
        since = now;
        for (int i = 0; i < MAV_STREAMS_N; i++) mav_streams[i].asked = 0;
    }
    if (now - asked_ms < MAV_ASK_EVERY_MS || (!strcmp(rc_path, port) && now_us() < rc_line_us)) return;
    for (int i = 0; i < MAV_STREAMS_N; i++) {
        int64_t from = mav_streams[i].seen_ms > since ? mav_streams[i].seen_ms : since;
        if (now - from < MAV_MISS_MS || mav_streams[i].asked >= MAV_ASKS ||
            (mav_streams[i].asked && now - mav_streams[i].asked_ms < MAV_ASK_AGAIN_MS)) continue;
        int every = baud < 57600 ? 1000 : mav_streams[i].every_ms;
        float what[2] = {(float)mav_streams[i].id, (float)every * 1000.0f};
        uint8_t f[12 + 32] = {0xFD, 32, 0, 0, mav_seq++, 255, 190, 76, 0, 0};  /* from a ground station */
        memcpy(f + 10, what, sizeof what);
        f[10 + 28] = 511 & 0xff; f[10 + 29] = 511 >> 8;
        f[10 + 30] = (uint8_t)arm_sys; f[10 + 31] = (uint8_t)arm_comp;
        uint16_t crc = 0xFFFF;
        for (int k = 1; k < 10 + 32; k++) crc_acc(f[k], &crc);
        crc_acc(152, &crc);  /* CRC_EXTRA of COMMAND_LONG */
        f[42] = crc & 0xff; f[43] = crc >> 8;
        asked_ms = mav_streams[i].asked_ms = now;
        mav_streams[i].asked++;
        if (write(fc_fd, f, sizeof f) == (ssize_t)sizeof f && !strcmp(rc_path, port)) rc_line_took((int)sizeof f);
        return;
    }
}

/* The station's MSP questions: each id checked against the read-only list; the frame is built here, no payload. On a
 * MAVLink port: only the parameter reads above. */
static void fc_ask(const uint8_t *values, int count, int64_t now) {
    if (now - fc_ask_window_ms >= 1000) { fc_ask_window_ms = now; fc_ask_in_window = 0; }
    for (int i = 0; i < count && i < FC_ASK_MAX; i++) {
        int cmd = values[2 * i] | values[2 * i + 1] << 8;
        if (crsf || !port[0] || fc_fd < 0 || !fc_reading(now) || fc_speed_bad || fc_ask_in_window >= FC_ASK_PER_S ||
            (mavlink ? cmd < MAV_PARAM_BASE || cmd >= MAV_PARAM_BASE + MAV_PARAMS_N : !msp_read_ok(cmd))) {
            fc_refused++;
            continue;
        }
        if (mavlink) {
            uint8_t f[32];
            int n = mav_param_frame(f, cmd - MAV_PARAM_BASE);
            if (write(fc_fd, f, (size_t)n) == (ssize_t)n) {
                fc_asks++;
                if (!strcmp(rc_path, port)) rc_line_took(n);
            } else fc_refused++;
            fc_ask_in_window++;
            continue;
        }
        uint8_t f[6] = {'$', 'M', '<', 0, (uint8_t)cmd, (uint8_t)cmd};
        if (write(fc_fd, f, sizeof f) == (ssize_t)sizeof f) {
            fc_asks++;
            if (!strcmp(rc_path, port)) rc_line_took((int)sizeof f);
        } else fc_refused++;
        fc_ask_in_window++;
    }
}

/* ---- the port the channels go to ------------------------------------------------------------------------------
 * The flight controller's own port (MSP / MAVLink, or a CRSF-only one), or its receiver input (CRSF) the camera's boot
 * scan found beside the telemetry port: the scan set its speed and holds it open; here it is only checked, never set
 * (a UART driver may note the rate it reached: within 3 %). Opened once, kept open; what the flight controller sends
 * back on it (CRSF telemetry) is read and dropped, so the kernel's buffer never fills. */
static int sc_get_speed(int fd);
static int rc_fd = -1;  /* a port of its own; on the flight controller's own port the channels use fc_fd */
static int rc_speed_bad = 0, rc_open_failed = 0, rc_line_bad = 0;
static int64_t rc_checked_ms = 0;

static int rc_same(void) { return !strcmp(rc_path, port); }

static int speed_ok(int fd, int want) {
    int got = sc_get_speed(fd);
    if (got <= 0 || want <= 0) return 1;  /* unknown (a file in the tests): taken as right */
    return (got > want ? got - want : want - got) * 100 <= want * 3;
}

static int rc_speed_ok(int fd) { return speed_ok(fd, rc_baud); }

static int rc_open(int64_t now) {
    if (rc_same()) {
        if (fc_fd < 0) fc_fd = open_port();
        rc_open_failed = fc_fd < 0;
        if (fc_fd >= 0 && (rc_checked_ms == 0 || now - rc_checked_ms >= 1000)) {
            rc_speed_bad = fc_speed_bad || !rc_speed_ok(fc_fd);
            rc_checked_ms = now;
        }
        return fc_fd;
    }
    if (rc_fd < 0) {
        rc_fd = open(rc_path, O_RDWR | O_NOCTTY | O_NONBLOCK);
        rc_open_failed = rc_fd < 0;
        if (rc_fd < 0) return -1;
        /* The raw mode only when the scan left it otherwise (never on a port the scan holds): every tcsetattr
         * reprograms the camera's UART. */
        rc_line_bad = make_raw(rc_fd, rc_path) < 0;
        rc_checked_ms = 0;
    }
    if (rc_checked_ms == 0 || now - rc_checked_ms >= 1000) {  /* an ioctl only: the UART is not touched */
        rc_speed_bad = rc_line_bad || !rc_speed_ok(rc_fd);
        rc_checked_ms = now;
    }
    return rc_fd;
}

static void rc_close(void) {
    if (rc_same()) {
        if (fc_fd >= 0) close(fc_fd);
        fc_fd = -1;
    } else if (rc_fd >= 0) {
        close(rc_fd);
        rc_fd = -1;
    }
    rc_checked_ms = 0;
}

static void rc_drain(void) {
    if (rc_fd < 0) return;
    uint8_t junk[256];
    for (int i = 0; i < 8; i++) {
        ssize_t n = read(rc_fd, junk, sizeof junk);
        if (n < (ssize_t)sizeof junk) break;
    }
}

static int rc_write(int fd, const uint16_t *c, int n) {
    if (rc_proto == RC_CRSF) return write_crsf(fd, c, n);
    if (rc_proto == RC_MAVLINK) return write_mavlink(fd, c, n);
    return write_msp(fd, c, n);
}

/* A port slower than 50 frames a second (audit 2.1.48, F6: at 9600 the ARM the pilot had lowered went on for 8 s, the
 * frames for 7 s after the link was gone). A frame is written only when at most one is still on its way: the
 * flight controller gets fewer frames, each of them the newest. A driver whose queue does not move for RC_STUCK_MS is emptied
 * and written again: the channels never stop for good because of a wrong count. */
#define RC_STUCK_MS 1000
static int rc_frame_len = 0;        /* the last frame's length */
static int rc_went = 0;             /* channels went out since the last stop */
static int64_t rc_waits_ms = 0;     /* since when the driver's queue has been too long (0 = it is not) */

static int rc_queue(int fd) {
    int waiting = 0;
    return ioctl(fd, TIOCOUTQ, &waiting) == 0 && waiting > 0 ? waiting : 0;
}

static int rc_line_free(int fd, int64_t now) {
    if (rc_frame_len > 0 && rc_queue(fd) > 2 * rc_frame_len) {
        if (!rc_waits_ms) rc_waits_ms = now;
        if (now - rc_waits_ms < RC_STUCK_MS) return 0;
        tcflush(fd, TCOFLUSH);
        rc_line_us = 0;
    }
    rc_waits_ms = 0;
    return rc_baud <= 0 || rc_line_us - now_us() <= (int64_t)rc_frame_len * 10 * 1000000 / rc_baud;
}

/* The channels stop (the controls off, the failsafe's end): what still waits in the queue does not go out. A port whose
 * queue is empty (every usual speed) is not touched. */
static void rc_stopped(void) {
    int fd = rc_same() ? fc_fd : rc_fd;
    rc_went = 0;
    rc_waits_ms = 0;
    if (fd >= 0 && rc_queue(fd) > 0) tcflush(fd, TCOFLUSH);
}

/* A failsafe that began stays until new channels come: the hold that ended never comes back, whatever the hold time
 * becomes later (a longer one asked in the next status request, another pilot's). Sticks that old would go to the
 * flight controller again as if they were fresh.
 * The hold is the time of the pilot whose channels these are. A pilot change: the former pilot's sticks live on until
 * the new pilot's first channels, for the former pilot's own hold (hold_cap_ms), whatever time the new one brings: a longer
 * one does not prolong them, a shorter one does not cut them off in the moment of the change. From the new pilot's
 * first channels its own time counts, said in its claim (pilot_to). The giver of the kept sticks the pilot again, still
 * without new ones: a shorter time it says now is theirs too (held_own), a longer one never. */
static int64_t failed_frame_ms = -1; /* last_frame_ms of the channels whose time ended */
static int hold_cap_ms = -1;         /* >= 0: the hold of the pilot whose channels these are (hold_ms is the new one's already) */
static char held_id[SLOT_ID + 1] = ""; /* …and that pilot */

static int state_at(int64_t now) {
    if (last_frame_ms < 0) return ST_IDLE;
    if (last_frame_ms == failed_frame_ms) return ST_FAILSAFE;
    int64_t age = now - last_frame_ms;
    if (age <= timeout_ms) return ST_ACTIVE;
    int hold = hold_cap_ms >= 0 ? hold_cap_ms : hold_ms;
    if (failsafe == FS_HOLD && age <= timeout_ms + hold) return ST_HOLD;
    failed_frame_ms = last_frame_ms;
    return ST_FAILSAFE;
}

static void held_own(void) {
    if (hold_cap_ms > hold_ms && held_id[0] && !strcmp(held_id, slots[pilot].id)) hold_cap_ms = hold_ms;
}

/* ---- video presets and «Авто» on the camera (owner, 2026-12-09, roadmap items 5 and 6) ---------------------------
 * The station's nine presets and the limits of «Авто» are kept here (presets=/etc/uhpresets.conf, survives a
 * reboot); the station sends the table (type 5, text, only when the status answer shows another id) and then only
 * the number of the preset in every status request (2×/s: a lost request changes nothing, the next one says the
 * same). The camera applies the whole preset to its encoder (Waybeam's local API) by itself. «Авто» (number 1) runs
 * here, once a second, on the station's figures of the last second (losses, uneven arrival, ping: only the station
 * sees them), which come in the same status requests; the rules are the station's old ones (video_presets.py
 * AutoRegulator). When no status request came for LINK_OUT_MS (owner «1 А, 2 Б»): «Авто» goes to its lowest bitrate
 * and climbs back the usual way once the figures come again; a preset chosen by hand is lowered the same way and
 * comes back at once. The spares (FEC) take their share out of the preset's bitrate here too (never on top). The
 * picture size never changes in «Авто» (no pause in the video). Table text, one line each:
 *   id=<8 hex>   lim=<minKbps> <maxKbps> <minFps> <maxFps> <maxDelayMs> <reaction 0 slow|1 normal|2 fast>
 *   <key 2…9, 0>=<W>x<H> <fps> <kbps>                                                                          */
#define VP_FIRST 2
#define VP_OWN 11       /* number 11: the pilot's own values (in the status request) */
/* No status request this long = no station. The station asks 2×/s, so a Starlink handover outage of up to 1.5 s
 * (0.2–1.1 s seen on the owner's dish, 2026-12-11) leaves at most ~2 s between two requests heard: not a lost link. */
#define VP_LINK_OUT_MS 2200
#define VP_TABLE_MAX 600
#define VP_KBPS_CAP 12288
#define VP_FPS_HIGH_FROM 4096 /* below: 30 frames look better than 60 (the station's quality bench) */
/* Bitrate and frames go together (owner 2026-12-09, «А»; the station's video_presets.FPS_FOR_KBPS, the same table):
 * below each bitrate at most that many frames — 720p in motion holds 100 kbit/s only at ≤10 frames, ~200 at 15,
 * 30 frames from ~0.4 Mbit/s, 60 from 4. «Авто» never lowers the bitrate without lowering the frames. */
static const int fps_for_kbps_tab[][2] = {{200, 10}, {400, 15}, {VP_FPS_HIGH_FROM, 30}};
/* Below this the encoder may use its highest QP. The SSC30KQ's driver (mhal.ko, CBR) takes QP only in [12, 48]: 51
 * was refused on the real camera («Cbr invalid QP set. u32MaxQp=51 … QP range=[12 48]», «Тести 2.1.2»), the whole RC
 * write with it, and Waybeam kept 51 in waybeam.json. 48 is the top it takes. Above VP_LOW_QP_BELOW the driver's
 * default again (0); the first pass writes either, so a 51 left by an older agent is replaced at once. */
#define VP_LOW_QP_BELOW 512
#define VP_LOW_MAX_QP 48
#define VP_SHARE_MAX 35  /* % of the bitrate the spares take at most */
/* Waybeam's own floor (VENC_BITRATE_MIN_KBPS in include/venc_config.h): any video0.bitrate below it is clamped up
 * to it inside the encoder while /api/v1/get and waybeam.json keep the number asked for (drone test 2026-12-09:
 * preset 0.5 Mbit/s, the camera sent 1.0-1.2). Upstream it is 1000 (VP_ENC_FLOOR_OLD, every image up to v0.2.10);
 * our image from v0.2.11 lowers it (64) and names it in /usr/share/uhyliant/venc-min-kbps; should the encoder
 * still refuse a low rate, our Waybeam runs at 1000 and writes /tmp/uhvenc-floor. The agent asks no less than
 * vp_floor and reports the encoder's real figure. */
#define VP_ENC_FLOOR_OLD 1000
static int vp_floor = VP_ENC_FLOOR_OLD;  /* the presets thread's own */

typedef struct { int ok, w, h, fps, kbps; } vpreset;
static pthread_mutex_t vp_lock = PTHREAD_MUTEX_INITIALIZER;
static char vp_path[128] = "/etc/uhpresets.conf";
static vpreset vp_slots[VP_OWN + 1];
static uint32_t vp_id = 0;
static int lim_max_k = 6144, lim_min_f = 10, lim_max_f = 60, lim_delay = 150, lim_react = 1;
static char vp_text[VP_TABLE_MAX + 1];
static int vp_dirty = 0;              /* a new table to be written to vp_path */
static int vp_sel = 0;                /* 0 nothing, 1 «Авто», 2…10 the keys 2…9 and 0, 11 the pilot's own values */
static int64_t vp_heard_ms = -1;      /* the last status request with the presets block */
static int rep_loss100 = 0, rep_jitter = 0, rep_ping = -1, rep_valid = 0, rep_lost = 0;
static uint32_t rep_count = 0;        /* status requests with the block, ever (a new second of figures) */
/* Numbered figures (audit 2.1.37 Є, «Авто» counter; stations from 2.1.44: flag bit 2, the number in bits 8–15). The
 * station measures one second and sends it with every status request (2×/s, and once more on each other path it
 * probes), while «Авто» here ticks on its own clock: counting requests judged one station second twice or skipped
 * one as the two clocks drifted, so a single bad second could count as two and step the video down, then up again.
 * Now each numbered second is judged exactly once, in order (up to REP_QUEUE kept between two ticks), and a tick with
 * no new second yet only waits. A station without numbers: the old way. */
#define REP_QUEUE 4
typedef struct { int loss100, jitter, ping, lost; } vreport;
static vreport rep_q[REP_QUEUE];
static int rep_q_n = 0, rep_numbered = 0, rep_last_no = -1;

/* A numbered second from a status request (under vp_lock): kept once, however many requests carry it. */
static void vp_report_numbered(int no, int loss100, int jitter, int ping, int lost) {
    if (no == rep_last_no) return;
    rep_last_no = no;
    if (rep_q_n == REP_QUEUE) {  /* ticks stalled: the oldest second goes */
        memmove(rep_q, rep_q + 1, sizeof(vreport) * (REP_QUEUE - 1));
        rep_q_n--;
    }
    rep_q[rep_q_n++] = (vreport){loss100, jitter, ping, lost};
    rep_count++;
}

/* The seconds kept since the last tick into rep_* one at a time (0: none left). */
static int vp_report_next(void) {
    if (!rep_q_n) return 0;
    vreport r = rep_q[0];
    memmove(rep_q, rep_q + 1, sizeof(vreport) * (REP_QUEUE - 1));
    rep_q_n--;
    rep_loss100 = r.loss100; rep_jitter = r.jitter; rep_ping = r.ping; rep_lost = r.lost;
    return 1;
}
/* What the encoder holds (as the agent set or read it), the main video's bitrate before the spares' share; ap_ch: the whole
 * channel's («Авто»'s rate: camera 2's part in it too). */
static int ap_known = 0, ap_w = 0, ap_h = 0, ap_fps = 0, ap_kbps = 0, ap_ch = 0, ap_enc = 0, ap_failed = 0, vp_out = 0;
/* The picture size Waybeam runs with is known (read from it, or set by us). video0.size is NOT one of Waybeam's live
 * keys: every write of it, even of the same size, makes Waybeam start itself again (fork+exec), and a restart can
 * wedge the camera's MI pipeline (vpe/vif/venc in D state → watchdog reset; seen 2026-12-09 on the SSC30KQ, and
 * Waybeam's own CRASH_LOG.md). So the size is written only when it is known AND differs; while unknown (Waybeam
 * still starting, its API not up) the agent reads it first and never writes it blind — that used to loop: size
 * written (restart) → the next write fails during the restart → nothing «known» → size written again. */
static int ap_size_known = 0;
static int ap_qp = -1;  /* video0.max_qp as the agent set it (-1 not yet) */
static int share_pct = 0;
/* «Авто»: its bitrate/frames, the reason of its last step (codes the station turns into words), the trend. */
static int au_on = 0, au_fps = 0, au_bad = 0, au_good = 0, au_reason = 0, au_why = 0, au_trend = 0;
/* Where «Авто» starts and how fast it climbs (2.1.5 on the owner's drone, 2026-12-10: every flight began at 0.1 Mbit/s ·
 * 10 fps and took ~4 minutes to reach 3 Mbit/s). It began from what the encoder held, and the encoder keeps the last
 * rate set: the lowest after a no-station drop (LINK_OUT_MS, e.g. at «Вийти» or a lost link), then ×1.1 every 10 clean
 * seconds. Now it starts at the last rate the link was PROVEN good at (au_good_*, kept in au_good_path), else no lower
 * than the middle of its limits, and climbs quickly while the link stays clean (au_fast): ×2 each clean second up to
 * that proven rate (after a start or a drop), ×1.25 every 2 clean seconds above it; the first bad second ends the quick
 * climb (the usual rules from then on). The drop to the lowest without the station stays. */
static int au_good_f = 0, au_fast = 0, au_target = 0;
/* Two cameras: a bad moment on the way back to the proven rate (review of PR 965: one ended the quick climb, 95–377 s
 * instead of 5–11). One second of it says nothing of the rate (a satellite handover, a gust): half at every bad second that
 * follows another, AU_TRIP_WAIT clean ones, then on. Over AU_SHORT_BAD of them before it climbs again (au_trip_n), or
 * again at the same rate (au_trip) = the link is not what it was: the quick climb ends there and that rate waits. */
static int au_trip = 0, au_trip_n = 0;
static int au_row = 0, au_row_steps = 0;  /* bad seconds right after each other now, and the steps down among them */
#define AU_TRIP_WAIT 3
#define FAR_UP 1.3  /* a step of two cameras' total while far under the rate that failed */
#define AU_FAST_TO_TARGET 2.0  /* up to the proven rate: ×2 each clean second */
#define AU_FAST_BEYOND 1.25    /* above it (or none proven yet): ×1.25 every 2 clean seconds */
/* Short outages (owner 2026-12-11, Starlink proposal 6: «обрив до 1,5 с — якість не знижувати»). A satellite handover
 * stops the video for 0.2–1.1 s; the station's 1-s figures then show one to three bad seconds (the gap's lost packets
 * counted when the video resumes, the catch-up). On the owner's drone one such episode took «Авто» 4.1 → 3.1 Mbit/s
 * and ~35 s to climb back. Now the first bad episode on a link clean for AU_CLEAN_BEFORE seconds is forgiven for
 * AU_SHORT_BAD seconds whatever the reaction: «Авто» steps down only when it lasts longer (real sustained loss), and
 * at the usual pace for every episode after that until the link has been clean that long again. */
#define AU_SHORT_BAD 3
#define AU_CLEAN_BEFORE 10
static int au_clean_run = 0, au_episode_short = 0;
/* Calm climbing (audit 2.1.37 Є, «Авто» jitter: the quality flipped down and up). A link that could not carry a rate
 * climbed straight back to it after ~30 clean seconds, failed there again, and so on (a flip every half minute). Now «Авто» remembers the rate it
 * stepped down FROM (au_fail_k) and climbs to AU_FAIL_NEAR of it or higher only after au_fail_hold clean seconds in a
 * row: AU_HOLD_FIRST the first time, twice as long each time it fails there again within AU_FAIL_MEMORY seconds (up to
 * AU_HOLD_MAX). Only an episode's first step names that rate: the steps after it in the same episode are the link
 * being bad, not new rates that failed. Proven good there (clean long enough at it) = the gate opens; the doubling is remembered a while. The
 * way DOWN is never slower (flight safety): only the way back up waits. Uneven arrival alone (no losses, ping fine)
 * is a weaker sign — RFC 3550 jitter is smoothed and lags the rate change by seconds, so right after a step it still
 * reads high — and needs twice the bad seconds (AU_JITTER_ONLY_X). A second in the middle band (neither bad nor clean)
 * keeps the bad count instead of clearing it: an on-off lossy link (3 %, 1 %, 3 %…) no longer hides between the
 * thresholds and never steps down; only a clean second starts the count again. */
#define AU_FAIL_NEAR 0.95
#define AU_HOLD_FIRST 60  /* longer than the usual climb back (×1.1 every 10 s: ~30 s from one step down) */
#define AU_HOLD_MAX 480
#define AU_FAIL_MEMORY 600
#define AU_JITTER_ONLY_X 2
/* The pilot's highest limit raised while «Авто» was held at the old one (bench 2.1.51: «Авто 2» 1,2 → «Авто 1»: minutes at
 * the usual pace): a quick climb, ×1.25 each clean second up to the rate proven before, then the usual quick one. Its
 * first bad second (ping, losses or uneven arrival) ends it: back to the rate before the last step at once, and the one
 * that failed waits (au_fail_note). */
static int au_high_was = 0, au_raise = 0, au_raise_from = 0;
static int au_fail_k = 0, au_fail_last_k = 0, au_fail_hold = 0, au_since_fail = AU_FAIL_MEMORY;
static int au_ep_steps = 0;  /* steps down in this bad episode: only its first names the rate that failed */
/* The station heard, but no figures to decide by (owner 2026-12-15, «Авто на камері»: «no reports = degrade step by
 * step, never stop video»). The station says its video is lost (flag bit 1: a congested link lets the small control
 * packets through and drops the video), or its figures stopped after they had come (its window closed, its own
 * thread stalled). Then «Авто» cannot see the link and steps down by itself: nothing for AU_QUIET_WAIT seconds (a
 * Starlink handover stops the video 0.2–1.1 s and is no reason), then one usual step down every AU_QUIET_STEP
 * seconds to the lowest limits. The video never stops: only the bitrate/frames move (live keys, no picture size).
 * Usable figures again = the quick climb back to the last proven rate, as after a no-station drop. Silence of the
 * station itself stays the owner's «1 А» (VP_LINK_OUT_MS: the lowest at once). */
#define AU_QUIET_WAIT 3
#define AU_QUIET_STEP 2
/* Bench 2.1.44 bug 4 (owner's drone, 2026-12-22, clean LAN): after a camera restart the station has no picture for
 * a few seconds (it waits for the first full frame and says so: video lost / no figures), «Авто» took that for a bad
 * link and stepped 0.6 → 0.4 Mbit/s; a quiet step of the second stream then kept the quick climb back from starting
 * (it looked only at the reason), so the video stayed low 40 s on a clean link. Now: until the station has SEEN this
 * video once (a figure without «lost») since «Авто» started, quiet seconds only wait — up to AU_START_GRACE seconds,
 * after that a link that never carried the video is stepped down as usual; and any quiet step, the second stream's
 * too, starts the quick climb back once usable figures come. */
#define AU_START_GRACE 15
/* The first figures after such seconds, or after no station at all, may carry the outage's own missing packets as loss: a
 * station up to 2.1.54 counts them (60-90 % after 2-9 s, seen 2026-12-29), and that one figure ended the quick climb in the
 * very second it began. So its loss is neither bad nor clean (au_gap); real loss is in the next figure too. Once in
 * AU_GAP_EVERY figures: a link that comes and goes every other second is a bad link. */
#define AU_GAP_EVERY 4
static int au_gap = 0, au_gap_wait = 0;
static int au_quiet = 0, au_figs_seen = 0, au_quiet_stepped = 0, au_video_seen = 0, au_unseen = 0;
/* The very last step (owner 2026-12-16: the second stream first, then the main video's bitrate and frames, then the
 * main video pauses; the telemetry and the controls go last). At the lowest limits, AU_PAUSE_AFTER steps in a row that
 * found nothing left to lower, on losses or ping (uneven arrival alone is no reason), pause the main video for
 * AU_PAUSE_MS (Waybeam's live outgoing.enabled): what the link still carries is the telemetry and the controls. Then
 * the video comes back by itself, its figures are skipped AU_PAUSE_SKIP_MS (the station saw the pause, not the link),
 * and another pause needs AU_PAUSE_AFTER more such steps: never a picture gone for long. */
#define AU_PAUSE_AFTER 3
#define AU_PAUSE_MS 2000
#define AU_PAUSE_SKIP_MS 2000
static int au_lowest_run = 0, au_pause_req = 0;
enum { AR_NONE, AR_START, AR_DOWN, AR_LOWEST, AR_UP, AR_TOP, AR_LIMITS, AR_NO_STATION, AR_NO_VIDEO, AR_NO_FIGURES,
       AR_SECOND_DOWN, AR_SECOND_UP, AR_PAUSE, AR_HOLD };

static int vp_parse(const char *text, vpreset *slots, uint32_t *id, int *lim) {
    char buf[VP_TABLE_MAX + 1], *save = NULL;
    int got_id = 0;
    snprintf(buf, sizeof buf, "%s", text);
    memset(slots, 0, sizeof(vpreset) * (VP_OWN + 1));
    for (char *line = strtok_r(buf, "\n", &save); line; line = strtok_r(NULL, "\n", &save)) {
        int a, b, c, d, e, f;
        unsigned u;
        if (sscanf(line, "id=%8x", &u) == 1) { *id = u; got_id = 1; }
        else if (sscanf(line, "lim=%d %d %d %d %d %d", &a, &b, &c, &d, &e, &f) == 6) {
            if (a < 100 || b > VP_KBPS_CAP || a > b || c < 5 || d > 120 || c > d || e < 30 || e > 1000 || f < 0 || f > 2)
                return -1;
            lim[0] = a; lim[1] = b; lim[2] = c; lim[3] = d; lim[4] = e; lim[5] = f;
        } else if (line[0] >= '0' && line[0] <= '9' && line[1] == '=' &&
                   sscanf(line + 2, "%dx%d %d %d", &a, &b, &c, &d) == 4) {
            int slot = line[0] == '0' ? 10 : line[0] - '0';
            if (slot < VP_FIRST || a < 160 || a > 3840 || b < 120 || b > 2160 || c < 1 || c > 120 || d < 100 || d > 50000)
                return -1;
            slots[slot] = (vpreset){1, a, b, c, d};
        }
    }
    return got_id ? 0 : -1;
}

/* A table from the station (type 5) or the file: taken only whole and valid. */
static int vp_take(const char *text, int from_station) {
    vpreset slots[VP_OWN + 1];
    uint32_t id = 0;
    int lim[6] = {lim_min_k, lim_max_k, lim_min_f, lim_max_f, lim_delay, lim_react};
    if (vp_parse(text, slots, &id, lim) < 0) return -1;
    pthread_mutex_lock(&vp_lock);
    vpreset own = vp_slots[VP_OWN];
    memcpy(vp_slots, slots, sizeof slots);
    vp_slots[VP_OWN] = own;
    vp_id = id;
    lim_min_k = lim[0]; lim_max_k = lim[1]; lim_min_f = lim[2]; lim_max_f = lim[3]; lim_delay = lim[4]; lim_react = lim[5];
    if (from_station) { snprintf(vp_text, sizeof vp_text, "%s", text); vp_dirty = 1; }
    pthread_mutex_unlock(&vp_lock);
    return 0;
}

static void vp_load(void) {
    char text[VP_TABLE_MAX + 1];
    FILE *f = fopen(vp_path, "r");
    if (!f) return;
    size_t n = fread(text, 1, VP_TABLE_MAX, f);
    fclose(f);
    text[n] = 0;
    vp_take(text, 0);
}

/* Written whole or not at all (a power cut while writing leaves the old table). */
static void vp_save(const char *text) {
    char tmp[160];
    snprintf(tmp, sizeof tmp, "%s.new", vp_path);
    FILE *f = fopen(tmp, "w");
    if (!f) return;
    int ok = fputs(text, f) >= 0;
    ok = fflush(f) == 0 && ok;
    fsync(fileno(f));
    ok = fclose(f) == 0 && ok;
    if (ok) rename(tmp, vp_path);
    else unlink(tmp);
}

static int enc_set(const char *key, const char *value) {
    static char buf[2048];
    char path[ENC_PATH_MAX + 1], *body;
    snprintf(path, sizeof path, "/api/v1/set?%s=%s", key, value);
    int status = http_get(enc_host, enc_port, path, buf, sizeof buf, 2000, &body);
    return status >= 200 && status < 300;
}

/* What the encoder runs with now (the agent's first look: it may have been started again in flight). */
static int enc_get_buf(const char *key, char *out, size_t cap, char *buf, size_t bufcap) {
    char path[ENC_PATH_MAX + 1], *body;
    snprintf(path, sizeof path, "/api/v1/get?%s", key);
    if (http_get(enc_host, enc_port, path, buf, bufcap, 2000, &body) != 200) return -1;
    char *v = strstr(body, "\"value\"");
    if (!v || !(v = strchr(v, ':'))) return -1;
    v++;
    while (*v == ' ' || *v == '"') v++;
    size_t n = strcspn(v, "\",}");
    if (!n || n >= cap) return -1;
    memcpy(out, v, n);
    out[n] = 0;
    return 0;
}

static int enc_get(const char *key, char *out, size_t cap) {
    static char buf[2048];  /* the presets' thread only; the video's one has its own (follow_loop) */
    return enc_get_buf(key, out, cap, buf, sizeof buf);
}

/* The frames a second the encoder really delivers now: Waybeam clamps video0.fps to the sensor mode's most («FPS %u
 * exceeds sensor mode max %u, clamping») while /api/v1/get and /etc/waybeam.json keep the number asked for (seen on
 * the SSC30KQ: 60 asked, 30 delivered). /api/v1/fps/live first, else the ISP's isp_fps; -1 unknown (older image).
 * Both give the configured rate after the mode's clamp, never the delivered one (fps_watch has that). */
static int enc_live_fps(void) {
    static char buf[16384];
    char *body;
    if (http_get(enc_host, enc_port, "/api/v1/fps/live", buf, sizeof buf, 1000, &body) == 200) {
        char *f = strstr(body, "\"fps\"");
        if (f && (f = strchr(f, ':'))) {
            double v = strtod(f + 1, NULL);
            if (v >= 1 && v <= 240) return (int)(v + 0.5);
        }
    }
    if (http_get(enc_host, enc_port, "/metrics/isp", buf, sizeof buf, 1000, &body) == 200) {
        char *save = NULL;
        for (char *line = strtok_r(body, "\n", &save); line; line = strtok_r(NULL, "\n", &save)) {
            if (strncmp(line, "isp_fps", 7) || (line[7] != ' ' && line[7] != '{')) continue;
            char *sp = strrchr(line, ' ');
            double v = sp ? strtod(sp + 1, NULL) : 0;
            if (v >= 1 && v <= 240) return (int)(v + 0.5);
        }
    }
    return -1;
}

/* The most frames the sensor gives at the picture size it was seen at (0: not seen to clamp yet). */
static int sensor_fps = 0, sensor_w = 0, sensor_h = 0;

/* After the encoder was given `asked` frames at w×h: what it really delivers. Fewer = the sensor's most, kept for
 * that size, and the number in the encoder (and its file) put back to it, so nothing above the sensor stays saved.
 * Returns the frames to report (`asked` when the encoder cannot say). */
static int vp_check_fps(int asked, int w, int h) {
    int live = enc_live_fps();
    if (live <= 0 || live >= asked - 1) return asked;
    usleep(300 * 1000);  /* once more: not a passing dip */
    int again = enc_live_fps();
    if (again <= 0 || again >= asked - 1) return asked;
    if (again > live) live = again;
    char v[16];
    snprintf(v, sizeof v, "%d", live);
    enc_set("video0.fps", v);
    pthread_mutex_lock(&vp_lock);
    sensor_fps = live; sensor_w = w; sensor_h = h;
    if (au_fps > live) au_fps = live;
    pthread_mutex_unlock(&vp_lock);
    return live;
}

static int read_int_file(const char *path) {
    int v = 0;
    FILE *f = fopen(path, "r");
    if (!f) return 0;
    if (fscanf(f, "%d", &v) != 1) v = 0;
    fclose(f);
    return v;
}

/* The lowest bitrate the encoder really runs at (see VP_ENC_FLOOR_OLD); anything odd = the old 1000. */
static void vp_read_floor(void) {
    int lowest = read_int_file(floor_path);
    if (lowest < 64 || lowest > VP_ENC_FLOOR_OLD) lowest = VP_ENC_FLOOR_OLD;
    int seen = read_int_file(floor_seen_path);
    if (seen > lowest && seen <= VP_ENC_FLOOR_OLD) lowest = seen;
    vp_floor = lowest;
}

static void vp_read_encoder(void) {
    char v[32];
    vp_read_floor();
    int w = 0, h = 0;
    if (enc_get("video0.size", v, sizeof v) || sscanf(v, "%dx%d", &w, &h) != 2 || w <= 0 || h <= 0) return;
    ap_w = w; ap_h = h; ap_size_known = 1;
    if (enc_get("video0.fps", v, sizeof v)) return;
    int fps = atoi(v);
    if (enc_get("video0.bitrate", v, sizeof v)) return;
    int kbps = atoi(v);
    if (w <= 0 || h <= 0 || fps <= 0 || kbps <= 0) return;
    fps = vp_check_fps(fps, w, h);
    ap_w = w; ap_h = h; ap_fps = fps; ap_kbps = ap_ch = kbps;
    ap_enc = kbps < vp_floor ? vp_floor : kbps;  /* what the encoder really runs at */
    ap_known = 1;
}

/* isp.sensorBin as Waybeam holds it ("" = its /etc/sensors/<sensor>.bin); -1 when it does not answer. */
static int sensor_bin_get(char *out, size_t cap) {
    static char buf[2048];
    char *body;
    if (http_get(enc_host, enc_port, "/api/v1/get?isp.sensorBin", buf, sizeof buf, 2000, &body) != 200) return -1;
    char *v = strstr(body, "\"value\"");
    if (!v || !(v = strchr(v, ':'))) return -1;
    v++;
    while (*v == ' ') v++;
    out[0] = 0;
    if (*v != '"') return 0; /* null: none set */
    v++;
    size_t n = strcspn(v, "\"");
    if (n >= cap) return -1;
    memcpy(out, v, n);
    out[n] = 0;
    return 0;
}

/* isp.sensorBin set (a path longer than enc_set's ENC_PATH_MAX). */
static int sensor_bin_set(const char *value) {
    static char buf[2048];
    char path[320], *body;
    if ((size_t)snprintf(path, sizeof path, "/api/v1/set?isp.sensorBin=%s", value) >= sizeof path) return 0;
    int status = http_get(enc_host, enc_port, path, buf, sizeof buf, 3000, &body);
    return status >= 200 && status < 300;
}

/* The bin Waybeam loaded when isp.sensorBin is empty: the running sensor driver's (sensor_imx335_mipi → imx335.bin),
 * else the only bin there is. */
static int sensor_bin_auto(char *out, size_t cap) {
    char line[256];
    FILE *f = fopen(modules_path, "r");
    if (f) {
        while (fgets(line, sizeof line, f)) {
            if (strncmp(line, "sensor_", 7)) continue;
            char name[64];
            size_t n = 0;
            for (const char *c = line + 7; *c && *c != '_' && *c != ' ' && n + 1 < sizeof name; c++)
                name[n++] = (char)tolower((unsigned char)*c);
            name[n] = 0;
            snprintf(out, cap, "%s/%s.bin", sensors_dir, name);
            if (n && access(out, R_OK) == 0) { fclose(f); return 0; }
        }
        fclose(f);
    }
    DIR *d = opendir(sensors_dir);
    int found = 0;
    if (d) {
        struct dirent *e;
        while ((e = readdir(d))) {
            size_t n = strlen(e->d_name);
            if (n < 5 || strcmp(e->d_name + n - 4, ".bin")) continue;
            if (found++) break;
            if (snprintf(out, cap, "%s/%s", sensors_dir, e->d_name) >= (int)cap) found = 2;  /* too long: none */
        }
        closedir(d);
    }
    return found == 1 ? 0 : -1;
}

/* The sensor stuck at a low rate on an image without our watcher (real SSC30KQ 2026-12-10: 5 fps from Waybeam's start
 * on, a preset or «Авто» changing video0.fps did not touch it — that only re-binds VPE→VENC). The one live way into
 * MI_SNR_SetFps in that Waybeam: isp.sensorBin set to another path reloads the ISP bin and sets the sensor to its
 * mode's rate (star6e_pipeline_load_isp_bin_live, sensor_fps = mode maxFps). The same bin under another name (a link
 * in /tmp), then the old value back = two such kicks, the config as it was; a /tmp path left after a failure is
 * unreadable at the next boot and Waybeam falls back to its own bin. Never a Waybeam restart. 1 = done. */
static int fps_kick_sensor(void) {
    char orig[160], real[200];
    if (sensor_bin_get(orig, sizeof orig) != 0) return 0;
    if (orig[0]) snprintf(real, sizeof real, "%s", orig);
    else if (sensor_bin_auto(real, sizeof real) != 0) return 0;
    if (access(real, R_OK) != 0) return 0;
    unlink(kick_link);
    if (symlink(real, kick_link) != 0) return 0;
    if (!sensor_bin_set(kick_link)) { unlink(kick_link); return 0; }
    usleep(500 * 1000);
    if (sensor_bin_set(orig)) unlink(kick_link);
    return 1;
}

/* Once a second, presets thread: the frames really delivered against the ones the agent set. Low FPS_LOW_S seconds
 * running: the sensor slower than wanted = our Waybeam's watcher puts it back (uh_fps, image v0.2.15+; an older image
 * cannot: the camera's power cycle or an update does); the sensor fine but the encoder gives fewer = the agent re-binds
 * the rate (a live video0.fps away and back: VPE→VENC re-bound, never a Waybeam restart, see ap_size_known), at most
 * FPS_REBINDS times for one wanted rate. */
static void fps_watch(void) {
    static int low_s = 0, enc_s = 0, snr_s = 0, rebinds = 0, rebinds_total = 0, kicks = 0, kicks_total = 0,
               kick_bad = 0, last_want = -1;
    int want = ap_known ? ap_fps : 0;
    pthread_mutex_lock(&health_lock);
    int real10 = fps_real10, sensor = fps_sensor, watcher = fps_watcher;
    pthread_mutex_unlock(&health_lock);
    if (want != last_want) { last_want = want; low_s = 0; rebinds = 0; kicks = 0; kick_bad = 0; }
    int tol = want / 5 > 2 ? want / 5 : 2;
    low_s = want > 0 && real10 >= 0 && real10 < (want - tol) * 10 ? low_s + 1 : 0;
    int reason = FR_OK;
    if (low_s >= FPS_LOW_S) {
        if (sensor >= 0 && sensor < want - tol) {
            /* Our Waybeam's watcher kicks it itself; else the agent, FPS_KICKS times for one wanted rate. */
            if (!watcher && !kick_bad && kicks < FPS_KICKS && snr_s++ % 15 == 0) {
                if (fps_kick_sensor()) { kicks++; kicks_total++; }
                else kick_bad = 1; /* this Waybeam cannot (no isp.sensorBin, no bin found) */
            }
            reason = watcher || (!kick_bad && kicks < FPS_KICKS) ? FR_SENSOR_FIXING : FR_SENSOR_STUCK;
        } else {
            reason = FR_ENCODER;
            if (rebinds < FPS_REBINDS && enc_s++ % 10 == 0) { /* at once, then every 10 s */
                char v[16];
                snprintf(v, sizeof v, "%d", want > 1 ? want - 1 : want + 1);
                if (enc_set("video0.fps", v)) {
                    snprintf(v, sizeof v, "%d", want);
                    enc_set("video0.fps", v);
                }
                rebinds++;
                rebinds_total++;
            }
        }
    }
    if (reason != FR_ENCODER) enc_s = 0;
    if (reason != FR_SENSOR_FIXING && reason != FR_SENSOR_STUCK) snr_s = 0;
    pthread_mutex_lock(&health_lock);
    fps_want = want;
    fps_reason = reason;
    fps_fixes = (watcher > 1 ? watcher - 1 : 0) + rebinds_total + kicks_total;
    pthread_mutex_unlock(&health_lock);
}

static const int fps_steps[] = {5, 10, 15, 20, 25, 30, 45, 60, 90, 120};
#define FPS_STEPS_N ((int)(sizeof fps_steps / sizeof fps_steps[0]))

/* The most frames the camera can give at this size: the sensor mode's, once seen (else 1080p up to 60). */
static int fps_cap_for(int w, int h) {
    int cap = w >= 1920 ? 60 : 120;
    if (sensor_fps > 0 && w == sensor_w && h == sensor_h && sensor_fps < cap) cap = sensor_fps;
    return cap;
}
/* The most frames this bitrate carries (fps_for_kbps_tab), never under the pilot's lowest nor over the highest. */
static int fps_ceiling(int kbps, int low, int high) {
    int c = high;
    for (int i = 0; i < (int)(sizeof fps_for_kbps_tab / sizeof fps_for_kbps_tab[0]); i++)
        if (kbps < fps_for_kbps_tab[i][0]) { c = fps_for_kbps_tab[i][1]; break; }
    if (c < low) c = low;
    return c < high ? c : high;
}
/* The ends of the total au_kbps: the main video's «Авто» alone, or both cameras' (see th_split; the floor under both
 * lowest is camera 2 at TH_LEAST). */
static int one_high(void) { return lim_max_k < VP_KBPS_CAP ? lim_max_k : VP_KBPS_CAP; }
static int tot_low(void) { return lim_min_k + (th_shared() ? TH_LEAST : 0); }
static int tot_high(void) { return one_high() + (th_shared() ? pip_full : 0); }
static int tot_mid(void) { return th_shared() ? lim_min_k + two_low() : 0; }  /* each at its own lowest */
/* On a hot chip the shares of heat_cap are of one camera's highest: the sum is no more than one was allowed. */
static int tot_heat(int total) {
    int most = one_high() > pip_full ? one_high() : pip_full;
    return th_shared() && heat_level > 0 && total > most ? most : total;
}
static int th_part(int total, int high1, int high2) {
    return th_split(total, th_big, lim_min_k, high1, two_low(), high2);
}
/* While the total climbs after a raised limit (au_raise, and the moment before its first second) camera 2 keeps what it
 * had: the division by the former highest limits is its least, the growth is camera 1's. Divided by the new ones at once,
 * camera 1 took the whole total and camera 2 fell to its lowest till the total had climbed (trial 2.1.54-rc1). Any bad
 * second, an outage or a hot chip: the usual division. */
static int th_two(int total) {
    if (!th_shared()) return 0;
    int part = th_part(total, one_high(), pip_full), h1 = au_raise ? th_keep1 : 0, h2 = th_keep2;
    if (!au_raise && au_high_was > 0 && tot_high() > au_high_was && au_kbps >= au_high_was) { h1 = one_was; h2 = two_was; }
    if (h1 <= 0 || heat_level > 0) return part;
    if (h1 < lim_min_k) h1 = lim_min_k;
    if (h1 > one_high()) h1 = one_high();
    if (h2 < two_low()) h2 = two_low();
    if (h2 > pip_full) h2 = pip_full;
    int kept = th_part(total, h1, h2);
    return kept > part ? kept : part;
}
static int round64(double kbps) { return (int)((kbps / 64.0) + 0.5) * 64; }

static void au_good_load(void) {
    FILE *f = fopen(au_good_path, "r");
    int k = 0, fr = 0;
    if (!f) return;
    if (fscanf(f, "%d %d", &k, &fr) == 2 && k >= 64 && k <= 2 * VP_KBPS_CAP && fr >= 1 && fr <= 120) {
        au_good_k = k;
        au_good_f = fr;
    }
    fclose(f);
}

/* The link was clean at «Авто»'s present rate long enough: that rate is the one to start (and come back) at. */
/* A real step down FROM failed_k (losses, ping or uneven arrival; never a quiet or a frames-only step): see AU_HOLD_FIRST. */
static void au_fail_note(int failed_k) {
    int recent = au_fail_hold > 0 && au_since_fail < AU_FAIL_MEMORY;
    if (recent && au_fail_last_k > 0 && failed_k >= au_fail_last_k * 0.9) {
        /* climbed back and failed there again: wait twice as long next time */
        au_fail_hold = au_fail_hold * 2 < AU_HOLD_MAX ? au_fail_hold * 2 : AU_HOLD_MAX;
    } else if (!recent) {
        au_fail_hold = AU_HOLD_FIRST;
    }  /* still on the way down: the hold stays */
    au_fail_k = au_fail_last_k = failed_k;
    au_since_fail = 0;
}

/* The most «Авто» may climb to now: never into AU_FAIL_NEAR of the failed rate before au_fail_hold clean seconds. With two
 * cameras a failure older than AU_FAIL_MEMORY is forgotten even if lone bad seconds never let the clean ones add up: the
 * small one would stay without its share for ever (review of PR 965). */
static int au_gate(int want) {
    if (th_shared() && au_since_fail >= AU_FAIL_MEMORY) return want;
    if (au_fail_k <= 0 || want < au_fail_k * AU_FAIL_NEAR || au_clean_run >= au_fail_hold) return want;
    int cap = (int)(au_fail_k * AU_FAIL_NEAR) / 64 * 64;
    if (cap >= au_fail_k * AU_FAIL_NEAR) cap -= 64;
    return cap > au_kbps ? cap : au_kbps;
}

static void au_good_note(void) {
    if (au_fail_k > 0 && au_kbps >= au_fail_k * AU_FAIL_NEAR) au_fail_k = 0;  /* proven good there: the gate opens */
    if (au_kbps == au_good_k && au_fps == au_good_f) return;
    /* Two cameras on the quick way back: a rate on the way is not what the link was proven good at (a second outage then
     * would come back only to it). */
    if (th_shared() && au_fast && au_kbps < au_target && au_kbps < au_good_k) return;
    /* Held by the pilot's limit, not by the link: the rate proven before stays known. */
    if (au_kbps < au_good_k && au_kbps >= tot_high()) return;
    au_good_k = au_kbps;
    au_good_f = au_fps;
    char tmp[140];
    snprintf(tmp, sizeof tmp, "%s.t", au_good_path);
    FILE *f = fopen(tmp, "w");
    if (!f) return;
    fprintf(f, "%d %d\n", au_good_k, au_good_f);
    fclose(f);
    rename(tmp, au_good_path);
}

static void au_start(int kbps, int fps, int w, int h) {
    int low = tot_low(), high = tot_high();
    int fhigh = lim_max_f < fps_cap_for(w, h) ? lim_max_f : fps_cap_for(w, h);
    (void)fps;
    if (au_good_k > 0) {
        kbps = au_good_k;  /* the last rate the link was proven good at, in this boot */
    } else if (kbps < (lim_min_k + one_high()) / 2) {
        /* None proven yet: never from a lowered leftover (the encoder keeps the lowest of a no-station drop). Two cameras
         * start no higher than one: the link is not known. */
        kbps = (lim_min_k + one_high()) / 2;
    } else if (kbps > one_high()) {
        kbps = one_high();  /* a high leftover (a step by hand) proves nothing either */
    }
    if (kbps < low) kbps = low;
    if (kbps > high) kbps = high;
    au_kbps = round64(kbps);
    /* The frames always from the bitrate (fps_for_kbps_tab), never a leftover: Waybeam's saved video0.fps (owner's
     * drone 2026-12-10: 5 from the old sensor-stuck-at-5 episode, «Авто · 6 Мбіт/с · 5 к/с» after a power-on) or a
     * stored pair's. The sensor's own most (fps_cap_for) caps it; vp_check_fps lowers it to what it really gives. */
    au_fps = fps_ceiling(au_kbps, lim_min_f, fhigh);
    au_bad = au_good = 0;
    au_high_was = high;
    au_raise = au_raise_from = th_keep1 = 0;
    one_was = one_high();
    two_was = pip_full;
    au_clean_run = au_episode_short = au_trip = au_trip_n = au_row = au_row_steps = 0;
    au_reason = AR_START; au_why = 0; au_trend = 0;
    au_fast = 1;
    au_target = au_good_k;
    au_quiet = au_figs_seen = au_quiet_stepped = 0;
    au_video_seen = au_unseen = 0;
    au_gap = au_gap_wait = 0;
    au_on = 1;  /* a second kept since the last tick is judged at once (the preset by hand clears them each tick) */
}

static int au_react(void) { return lim_react < 0 || lim_react > 2 ? 1 : lim_react; }

/* Where a way down of two cameras stops first: the big one whole with the small one at its lowest, then each at its own
 * lowest. So no step takes from the camera on the full screen while the small one has anything over its lowest. */
static int tot_stop(int from, int to) {
    if (!th_shared()) return to;
    int whole = th_big ? pip_full + lim_min_k : one_high() + two_low();
    if (from > whole && to < whole) return whole;
    return from > tot_mid() && to < tot_mid() ? tot_mid() : to;
}

/* One step down at the pilot's reaction: the bitrate (with the frames it carries), at the lowest bitrate the frames
 * one step; 1 = something changed (0: already at the lowest limits). A total of two cameras starts higher over the same
 * link, so where bad seconds follow each other its steps are longer (one reaction more, from the second on still more: a
 * link that broke down); bad seconds apart (a steady 1 % of loss) step as one camera does. Up to tot_stop. */
static int au_step_down(int w, int h) {
    static const double down_k[5] = {0.85, 0.75, 0.65, 0.55, 0.55};
    int low = tot_low(), flow = lim_min_f, fhigh = lim_max_f < fps_cap_for(w, h) ? lim_max_f : fps_cap_for(w, h);
    int before_k = au_kbps, before_f = au_fps;
    int stepped = round64(au_kbps * down_k[au_react() + (th_shared() && au_row > 1 ? 1 + (au_row_steps > 0) : 0)]);
    if (stepped >= au_kbps) stepped = (au_kbps - 1) / 64 * 64;
    stepped = tot_stop(au_kbps, stepped);
    stepped = au_kbps > low ? (stepped > low ? stepped : low) : au_kbps;
    if (stepped < au_kbps) {
        au_kbps = stepped;
        int c = fps_ceiling(au_kbps, flow, fhigh);
        if (au_fps > c) au_fps = c;
    } else if (au_fps > flow) {
        int next = flow;
        for (int i = 0; i < FPS_STEPS_N; i++)
            if (fps_steps[i] < au_fps && fps_steps[i] >= flow) next = fps_steps[i];
        au_fps = next;
    }
    return au_kbps != before_k || au_fps != before_f;
}

/* One second the station is heard without usable figures (see AU_QUIET_WAIT): kind AR_NO_VIDEO or AR_NO_FIGURES. How
 * clean the link was before (au_clean_run) is kept until a step is really taken: a short outage is no reason. */
static void au_quiet_second(int kind, int w, int h) {
    au_bad = au_good = au_row = au_row_steps = 0;
    au_gap = 1;
    if (!au_video_seen && au_unseen < AU_START_GRACE) {
        au_unseen++;  /* starting: the station waits for its first picture (see AU_START_GRACE) */
        return;
    }
    au_quiet++;
    if (au_quiet < AU_QUIET_WAIT || (au_quiet - AU_QUIET_WAIT) % AU_QUIET_STEP) return;
    au_fast = 0;
    au_clean_run = au_episode_short = 0;
    au_quiet_stepped = 1;
    th_outage();
    if (th_gives()) { th_level--; au_reason = AR_SECOND_DOWN; au_why = 0; au_trend = 1; return; }
    au_step_down(w, h);
    au_reason = kind; au_why = 0; au_trend = 1;
}

/* Usable figures again after quiet seconds: a quick climb back to the last proven rate while the link stays clean. */
static void au_quiet_end(void) {
    int stepped = au_quiet_stepped;
    au_quiet = 0;
    au_quiet_stepped = 0;
    au_video_seen = 1;  /* the station sees this video: from now on silence counts */
    if (!stepped) return;
    au_reason = AR_NONE; au_trend = 0;
    au_fast = 1;
    au_target = au_good_k;
    au_trip = 0;
}

/* One second of «Авто» on the station's figures (the station's AutoRegulator.update, without the GOP: our camera runs
 * intra refresh, its GOP is never set). */
static void au_second(int w, int h) {
    static const int react[3][2] = {{4, 20}, {2, 10}, {1, 5}};
    static const double up_k[3] = {1.05, 1.10, 1.15};
    int r = au_react();
    int low = tot_low(), high = tot_high();
    int flow = lim_min_f, fhigh = lim_max_f < fps_cap_for(w, h) ? lim_max_f : fps_cap_for(w, h);
    /* The station's video is lost: «Авто» cannot see the link and steps down by itself (see AU_QUIET_WAIT). */
    if (rep_lost) { au_quiet_second(AR_NO_VIDEO, w, h); return; }
    au_quiet_end();
    int loss = rep_loss100;
    if (au_gap_wait > 0) au_gap_wait--;
    if (au_gap && !au_gap_wait && loss >= 200) {
        loss = 199;  /* the outage's own packets (see au_gap): the middle band, neither bad nor clean */
        au_gap_wait = AU_GAP_EVERY;
    }
    au_gap = 0;
    int why = (rep_ping >= 0 && rep_ping > lim_delay ? 1 : 0) | (loss >= 200 ? 2 : 0) | (rep_jitter >= 30 ? 4 : 0);
    int good = !why && loss < 50 && rep_jitter < 15 && (rep_ping < 0 || rep_ping * 10 < lim_delay * 8);
    if (au_since_fail < AU_FAIL_MEMORY) au_since_fail++;
    au_row = why ? au_row + 1 : 0;
    if (!why) au_row_steps = 0;
    if (why) {
        if (au_bad == 0) au_episode_short = au_clean_run >= AU_CLEAN_BEFORE;  /* a new episode on a clean link */
        au_bad++;
        au_clean_run = 0;
    } else {
        au_lowest_run = 0;
        if (good) {  /* clean: the count starts again; the middle band keeps it (see AU_JITTER_ONLY_X) */
            au_bad = 0;
            au_clean_run++;
            au_ep_steps = 0;
        }
    }
    au_good = good ? au_good + 1 : au_good < 0 ? au_good : 0;  /* under 0: the wait after a bad moment (au_trip) */
    int needed = react[r][0];
    if (why == 4) needed *= AU_JITTER_ONLY_X;  /* uneven arrival alone: a weaker, lagging sign */
    if (au_episode_short && needed <= AU_SHORT_BAD) needed = AU_SHORT_BAD + 1;
    if (why && au_raise && au_raise_from > 0 && au_raise_from < au_kbps) {
        au_fail_note(au_kbps);  /* a raised limit: the link did not carry the last step, back at once */
        au_kbps = au_raise_from;
        au_fps = fps_ceiling(au_kbps, flow, fhigh);
        au_ep_steps = 1;
        au_reason = AR_DOWN; au_why = why; au_trend = 1;
    }
    int back = th_shared() && why && au_fast && !au_raise && au_target > 0 && au_kbps <= au_target;  /* see au_trip */
    if (back) {
        int waits = au_trip > 0 && au_trip_n > 0;  /* no step up since the last bad second */
        int again = !waits && au_trip > 0 && au_kbps >= au_trip * 0.9 && au_kbps <= au_trip * 1.1;
        if (!waits) { au_trip = au_kbps; au_trip_n = 0; }
        au_trip_n++;
        int half = tot_stop(au_kbps, round64(au_kbps / 2.0));
        if (why != 4 && (!waits || au_row > 1)) au_kbps = half > low ? half : low;  /* uneven arrival alone: only the wait */
        au_fps = fps_ceiling(au_kbps, flow, fhigh);
        au_reason = AR_DOWN; au_why = why; au_trend = 1;
        back = !again && au_trip_n <= AU_SHORT_BAD;
        if (back) au_good = -AU_TRIP_WAIT;
        else { au_fail_note(au_trip); au_ep_steps = 1; au_row_steps = au_row > 1; au_bad = 0; }
    }
    if (why && !back) au_fast = au_raise = 0;  /* the quick climb ends at the first bad second */
    if (high > au_high_was && au_high_was > 0 && au_kbps >= au_high_was && !why) {
        if (!au_raise) { th_keep1 = one_was; th_keep2 = two_was; }
        au_fast = au_raise = 1;
        au_raise_from = 0;
        au_target = au_good_k;
    }
    au_high_was = high;
    one_was = one_high();
    two_was = pip_full;
    if (!au_fast) au_raise = 0;
    /* The pilot may have moved the limits: inside them at once. */
    int k0 = au_kbps, f0 = au_fps;
    if (au_kbps < low) au_kbps = low;
    if (au_kbps > high) au_kbps = high;
    if (au_fps < flow) au_fps = flow;
    if (au_fps > fhigh) au_fps = fhigh;
    if (au_kbps != k0 || au_fps != f0) { au_reason = AR_LIMITS; au_why = 0; au_trend = 0; }
    int k_step = au_kbps;
    if (back) {
        /* waits (see au_trip) */
    } else if (why && au_bad >= needed) {
        au_bad = 0;
        au_episode_short = 0;
        au_why = why; au_trend = 1;
        if (th_gives()) {
            th_back = th_main = 0;
            th_level--;  /* owner decision A: the second stream gives way first, the main video stays */
            au_reason = AR_SECOND_DOWN;
        } else if (au_step_down(w, h)) {
            if (au_kbps < k_step && au_ep_steps++ == 0) au_fail_note(k_step);  /* the link could not carry k_step */
            au_row_steps++;
            au_reason = au_kbps < k_step && au_kbps - th_two(au_kbps) == k_step - th_two(k_step) ? AR_SECOND_DOWN : AR_DOWN;
            au_lowest_run = 0;
        } else {
            au_lowest_run = why & 3 ? au_lowest_run + 1 : 0;  /* losses or ping, in a row */
            au_reason = AR_LOWEST;
            if (au_lowest_run >= AU_PAUSE_AFTER) {
                au_lowest_run = 0;
                au_pause_req = 1;  /* the presets thread pauses the main video (see AU_PAUSE_AFTER) */
                au_reason = AR_PAUSE;
            }
        }
    } else if (usb_th_on && th_level < th_back && good && au_clean_run % TH_BACK_EVERY == 0 &&
               (au_kbps >= th_main || au_kbps >= high)) {
        if (++th_level >= th_back) th_back = th_main = 0;  /* back after an outage (see th_back) */
        au_reason = AR_SECOND_UP; au_why = 0; au_trend = 2;
    } else if (usb_th_on && th_level < TH_LEVEL_TOP && good && au_clean_run >= AU_CLEAN_BEFORE &&
               (au_kbps >= au_good_k || au_kbps >= high || au_clean_run >= 3 * AU_CLEAN_BEFORE) &&
               au_clean_run % TH_UP_EVERY == 0) {
        /* clean long enough and the main video back where it was proven good: the second stream back a step */
        th_level++;
        au_reason = AR_SECOND_UP; au_why = 0; au_trend = 2;
    } else if (au_fast && good) {
        /* The quick climb: up to the proven rate ×2 each clean second, above it ×1.25 every 2 clean seconds. */
        int below = au_target > 0 && au_kbps < au_target;  /* back to a rate proven good */
        int top = au_gate(below && au_target < high ? au_target : high);
        if (au_kbps >= high) {
            au_fast = 0;
            au_good_note();
        } else if (au_kbps >= top) {
            au_fast = 0;  /* at the gate under a rate that failed lately: the usual climb, with its wait */
            au_good_note();
            au_why = 0; au_reason = AR_HOLD; au_trend = 0;
        } else if (au_good >= (below ? 1 : 2)) {
            au_good = 0;
            au_good_note();  /* clean at this rate: proven */
            int stepped = round64(au_kbps * (below && !au_raise ? AU_FAST_TO_TARGET : AU_FAST_BEYOND));
            au_raise_from = au_kbps;
            if (stepped <= au_kbps) stepped = au_kbps / 64 * 64 + 64;
            au_kbps = stepped < top ? stepped : top;
            au_trip_n = 0;
            au_fps = fps_ceiling(au_kbps, flow, fhigh);
            au_why = 0; au_reason = AR_UP; au_trend = 2;
        }
    } else if (au_good >= react[r][1]) {
        au_good = 0;
        au_good_note();  /* clean at this rate long enough: proven */
        int before_k = au_kbps, before_f = au_fps, held = 0;
        int c = fps_ceiling(au_kbps, flow, fhigh);
        if (au_fps < c) {
            int next = c;
            for (int i = FPS_STEPS_N - 1; i >= 0; i--)
                if (fps_steps[i] > au_fps && fps_steps[i] <= c) next = fps_steps[i];
            au_fps = next;
        } else if (au_kbps < high) {
            /* Two cameras have more to climb: longer steps while far under the rate that failed. */
            int far = th_shared() && au_kbps * FAR_UP < au_fail_k * 0.8;
            int stepped = round64(au_kbps * (far ? FAR_UP : up_k[r]));
            if (stepped <= au_kbps) stepped = au_kbps / 64 * 64 + 64;
            if (au_kbps < tot_mid() && stepped > tot_mid()) stepped = tot_mid();
            int want = stepped < high ? stepped : high;
            au_kbps = au_gate(want);
            held = au_kbps < want;
        }
        au_why = 0;
        if (au_kbps != before_k || au_fps != before_f) { au_reason = AR_UP; au_trend = 2; }
        else if (held) { au_reason = AR_HOLD; au_trend = 0; }
        else { au_reason = AR_TOP; au_trend = 0; }
    }
}

/* The level of a firmware without «cap» for camera 2's part: its last one (up to 2.1.50 a pause) only when both lowest
 * limits do not fit. */
static int two_level(int two) {
    return two < two_low() && two <= TH_LEAST ? 0 : th_fit(two, pip_full);
}

/* The main video on a step by hand, camera 2 on «Авто»: the step is given whole, and camera 2 looks for what is left. It
 * starts low, rises ×1.25 every 2 clean seconds (×2 each up to a rate it held before), and halves at EVERY bad second, the
 * first one too, so the main video does not lose for it. A rate that failed for longer than a satellite handover, or twice
 * right after it came to it (MC_AGAIN), waits MC_HOLD_FIRST clean seconds, twice as long each next time. It keeps its own
 * lowest; only a link that is bad there too brings it to TH_LEAST. */
#define MC_START 300
#define MC_HOLD_FIRST 30
#define MC_HOLD_MAX 240
#define MC_AGAIN 5  /* the second time within so many clean seconds */
static int mc_kbps = 0, mc_ok = 0, mc_good = 0, mc_clean = 0, mc_bad = 0, mc_from = 0, mc_fail = 0, mc_hold = 0,
           mc_last = 0;  /* the rate of the last bad moment */

static void mc_start(int full, int has_cap) {
    mc_kbps = has_cap || full <= 0 ? MC_START : full / 4;
    if (full > 0 && mc_kbps > full) mc_kbps = full;
    if (mc_kbps < two_low()) mc_kbps = two_low();
    mc_last = mc_ok = mc_good = mc_clean = mc_bad = mc_from = mc_fail = mc_hold = 0;
}

static void mc_second(int full) {
    int bad = rep_lost || rep_loss100 >= 200 || (rep_ping >= 0 && rep_ping > lim_delay) || rep_jitter >= 30;
    int good = !bad && rep_loss100 < 50 && rep_jitter < 15 && (rep_ping < 0 || rep_ping * 10 < lim_delay * 8);
    if (full > 0 && mc_kbps > full) mc_kbps = full;
    if (bad) {
        int again = 0;
        if (mc_bad++ == 0) {
            mc_from = mc_kbps;
            again = mc_last > 0 && mc_clean <= MC_AGAIN && mc_from >= mc_last * 9 / 10;
            mc_last = mc_from;
            if (again) mc_bad = AU_SHORT_BAD + 2;  /* judged now, once */
        }
        if (mc_bad == AU_SHORT_BAD + 1 || again) {
            mc_hold = mc_hold ? (mc_hold * 2 < MC_HOLD_MAX ? mc_hold * 2 : MC_HOLD_MAX) : MC_HOLD_FIRST;
            mc_fail = mc_from;
            if (mc_ok >= mc_fail) mc_ok = mc_fail / 2;
        }
        mc_good = mc_clean = 0;
        int low = mc_kbps > two_low() ? two_low() : mc_bad > AU_SHORT_BAD ? TH_LEAST : mc_kbps;
        mc_kbps = mc_kbps / 2 > low ? mc_kbps / 2 : low;
        return;
    }
    if (!good) { mc_good = 0; return; }
    mc_bad = 0;
    mc_clean++;
    if (mc_fail && mc_clean >= mc_hold) mc_fail = 0;
    if (mc_kbps < two_low() && mc_last <= two_low() && mc_clean < MC_HOLD_FIRST) return;  /* its lowest did not fit */
    if (++mc_good < (mc_kbps < mc_ok ? 1 : 2)) return;
    mc_good = 0;
    if (mc_kbps > mc_ok) mc_ok = mc_kbps;
    int next = mc_kbps < mc_ok ? (mc_kbps * 2 < mc_ok ? mc_kbps * 2 : mc_ok) : mc_kbps * 5 / 4;
    if (mc_fail && next > mc_fail * 9 / 10) next = mc_fail * 9 / 10;
    if (next < two_low()) next = two_low();
    if (full > 0 && next > full) next = full;
    if (next > mc_kbps) mc_kbps = next;
}

/* The spares' real share of what the camera sends (a frame of few packets gets relatively more), in %. */
static int vp_share(void) {
    static uint32_t last_d = 0, last_s = 0;
    static int share = 0;
    uint32_t d = fec_data, s = fec_spares;
    int want = 0;
    if (fec_pct > 0 && fec_sock >= 0) {
        uint32_t dd = d - last_d, ds = s - last_s;
        want = dd + ds >= 50 ? (int)(ds * 100 / (dd + ds)) : fec_pct;
        if (want > VP_SHARE_MAX) want = VP_SHARE_MAX;
    }
    last_d = d; last_s = s;
    /* A small change is not worth a request to the encoder; back to none at once. */
    if (abs(want - share) >= 3 || (want == 0 && share > 0)) share = want;
    return share;
}

/* An older agent lowered the encoder's own frames while a USB picture was composed (no presets) and kept the old value
 * at usbfps_path: given back once. presets = the station's presets drive the encoder now: the note is dropped. */
static void usb_own_tick(int64_t now, int presets) {
    static int64_t next = 0;
    char v[32];
    if (now < next) return;
    next = now + 1000;
    int was = read_int_file(usbfps_path);  /* > 0: lowered by an older agent, the frames to give back */
    if (presets) {
        if (was > 0) unlink(usbfps_path);
        return;
    }
    if (!enc_host[0]) return;
    if (was > 0) {
        snprintf(v, sizeof v, "%d", was);
        if (enc_set("video0.fps", v)) {
            unlink(usbfps_path);
            fprintf(stderr, "uhagent: fps lowered for a composed USB picture given back: %d\n", was);
        }
    }
}

/* The main video paused by «Авто» (see AU_PAUSE_AFTER). The mark outlives an agent that stops while the video is
 * paused: the next agent finds it and gives the video back at once (a reboot starts Waybeam with it on anyway). */
static const char *vp_pause_mark = "/tmp/uhvideo.paused";
static int vp_paused = 0;

/* The camera's rest while the station's home screen pauses the video (owner 2026-12-17, bench 2.1.36: paused, the
 * sensor still ran 30 fps of 2560×1920 and the camera held 84–85 °C): our Waybeam (uh_fps, image 2.1.37+) slows the
 * sensor to VP_REST_FPS; asked again with every re-told pause (its lease there is 15 s, so an agent that stops never
 * leaves it slow) and ended BEFORE the video goes out again, so the full frame after ▶ already comes at the full
 * rate. An older Waybeam answers 404: nothing changes. Never for «Авто»'s short pause (the link, not the home screen). */
#define VP_REST_FPS 10
static void enc_rest(int on) {
    static char buf[256];
    char path[64], *body;
    if (on) snprintf(path, sizeof path, "/api/v1/rest?on=1&fps=%d", VP_REST_FPS);
    else snprintf(path, sizeof path, "/api/v1/rest?on=0");
    (void)http_get(enc_host, enc_port, path, buf, sizeof buf, 1000, &body);
}

static void vp_pause_set(int on, int rest) {
    if (on) {
        int fd = open(vp_pause_mark, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
        if (fd >= 0) close(fd);
    } else {
        enc_rest(0);  /* the sensor at the full rate first (a no-op when it never rested) */
    }
    if (enc_set("outgoing.enabled", on ? "false" : "true")) {
        vp_paused = on;
        fprintf(stderr, "uhagent: main video %s (the telemetry and the controls first)\n", on ? "paused" : "back");
        if (!on) {  /* a full picture at once: the station's decoder never waits for the intra refresh's wave */
            static char buf[256];
            char *body;
            http_get(enc_host, enc_port, "/request/idr", buf, sizeof buf, 2000, &body);
        }
    }
    if (on && rest && vp_paused) enc_rest(1);
    if (!vp_paused) unlink(vp_pause_mark);  /* back on (or never paused): no mark left */
}

/* The station's pause (see VP_ST_LEASE_MS): asked = paused, told again every VP_ST_AGAIN_MS; not asked = back at once.
 * A refused pause is tried again in a second, never every 100 ms. */
static void vp_station_pause(int want, int64_t now) {
    static int64_t tried_ms = -100000;
    int was = vp_paused;
    if (!want && vp_paused) {
        vp_pause_set(0, 0);
    } else if (want && (!vp_paused ? now - tried_ms >= 1000 : now - tried_ms >= VP_ST_AGAIN_MS)) {
        tried_ms = now;
        vp_pause_set(1, 1);
        if (vp_paused && !was) vp_st_pauses++;
    }
    vp_st_now = (want ? 1 : 0) | (vp_paused ? 2 : 0);
}

static void *vp_loop(void *unused) {
    (void)unused;
    au_good_load();
    vp_paused = access(vp_pause_mark, F_OK) == 0;  /* left paused by an agent that stopped: given back below */
    int64_t pause_until = 0, skip_until = 0;
    int64_t next_second = 0;
    uint32_t seen = 0;
    int waited = 0, got_second = 0;  /* ticks with no new numbered second (rep_numbered); one came in this tick */
    int was_sel = 0;
    int64_t read_ms = -10000, floor_ms = 0;
    int mc_main = 0;                          /* the step by hand camera 2 was started beside (0 none) */
    int64_t main_ms = 0, pip_bad_ms = -1000;  /* the main video's bitrate last lowered; camera 2's last refusal */
    for (;;) {
        usleep(100 * 1000);
        int64_t now = now_ms();
        pthread_mutex_lock(&vp_lock);
        if (vp_dirty) {
            char text[VP_TABLE_MAX + 1];
            memcpy(text, vp_text, sizeof text);
            vp_dirty = 0;
            pthread_mutex_unlock(&vp_lock);
            vp_save(text);
            pthread_mutex_lock(&vp_lock);
        }
        int st_pause = vp_st_want && !boot_quiet(now) && vp_st_heard_ms >= 0 && now - vp_st_heard_ms <= VP_ST_LEASE_MS;
        if (st_pause) skip_until = now + AU_PAUSE_SKIP_MS;  /* a paused video's figures say nothing of the link */
        int sel = vp_sel, out = vp_heard_ms >= 0 && now - vp_heard_ms > VP_LINK_OUT_MS;
        if (vp_heard_ms < 0 || sel == 0 || !enc_host[0]) {
            pthread_mutex_unlock(&vp_lock);
            usb_own_tick(now, 0);
            pause_until = 0;
            if (enc_host[0]) vp_station_pause(st_pause, now);
            continue;
        }
        pthread_mutex_unlock(&vp_lock);
        usb_own_tick(now, 1);
        if ((!ap_known || !ap_size_known) && now - read_ms > 5000) { read_ms = now; vp_read_encoder(); }
        pthread_mutex_lock(&vp_lock);
        th_big_look(now);
        if (th_shared()) {  /* no levels: it is in the total */
            th_level = TH_LEVEL_TOP;
            th_back = th_main = 0;
        }
        int second = now >= next_second;
        if (second) next_second = now + 1000;
        if (second && now - floor_ms >= 10000) {
            /* Waybeam may have fallen back to the old floor (its encoder restarted): looked at every 10 s. */
            floor_ms = now;
            vp_read_floor();
            if (ap_known && ap_enc < vp_floor) ap_enc = vp_floor;
        }
        int w = 0, h = 0, fps = 0, kbps = 0;
        if (sel == 1) {
            if (!au_on || was_sel != 1) au_start(ap_known ? ap_ch : 0, ap_known ? ap_fps : 0, ap_w, ap_h);
            int fhigh = lim_max_f < fps_cap_for(ap_w, ap_h) ? lim_max_f : fps_cap_for(ap_w, ap_h);
            if (out) {
                /* No station (owner «1 А»): the lowest bitrate at once, climbing back the usual way later. */
                if (au_kbps != tot_low() || au_reason != AR_NO_STATION) {
                    au_kbps = tot_low();
                    int c = fps_ceiling(au_kbps, lim_min_f, fhigh);
                    if (au_fps > c) au_fps = c;
                    au_reason = AR_NO_STATION; au_why = 0; au_trend = 1; au_bad = au_good = 0;
                    th_outage();
                    th_level = 0;  /* the second stream at its least at once: whatever gets through is the main video */
                    au_clean_run = au_episode_short = 0;  /* a real outage: the link proves itself again */
                }
                au_gap = 1;
                au_quiet = au_figs_seen = 0;  /* figures expected again only once they come */
            } else if (au_reason == AR_NO_STATION) {
                au_reason = AR_NONE;  /* heard again: climbs back quickly to the last proven rate while the link is clean */
                au_trend = 0;
                au_fast = 1;
                au_target = au_good_k;
                au_trip = 0;
            }
            if (out) pause_until = 0;  /* no station: whatever gets through is the main video */
            if (!out && now < skip_until) {
                if (second) seen = rep_count;  /* paused or just back: the figures tell the pause, not the link */
                rep_q_n = 0;
            } else if (!out && rep_valid && rep_numbered) {
                /* Each station second once, in order, judged as soon as it comes (no wait for our own tick: never
                 * slower than before). A tick with none new: its clock is a little behind ours, so the first such
                 * tick only waits; from the second on the figures stopped (AU_QUIET_WAIT). */
                if (rep_q_n) {
                    waited = 0;
                    got_second = 1;
                    while (!au_pause_req && vp_report_next()) {
                        au_figs_seen = 1;
                        au_second(ap_w, ap_h);
                    }
                    rep_q_n = 0;  /* a pause asked: the rest tells the pause, not the link */
                    seen = rep_count;
                }
                if (second) {
                    if (!got_second && ++waited >= 2 && au_figs_seen) au_quiet_second(AR_NO_FIGURES, ap_w, ap_h);
                    got_second = 0;
                }
                if (au_pause_req) {
                    au_pause_req = 0;
                    pause_until = now + AU_PAUSE_MS;
                    skip_until = pause_until + AU_PAUSE_SKIP_MS;
                }
            } else if (!out && second) {
                if (rep_valid && rep_count != seen) {
                    seen = rep_count;
                    au_figs_seen = 1;
                    au_second(ap_w, ap_h);
                } else if (au_figs_seen) {
                    au_quiet_second(AR_NO_FIGURES, ap_w, ap_h);  /* the figures stopped: see AU_QUIET_WAIT */
                }
                if (au_pause_req) {
                    au_pause_req = 0;
                    pause_until = now + AU_PAUSE_MS;
                    skip_until = pause_until + AU_PAUSE_SKIP_MS;
                }
            }
            kbps = au_kbps; fps = au_fps;  /* the picture size stays */
            mc_main = 0;
        } else {
            au_on = 0;
            if (!usb_th_on || !pip_auto || out || !vp_slots[sel].ok) {
                mc_main = 0;
            } else if (!mc_main || vp_slots[sel].kbps > mc_main) {
                mc_start(pip_full, pip_cap_ok);
                mc_main = vp_slots[sel].kbps;
            } else {
                mc_main = vp_slots[sel].kbps;
                if (now >= skip_until && rep_valid) {  /* no figures: no climb */
                    if (rep_numbered) while (vp_report_next()) mc_second(pip_full);
                    else if (second && rep_count != seen) mc_second(pip_full);
                }
            }
            if (second) seen = rep_count;
            rep_q_n = 0;
            pause_until = 0;  /* a preset by hand: never paused */
            th_level = out ? 0 : TH_LEVEL_TOP;  /* a preset by hand: the second stream as chosen, at its least only without the station */
            vpreset p = vp_slots[sel];
            if (p.ok) {
                w = p.w; h = p.h; fps = p.fps; kbps = p.kbps;
                if (fps > fps_cap_for(w, h)) fps = fps_cap_for(w, h);  /* never more than the sensor gives */
                if (out && kbps > lim_min_k) {
                    /* No station (owner «2 Б»): the preset is lowered too and comes back as soon as it is heard. */
                    kbps = lim_min_k;
                    int c = fps_ceiling(kbps, lim_min_f, fps);
                    if (fps > c) fps = c;
                }
            }
        }
        /* The chip is hot: eased, never stopped (see HEAT_WARM_DC); two cameras on «Авто»: their total. */
        if (sel == 1) kbps = tot_heat(kbps);
        heat_cap(heat_level, sel == 1 ? tot_low() : lim_min_k, &kbps, &fps);
        int total = kbps, two = sel == 1 ? th_two(kbps) : mc_main ? mc_kbps : 0;  /* camera 2's «Авто» now (0: not on) */
        /* A firmware without «cap»: its level once, from the part itself. From the level's own (rounded) bitrate it came out
         * lower again, down to the pause (205 at 100: 51, then 0). */
        int by_level = two ? two_level(two) : th_level;
        if (sel == 1 && two && !pip_cap_ok) two = by_level ? pip_full >> (TH_LEVEL_TOP - by_level) : two;
        if (sel == 1 && two) {
            kbps = total - two;
            if (kbps > one_high()) kbps = one_high();
            if (kbps < lim_min_k) kbps = lim_min_k;
        }
        was_sel = sel;
        vp_out = out;
        pthread_mutex_unlock(&vp_lock);
        if (second) share_pct = vp_share();
        int ch = (int)((int64_t)kbps * (100 - share_pct) / 100), enc = ch;
        if (kbps && (usb_th_on || (pip_there && pip_cap_ok))) {
            /* Camera 2's part, told to it before its stream starts too, so it never starts with a burst. */
            int full = pip_full, is_auto = pip_auto, has_cap = pip_cap_ok, level = th_level, cap = full;
            if (is_auto) {
                cap = two ? two : MC_START > two_low() ? MC_START : two_low();
                if (full > 0 && cap > full) cap = full;
                level = has_cap ? TH_LEVEL_TOP : by_level;
            }
            if (cap < TH_LEAST) cap = TH_LEAST;
            if (out) { cap = TH_LEAST; level = has_cap && is_auto ? TH_LEVEL_TOP : 0; }
            int due = th_sent < 0 || now - th_sent_ms >= 5000;  /* said again: the firmware forgets it (its restart, 15 s) */
            if (has_cap && is_auto && usb_th_on) {
                int wait = (ch > vp_floor ? ch : vp_floor) < ap_enc || now - main_ms < TH_HOLD_MS;
                cap = th_cap_next(cap, th_cap, wait, full, due);
            }
            if (!has_cap) cap = 0;
            if ((due || level != th_sent || cap != th_cap) && now - pip_bad_ms >= 1000) {
                char path[48], *body;
                static char tb[2048];
                if (cap) snprintf(path, sizeof path, "/api/v1/pip?level=%d&cap=%d", level, cap);
                else snprintf(path, sizeof path, "/api/v1/pip?level=%d", level);
                if (http_get(enc_host, enc_port, path, tb, sizeof tb, 1000, &body) == 200) {
                    if (cap < th_cap) th_cap_ms = now;
                    th_sent = level;
                    th_cap = cap;
                    th_sent_ms = now;
                } else {
                    pip_bad_ms = now;
                }
            }
            /* Up only after camera 2 has lowered (a swap). */
            if (sel == 1 && two && has_cap && ap_known && enc > ap_enc && (cap < th_cap || now - th_cap_ms < TH_HOLD_MS))
                enc = ap_enc;
        } else {
            th_sent = -1;
            th_cap = 0;
        }
        if (st_pause) {
            vp_station_pause(1, now);
            continue;  /* nothing to the paused encoder: the preset is applied when the video is back */
        }
        if (vp_st_now) vp_station_pause(0, now);  /* the station's pause ended: back at once, then «Авто»'s own */
        if ((now < pause_until) != vp_paused) vp_pause_set(now < pause_until, 0);  /* a refusal: again in 100 ms */
        if (second && !vp_paused) fps_watch();  /* a paused (resting) video's frames say nothing */
        if (!kbps) continue;  /* an empty slot: the encoder keeps what it has */
        int mine = share_pct ? (int)((int64_t)enc * 100 / (100 - share_pct)) : enc;  /* the main video's own, as it is told */
        if (enc == ch) mine = kbps;
        if (sel == 1) {  /* the frames go with what the main video really gets */
            int c = fps_ceiling(mine, lim_min_f, fps);
            if (fps > c) fps = c;
        }
        if (enc < vp_floor) enc = vp_floor;  /* the encoder gives no less (see VP_ENC_FLOOR_OLD) */
        char v[32];
        int ok = 1, idr = 0;
        if (w && h && ap_size_known && (w != ap_w || h != ap_h)) {
            /* Waybeam restarts itself to take it (see ap_size_known): kept as set even if what follows fails meanwhile. */
            snprintf(v, sizeof v, "%dx%d", w, h);
            if (enc_set("video0.size", v)) { ap_w = w; ap_h = h; idr = 1; } else ok = 0;
        }
        if (ok && fps && (!ap_known || fps != ap_fps)) {
            snprintf(v, sizeof v, "%d", fps);
            if (enc_set("video0.fps", v)) {
                ap_fps = vp_check_fps(fps, w ? w : ap_w, h ? h : ap_h);  /* what it really delivers (the sensor) */
                idr = 1;
            } else ok = 0;
        }
        int qp = enc < VP_LOW_QP_BELOW ? VP_LOW_MAX_QP : 0;
        static int64_t qp_tried_ms = -100000;
        if (ok && qp != ap_qp && now - qp_tried_ms >= 10000) {
            /* Before the bitrate goes down (no overshoot meanwhile); a refusal is tried again in 10 s, never blocks. */
            snprintf(v, sizeof v, "%d", qp);
            if (enc_set("video0.max_qp", v)) ap_qp = qp;
            else qp_tried_ms = now;
        }
        if (ok && (!ap_known || enc != ap_enc)) {
            snprintf(v, sizeof v, "%d", enc);
            if (enc_set("video0.bitrate", v)) {
                if (enc < ap_enc) main_ms = now_ms();
                ap_enc = enc;
                if (enc < VP_ENC_FLOOR_OLD) {
                    /* Our Waybeam notes a refused low rate before it answers: then it runs at the old floor. */
                    vp_read_floor();
                    if (ap_enc < vp_floor) ap_enc = vp_floor;
                }
            } else ok = 0;
        }
        if (ok) {
            ap_kbps = mine;
            ap_ch = total;
            ap_known = 1;
            if (idr) {
                char *body;
                static char buf[512];
                http_get(enc_host, enc_port, "/request/idr", buf, sizeof buf, 1000, &body);
            }
        }
        ap_failed = !ok;
        if (!ok) usleep(900 * 1000);  /* the encoder did not take it: tried again a second later */
    }
    return NULL;
}

/* The presets block of a status request (values 2…10), from a station that keeps its presets on the camera. */
static void vp_request(const uint8_t *v, int count, int64_t now) {
    if (count < 11) return;
    int sel = v[4] | v[5] << 8;
    if (sel > VP_OWN) return;
    int loss = v[6] | v[7] << 8, jitter = v[8] | v[9] << 8, ping = v[10] | v[11] << 8, flags = v[12] | v[13] << 8;
    int kbps = v[14] | v[15] << 8, fps = v[16] | v[17] << 8, w = v[18] | v[19] << 8, h = v[20] | v[21] << 8;
    pthread_mutex_lock(&vp_lock);
    vp_sel = sel;
    vp_heard_ms = now;
    th_big_heard_ms = flags & 8 ? now : -1;  /* bit 3: camera 2 is on the pilot's full screen (never kept) */
    rep_valid = flags & 1;
    rep_numbered = (flags & 4) != 0;
    if (!rep_valid) {
        rep_lost = (flags & 2) != 0;
        rep_last_no = -1;
    } else if (rep_numbered) {
        vp_report_numbered(flags >> 8 & 0xFF, loss, jitter, ping == 0xFFFF ? -1 : ping, (flags & 2) != 0);
    } else {
        rep_lost = (flags & 2) != 0;
        rep_loss100 = loss; rep_jitter = jitter; rep_ping = ping == 0xFFFF ? -1 : ping;
        rep_count++;
    }
    if (sel == VP_OWN)
        vp_slots[VP_OWN] = (vpreset){kbps >= 100 && fps >= 1 && fps <= 120 && w >= 160 && h >= 120, w, h, fps, kbps};
    pthread_mutex_unlock(&vp_lock);
}

/* The block in the status answer (little endian, after the /metrics lines): table id(u32) number(u8) flags(u8: bit 0
 * the encoder's values known, bit 1 no station for a while, bit 2 the encoder refused the last change) width(u16)
 * height(u16) fps(u8) kbps(u16, the pilot's, before the spares) enc_kbps(u16: the encoder's real rate, never under
 * the image's floor, see VP_ENC_FLOOR_OLD) share(u8 %) reason(u8) why(u8: bit 0
 * ping, bit 1 losses, bit 2 uneven) trend(u8: 1 down, 2 up). */
#define VP_BLOCK 19
static void vp_block(uint8_t *r) {
    pthread_mutex_lock(&vp_lock);
    memcpy(r, &vp_id, 4);
    r[4] = (uint8_t)vp_sel;
    r[5] = (uint8_t)((ap_known ? 1 : 0) | (vp_out ? 2 : 0) | (ap_failed ? 4 : 0));
    r[6] = ap_w & 0xff; r[7] = ap_w >> 8; r[8] = ap_h & 0xff; r[9] = ap_h >> 8;
    r[10] = (uint8_t)ap_fps;
    r[11] = ap_kbps & 0xff; r[12] = (ap_kbps >> 8) & 0xff;
    r[13] = ap_enc & 0xff; r[14] = (ap_enc >> 8) & 0xff;
    r[15] = (uint8_t)share_pct;
    r[16] = (uint8_t)(vp_sel == 1 ? au_reason : 0);
    r[17] = (uint8_t)(vp_sel == 1 ? au_why : 0);
    r[18] = (uint8_t)(vp_sel == 1 ? au_trend : 0);
    pthread_mutex_unlock(&vp_lock);
}

/* ---- Finding the station again (owner 2026-12-11, «завжди відновлюватись», item 2) -------------------------------
 * The agent remembers the last few addresses the station's SIGNED status requests came from (its LAN address, its
 * WireGuard address, its IPv6 address: one per path, the oldest replaced). When none came for CALL_AFTER_MS, it calls
 * the station on every one of them, once a second (every CALL_SLOW_MS after a minute), with a signed «hello» (type
 * 0x86, below): the station hears the camera on whichever path still works, from whatever address the camera has
 * now, and moves its requests there. Paths that are not in use get a hello every KEEP_EVERY_MS anyway, so a router's
 * or Starlink's NAT keeps them open. A hello carries nothing that changes anything: the session key signs it, so only
 * the station that holds the key believes it, and a copy played back later only says «I was alive».
 *
 * Video follows the station (value 12 of a status request: the station's video port; 0 or absent = never): Waybeam's
 * one destination is re-pointed to udp://<the address that signed request came from>:<port> through its own API on
 * the camera, at once, then a full frame is asked. The station sends the port only on requests that go the way the
 * pilot chose for the video (LAN, WireGuard, IPv6), never on a probe of another path: the pilot's type never changes
 * by itself (owner 2026-12-08). Only a request that passed the tag and the sequence check gets here: an unsigned or
 * replayed packet never moves the video. Feature level ROAM_LEVEL in the line «uh_roam» (protocol stays v5: old
 * stations and agents keep working with each other). */
#define ROAM_PATHS 4
#define CALL_AFTER_MS 2000
#define CALL_EVERY_MS 1000
#define CALL_SLOW_AFTER_MS 60000
#define CALL_SLOW_MS 5000
#define KEEP_EVERY_MS 10000
#define FOLLOW_RETRY_MS 2000
#define FOLLOW_MAX 80
typedef struct {
    struct sockaddr_storage a;
    socklen_t len;
    int64_t heard_ms;
} roam_path;
static roam_path roam[ROAM_PATHS];
static int roam_n = 0;
static int64_t roam_heard_ms = -1, roam_call_ms = -1, roam_keep_ms = -1;
static int64_t tape_quiet_s(void) { return roam_heard_ms < 0 ? -1 : (now_ms() - roam_heard_ms) / 1000; }
static uint32_t roam_hello_seq = 0;

static int same_path(const struct sockaddr_storage *x, const struct sockaddr_storage *y) {
    if (x->ss_family != y->ss_family) return 0;
    if (x->ss_family == AF_INET6) {
        const struct sockaddr_in6 *a = (const void *)x, *b = (const void *)y;
        return a->sin6_port == b->sin6_port && !memcmp(&a->sin6_addr, &b->sin6_addr, sizeof a->sin6_addr);
    }
    const struct sockaddr_in *a = (const void *)x, *b = (const void *)y;
    return a->sin_port == b->sin_port && a->sin_addr.s_addr == b->sin_addr.s_addr;
}

static void roam_note(const struct sockaddr_storage *from, socklen_t len, int64_t now) {
    int at = -1, oldest = 0;
    for (int i = 0; i < roam_n; i++) {
        if (same_path(&roam[i].a, from)) at = i;
        if (roam[i].heard_ms < roam[oldest].heard_ms) oldest = i;
    }
    if (at < 0) at = roam_n < ROAM_PATHS ? roam_n++ : oldest;
    memcpy(&roam[at].a, from, sizeof roam[at].a);
    roam[at].len = len;
    roam[at].heard_ms = now;
    roam_heard_ms = now;
}

/* Hello (little endian): "UH" version 0x86 seq(u32, its own) uptime(u32 s) silent(u32 ms since the station's last
 * signed request, 0xFFFFFFFF never) state(u8) control(u8), then the tag. */
static void roam_hello(int sock, const roam_path *p, int64_t now) {
    uint8_t r[18 + MAC_LEN], tag[32];
    int64_t quiet = roam_heard_ms < 0 ? -1 : now - roam_heard_ms;
    uint32_t q = quiet < 0 || quiet > 0xFFFFFFFELL ? 0xFFFFFFFFu : (uint32_t)quiet, up = uptime_s;
    r[0] = 'U'; r[1] = 'H'; r[2] = VERSION; r[3] = 0x86;
    roam_hello_seq++;
    memcpy(r + 4, &roam_hello_seq, 4);
    memcpy(r + 8, &up, 4);
    memcpy(r + 12, &q, 4);
    r[16] = (uint8_t)state_at(now);
    r[17] = (uint8_t)control;
    hmac_sha256(r, 18, tag);
    memcpy(r + 18, tag, MAC_LEN);
    if (sendto(sock, r, sizeof r, MSG_DONTWAIT, (const struct sockaddr *)&p->a, p->len) == (ssize_t)sizeof r) roam_hellos++;
}

static void roam_tick(int sock, int64_t now) {
    if (!have_key || !roam_n) return;
    int64_t quiet = now - roam_heard_ms;
    if (quiet >= CALL_AFTER_MS) {
        int64_t every = quiet >= CALL_SLOW_AFTER_MS ? CALL_SLOW_MS : CALL_EVERY_MS;
        if (roam_call_ms >= 0 && now - roam_call_ms < every) return;
        roam_call_ms = now;
        for (int i = 0; i < roam_n; i++) roam_hello(sock, &roam[i], now);
        return;
    }
    roam_call_ms = -1;  /* the next silence calls at once */
    if (roam_keep_ms >= 0 && now - roam_keep_ms < KEEP_EVERY_MS) return;
    roam_keep_ms = now;
    for (int i = 0; i < roam_n; i++)
        if (now - roam[i].heard_ms >= KEEP_EVERY_MS) roam_hello(sock, &roam[i], now);  /* the paths not in use */
}

/* Video follows the station: Waybeam's destination set in a thread of its own (the 50 Hz loop and the encoder bridge
 * never wait for it). follow_done = what Waybeam took last; a failure is tried again FOLLOW_RETRY_MS later. */
static pthread_mutex_t follow_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t follow_cond;  /* by the monotonic clock (follow_init): the camera's own one jumps after a boot */
static char follow_want[FOLLOW_MAX] = "", follow_done[FOLLOW_MAX] = "";
static int follow_busy = 0;
static int64_t follow_fail_ms = -1;
/* The pilot's video is the pilot's (owner 2026-12-31: «коли летить якась станція, ніяка інша не може перебити її
 * відео»): another station may still write its own address into Waybeam over SSH (2.1.53 did so at its start: 37 s
 * without a picture on the flying one). While the pilot asks for the video to follow it (heard within
 * FOLLOW_KEEP_MS), what Waybeam really has is read once in FOLLOW_LOOK_MS and put back. */
#define FOLLOW_LOOK_MS 1000
#define FOLLOW_KEEP_MS 3000
static int64_t follow_keep_ms = -1;  /* the pilot's last request that asked for it; -1: it does not follow now */

static void follow_drop(void) {
    pthread_mutex_lock(&follow_lock);
    follow_keep_ms = -1;
    pthread_mutex_unlock(&follow_lock);
}

/* The station pushes the video itself now (a path the agent does not follow), or the pilot changed: not put back. Nor by
 * the image's own agent while it does not know who flies (boot_unknown). */
static int follow_kept(int64_t now) {
    return !boot_unknown() && follow_done[0] && follow_keep_ms >= 0 && now - follow_keep_ms <= FOLLOW_KEEP_MS;
}

static int enc_get_buf(const char *key, char *out, size_t cap, char *buf, size_t bufcap);

static void url_escape(const char *in, char *out, size_t cap) {
    size_t o = 0;
    for (; *in && o + 4 < cap; in++) {
        unsigned char c = (unsigned char)*in;
        if (isalnum(c) || c == '.' || c == '-') out[o++] = (char)c;
        else o += (size_t)snprintf(out + o, cap - o, "%%%02X", c);
    }
    out[o] = 0;
}

static void follow_init(void) {
    pthread_condattr_t by;
    pthread_condattr_init(&by);
    pthread_condattr_setclock(&by, CLOCK_MONOTONIC);
    pthread_cond_init(&follow_cond, &by);
    pthread_condattr_destroy(&by);
}

static void *follow_loop(void *unused) {
    (void)unused;
    static char buf[2048];
    for (;;) {
        char want[FOLLOW_MAX], esc[3 * FOLLOW_MAX], path[4 * FOLLOW_MAX];
        pthread_mutex_lock(&follow_lock);
        if (!follow_busy) {
            struct timespec until;
            clock_gettime(CLOCK_MONOTONIC, &until);
            until.tv_sec += FOLLOW_LOOK_MS / 1000;
            pthread_cond_timedwait(&follow_cond, &follow_lock, &until);
        }
        int asked = follow_busy, kept = follow_kept(now_ms());
        memcpy(want, asked ? follow_want : follow_done, sizeof want);
        pthread_mutex_unlock(&follow_lock);
        if (!asked) {
            char has[FOLLOW_MAX];
            if (!kept || enc_get_buf("outgoing.server", has, sizeof has, buf, sizeof buf) < 0 ||
                strncmp(has, "udp://", 6) || !strcmp(has, want))
                continue;
            /* Asked again under the lock: the pilot may have changed or gone another way while Waybeam answered. */
            pthread_mutex_lock(&follow_lock);
            int still = !follow_busy && follow_kept(now_ms()) && !strcmp(want, follow_done);
            if (still) {
                memcpy(follow_want, want, sizeof follow_want);
                follow_busy = 1;
            }
            pthread_mutex_unlock(&follow_lock);
            if (!still) continue;
            fprintf(stderr, "uhagent: the video was moved to %s, back to the pilot %s\n", has, want);
        }
        url_escape(want, esc, sizeof esc);
        snprintf(path, sizeof path, "/api/v1/set?outgoing.server=%s&outgoing.enabled=true", esc);
        char *body;
        int status = http_get(enc_host, enc_port, path, buf, sizeof buf, 3000, &body);
        int ok = status == 200 && (strstr(body, "\"ok\":true") || strstr(body, "\"ok\": true")) &&
                 !strstr(body, "reinit_pending");
        if (ok) http_get(enc_host, enc_port, "/request/idr", buf, sizeof buf, 2000, &body);
        pthread_mutex_lock(&follow_lock);
        if (ok) {
            memcpy(follow_done, want, sizeof follow_done);
            roam_follows++;
            follow_fail_ms = -1;
        } else {
            follow_fails++;
            follow_fail_ms = now_ms();
        }
        follow_busy = 0;
        pthread_mutex_unlock(&follow_lock);
    }
    return NULL;
}

static void follow_request(const struct sockaddr_storage *from, int vport, int64_t now) {
    if (!enc_host[0] || vport <= 0 || vport > 65535) return;
    char ip[INET6_ADDRSTRLEN] = "", want[FOLLOW_MAX];
    if (from->ss_family == AF_INET6) {
        const struct sockaddr_in6 *a = (const void *)from;
        if (IN6_IS_ADDR_V4MAPPED(&a->sin6_addr)) {
            inet_ntop(AF_INET, a->sin6_addr.s6_addr + 12, ip, sizeof ip);
            snprintf(want, sizeof want, "udp://%s:%d", ip, vport);
        } else {
            if (IN6_IS_ADDR_LINKLOCAL(&a->sin6_addr)) return;  /* needs a scope Waybeam cannot be given */
            inet_ntop(AF_INET6, &a->sin6_addr, ip, sizeof ip);
            snprintf(want, sizeof want, "udp://[%s]:%d", ip, vport);
        }
    } else if (from->ss_family == AF_INET) {
        inet_ntop(AF_INET, &((const struct sockaddr_in *)from)->sin_addr, ip, sizeof ip);
        snprintf(want, sizeof want, "udp://%s:%d", ip, vport);
    } else {
        return;
    }
    if (!ip[0]) return;
    pthread_mutex_lock(&follow_lock);
    follow_keep_ms = now;
    if (!follow_busy && strcmp(want, follow_done) &&
        (follow_fail_ms < 0 || now - follow_fail_ms >= FOLLOW_RETRY_MS || strcmp(want, follow_want))) {
        memcpy(follow_want, want, sizeof follow_want);
        follow_busy = 1;
        pthread_cond_signal(&follow_cond);
    }
    pthread_mutex_unlock(&follow_lock);
}

/* Type 6, the zone's target: values x y (0..10000 of the main picture) vx vy (int16, units a second) flags (bit 0:
 * forget the target; bit 1: the camera captures the object at x, y itself on the frame the pilot saw `age` ms ago —
 * value 6; bit 2: a capture may come, keep the newest frames), a sequence of its own. Sent to uh_zone at once, never
 * waited for (MSG_DONTWAIT, loopback). Its answers (the camera's tracker) go back to where this came from. */
static void zone_forward(uint32_t seq, const uint8_t *v, int count, struct sockaddr_storage *from, socklen_t fromlen) {
    if (zone_sock < 0 || count < 5) { rejected++; return; }
    if (seq <= zone_seq) { zone_old++; return; }
    zone_seq = seq;
    memcpy(&trk_to, from, sizeof trk_to);
    trk_tolen = fromlen;
    unsigned x = (unsigned)(v[0] | v[1] << 8), y = (unsigned)(v[2] | v[3] << 8);
    int vx = (int16_t)(v[4] | v[5] << 8), vy = (int16_t)(v[6] | v[7] << 8), flags = v[8] | v[9] << 8;
    unsigned age = count >= 6 ? (unsigned)(v[10] | v[11] << 8) : 0;
    if (x > 10000) x = 10000;
    if (y > 10000) y = 10000;
    char q[96];
    int n;
    if (flags & 1) n = snprintf(q, sizeof q, "off=1");
    else if (flags & 2) n = snprintf(q, sizeof q, "lock=1&x=%u&y=%u&age=%u", x, y, age);
    else if ((flags & 4) && x == 0 && y == 0 && vx == 0 && vy == 0) n = snprintf(q, sizeof q, "arm=1");
    else n = snprintf(q, sizeof q, "x=%u&y=%u&vx=%d&vy=%d%s", x, y, vx, vy, (flags & 4) ? "&arm=1" : "");
    if (sendto(zone_sock, q, (size_t)n, MSG_DONTWAIT, (struct sockaddr *)&zone_to, sizeof zone_to) == n) zone_fwd++;
}

/* uh_zone's tracker line → the pilot's station: "UH" version 0x86 seq(u32) len(u16) the line, tagged with the pilot's
 * key (only the pilot steers the target; its station shows the camera's box). */
static void trk_pass(int sock) {
    uint8_t line[96], r[10 + sizeof line + MAC_LEN], tag[32];
    struct sockaddr_in src;
    socklen_t sl = sizeof src;
    int n = (int)recvfrom(zone_sock, line, sizeof line, MSG_DONTWAIT, (struct sockaddr *)&src, &sl);
    if (n <= 0 || !trk_tolen) return;
    if (src.sin_addr.s_addr != zone_to.sin_addr.s_addr || src.sin_port != zone_to.sin_port) return;
    r[0] = 'U'; r[1] = 'H'; r[2] = VERSION; r[3] = 0x86;
    trk_seq++;
    memcpy(r + 4, &trk_seq, 4);
    r[8] = (uint8_t)n; r[9] = 0;
    memcpy(r + 10, line, (size_t)n);
    hmac_sha256k(slots[pilot].key, r, 10 + (size_t)n, tag);
    memcpy(r + 10 + n, tag, MAC_LEN);
    if (sendto(sock, r, 10 + (size_t)n + MAC_LEN, MSG_DONTWAIT, (struct sockaddr *)&trk_to, trk_tolen) > 0) trk_fwd++;
}

/* Packet: "UH" version type(1 = channels, 2 = status, 3 = encoder request, 4 = MSP questions, 5 = video presets,
 * 6 = the zone's target with its own sequence, 7 = the pilot offers the drone to a reader (its id as text; none = the
 * offer taken back), 8 = a reader takes the drone (only when pilot_left), 9 = a reader opened its flight while the pilot
 * sits on its home screen (pilot_home; older agents ignore it), 10 = a reader
 * accepts the drone offered to it (8, 9 and 10 carry its own hold time, as values 11 and 13 of a status request; an older
 * station: no values), 11 = the controls to the agent the image started at boot). Every station tags with its own slot's key; only the pilot's 1, 3, 4, 5, 6 and
 * the settings in its status requests are taken.
 * seq(u32 LE) count(u8) count*u16 LE, then HMAC-SHA256(key, everything before) cut to 16 bytes. A status request
 * carries the spares for the video in % (0 = none) and (v5) bit 0 of a second value: send the flight controller's
 * data; a station that keeps its presets on the camera adds values 2…10: the preset's number, losses (×100 %),
 * uneven arrival (ms), ping (ms, 0xFFFF unknown), flags (bit 0 the figures are measured, bit 1 the video is lost)
 * and the pilot's own kbps, fps, width, height (number 11), then (value 11) the hold time in ms. Video presets: their table as text (up to 255 values). An encoder request
 * carries its path as bytes (two per value, NUL-padded). MSP questions carry the command ids. */
/* ---- Pilot and readers (see struct slot) ---- */
static int slot_of(const char *id) {
    for (int i = 0; i < SLOT_MAX; i++)
        if (slots[i].used && !strcmp(slots[i].id, id)) return i;
    return -1;
}

/* b, count: the new pilot's claim. Its hold time comes with it: its first full status request, which says it too, goes only
 * after it has read that the drone is its own (0.5 s and more, never while the camera's answers do not reach it), and
 * its channels go from the first moment. Not said = a short one until that request. */
static void pilot_to(int s, const char *why, const uint8_t *b, int count) {
    if (s == pilot || s < 0 || !slots[s].used) return;
    fprintf(stderr, "uhagent: pilot %s -> %s (%s)\n", slots[pilot].used ? slots[pilot].id : "-", slots[s].id, why);
    /* The channels kept are the former pilot's (after two changes without channels: still the first one's), see state_at. */
    (void)state_at(now_ms());
    if (hold_cap_ms < 0) hold_cap_ms = hold_ms;
    if (count >= 1)
        hold_ms = hold_of(b[9] | b[10] << 8, count >= 2 ? (int64_t)(b[11] | b[12] << 8) * 100 : -1);
    else if (hold_ms > HOLD_UNSAID_MS)
        hold_ms = HOLD_UNSAID_MS;
    pilot = s;
    if (count >= 1) held_own();
    offer_to = -1;
    pilot_changes++;
    /* The new pilot was silent as a pilot until now: its silence counts from here (no takeover right after). */
    slots[s].heard_ms = steer_ms = pilot_asked_ms = now_ms();
    steered = control || control_cap;
    follow_drop();  /* the video goes where the new one is: never back to the former pilot */
    pthread_mutex_lock(&vp_lock);
    vp_st_want = 0;  /* the former pilot's home screen paused it */
    pthread_mutex_unlock(&vp_lock);
    /* The old pilot's paths are not this one's: the hellos (signed with the pilot's key) go only where it was heard. */
    roam_n = 0;
}

/* Another station may take the drone: the pilot's station is wholly silent for takeover_ms (its PC or its internet is
 * gone), or it is on the line and no channels came from it for as long (a dead radio, «Вийти» in the air). A pilot that never steered through this agent may fly with a radio of its own (its receiver may say nothing of
 * itself), or the agent steers nothing at all (the status-only one the image starts): there only the silence counts. */
static int pilot_left(int64_t now) {
    return !slots[pilot].used || now - slots[pilot].heard_ms >= takeover_ms ||
           (steered && now - steer_ms >= takeover_ms);
}

/* Nobody flies: the last the pilot's station said is that it sits on its home screen (it asks for the video's pause: no
 * flight open, no camera ⚙, not left with the drone maybe in the air; closed since or not), the controls are off and
 * the drone is known disarmed, or this camera has no flight controller at all. A station closed straight from its flight
 * screen never said so: wholly silent for takeover_ms counts too, but only with a drone KNOWN disarmed. The station that opens its flight then
 * is the pilot (owner 2026-12-31): the first one wins, the pause it goes by ends in pilot_to. */
static int pilot_home(int64_t now) {
    pthread_mutex_lock(&vp_lock);
    int home = !slots[pilot].used || vp_st_want;
    pthread_mutex_unlock(&vp_lock);
    if (control) return 0;
    int armed = armed_now(now);
    if (armed == 0) return home || now - slots[pilot].heard_ms >= takeover_ms;
    return home && armed < 0 && !port[0] && !rc_path[0];
}

/* A reader's read-only questions are taken: the pilot, who asks them for everybody, fell silent or stopped steering (a
 * reader must see the drone's state before it may take it, and until then). A pilot that steered and stopped may ask on
 * for a part only, so its questions do not keep the reader's out: the arm state and the channels must not go stale in
 * those 20 s. One that never steered here loses the drone by silence alone: while it asks, nobody else needs to. */
static int pilot_quiet(int64_t now) {
    int limit = takeover_ms / 6;  /* 3.3 s (the station: READER_ASK_S) */
    return !slots[pilot].used || now - slots[pilot].heard_ms >= limit ||
           (now - steer_ms >= limit && (steered || now - pilot_asked_ms >= limit));
}

/* This start's own number: 16 random bytes; this early in a boot the pool may still be poor, so the clocks and the
 * kernel's own name of this boot go in beside it. */
static void start_begin(void) {
    uint8_t seed[32 + 16 + 40] = {0}, mixed[32];
    static const uint8_t label[KEY_LEN] = "uh-start-number";
    FILE *f = fopen("/dev/urandom", "r");
    size_t got = f ? fread(seed, 1, 32, f) : 0;
    if (f) fclose(f);
    int64_t us = now_us();
    struct timespec wall;
    clock_gettime(CLOCK_REALTIME, &wall);
    memcpy(seed + 32, &us, sizeof us);
    int64_t ns = (int64_t)wall.tv_sec * 1000000000LL + wall.tv_nsec;
    memcpy(seed + 40, &ns, sizeof ns);
    f = fopen("/proc/sys/kernel/random/boot_id", "r");
    if (f) { if (fread(seed + 48, 1, 36, f) < 1) seed[48] = 0; fclose(f); }
    if (got != 32) return;  /* no number: nobody is fresh, the keys as they are (never a number that could repeat) */
    hmac_sha256k(label, seed, sizeof seed, mixed);
    for (int i = 0; i < TAKE_NONCE; i++) snprintf(start_nonce + 2 * i, 3, "%02x", mixed[i]);
}

/* This station said start=1: from here its packets are taken with this start's own key. */
static void slot_fresh(struct slot *sl) {
    uint8_t msg[8 + 2 * TAKE_NONCE], out[32];
    if (!start_nonce[0]) return;
    memcpy(msg, "uh-start", 8);
    memcpy(msg + 8, start_nonce, 2 * TAKE_NONCE);
    memcpy(sl->base, sl->key, KEY_LEN);
    hmac_sha256k(sl->base, msg, sizeof msg, out);
    memcpy(sl->key, out, KEY_LEN);
    sl->fresh = 1;
}

/* The station of slot s is forgotten (see struct slot). 1 = done (or there was no such station), 0 = not now. */
static int slot_forget(int s, int64_t now) {
    if (s < 0 || !slots[s].used) return 1;
    if (s == pilot) {
        int armed = armed_now(now);
        /* Not now: the file stays, and the flight controller's next «disarmed» is acted on at once (forget_waits).
         * Also when his channels came after it last spoke: he may have armed since, so only its word of this very
         * pass frees the slot. */
        if (armed == 1 || (armed < 0 && control && last_frame_ms >= 0) ||
            (control && last_frame_ms > armed_ms && !armed_sure)) {
            forget_waits = 1;
            return 0;
        }
        /* No pilot from here: nothing goes to the flight controller, and a reader may take the drone at once. */
        if (control_cap) control = 0;
        last_frame_ms = -1;
        ch_count = 0;
        roam_n = 0;
        trk_tolen = 0;
        take_nonce[0] = 0;
        pilot_changes++;
    }
    if (s == offer_to || s == pilot) offer_to = -1;
    fprintf(stderr, "uhagent: station %s forgotten\n", slots[s].id);
    memset(&slots[s], 0, sizeof slots[s]);
    return 1;
}

/* «Let in» (a key file, or the config this agent was started with) and «gone» may both wait in keys_dir, written while no
 * agent ran: of the two words about one station the later one counts. The other kind's files that name it (id, or its
 * place in the group) and are older than `at` go. A «gone» of the same moment stays. */
static void older_word(const char *id, const char *node, const struct timespec *at, int gone) {
    DIR *d = opendir(keys_dir);
    if (!d) return;
    struct dirent *e;
    while ((e = readdir(d))) {
        size_t nl = strlen(e->d_name);
        if (e->d_name[0] == '.' || (nl >= 4 && !strcmp(e->d_name + nl - 4, ".tmp"))) continue;
        char path[400], line[256], who[SLOT_ID + 1];
        int is_gone = 0, named = 0;
        struct stat st;
        snprintf(path, sizeof path, "%s/%s", keys_dir, e->d_name);
        FILE *f = fopen(path, "r");
        if (!f) continue;
        int known = fstat(fileno(f), &st) == 0;
        while (fgets(line, sizeof line, f)) {
            char *v = strchr(line, '=');
            if (!v) continue;
            *v++ = 0;
            v[strcspn(v, "\r\n")] = 0;
            if (!strcmp(line, "gone")) is_gone = 1;
            else if (strcmp(line, "id") && strcmp(line, "node")) continue;
            who[0] = 0;
            slot_id(who, v);
            if (who[0] && (!strcmp(who, id) || !strcmp(who, node))) named = 1;
        }
        fclose(f);
        if (known && named && is_gone == gone &&
            (st.st_mtim.tv_sec < at->tv_sec ||
             (st.st_mtim.tv_sec == at->tv_sec && st.st_mtim.tv_nsec < at->tv_nsec))) unlink(path);
    }
    closedir(d);
}

/* A station's key file in keys_dir: id=<hex>, key=<32 hex>, name=<text>, start=1 (see struct slot); read once and
 * deleted. Or «gone=<id>»: that station is forgotten (slot_forget). A new id takes a free
 * slot (none free: the reader heard longest ago gives its slot up); a known id gets its new key and its numbers start
 * again (that station started again) — never the pilot's: the pilot's key changes only with the agent. */
static void keys_take(int64_t now) {
    forget_waits = 0;
    DIR *d = opendir(keys_dir);
    if (!d) return;
    struct dirent *e;
    while ((e = readdir(d))) {
        /* A file still being written («<name>.tmp», renamed when whole) is its writer's: never read, never deleted. */
        size_t nl = strlen(e->d_name);
        if (e->d_name[0] == '.' || (nl >= 4 && !strcmp(e->d_name + nl - 4, ".tmp"))) continue;
        char path[400], line[256], id[SLOT_ID + 1] = "", name[SLOT_NAME + 1] = "", gone[SLOT_ID + 1] = "";
        char node[SLOT_ID + 1] = "";
        uint8_t k[KEY_LEN];
        int have = 0, fresh = 0;
        struct stat st = {0};
        snprintf(path, sizeof path, "%s/%s", keys_dir, e->d_name);
        FILE *f = fopen(path, "r");
        if (f) {
            if (fstat(fileno(f), &st) != 0) memset(&st, 0, sizeof st);
            while (fgets(line, sizeof line, f)) {
                char *v = strchr(line, '=');
                if (!v) continue;
                *v++ = 0;
                v[strcspn(v, "\r\n")] = 0;
                if (!strcmp(line, "key")) have = parse_key(v, k);
                else if (!strcmp(line, "id")) slot_id(id, v);
                else if (!strcmp(line, "node")) slot_id(node, v);
                else if (!strcmp(line, "name")) slot_name(name, v);
                else if (!strcmp(line, "start")) fresh = atoi(v) == 1;
                else if (!strcmp(line, "gone")) slot_id(gone, v);
            }
            fclose(f);
        }
        if (gone[0]) {
            older_word(gone, gone, &st.st_mtim, 0);
            /* by the id it gave itself or by its place in the group: the camera knows a station by the second */
            int all = slot_forget(slot_of(gone), now);
            for (int i = 0; i < SLOT_MAX; i++)
                if (slots[i].used && slots[i].node[0] && !strcmp(slots[i].node, gone) && !slot_forget(i, now)) all = 0;
            if (all) unlink(path);  /* not now (the pilot, armed): looked at again */
            continue;
        }
        unlink(path);
        if (!have || !id[0]) continue;
        older_word(id, node, &st.st_mtim, 1);
        int s = slot_of(id);
        if (s >= 0 && s == pilot) {
            if (node[0]) snprintf(slots[s].node, sizeof slots[s].node, "%s", node);
            continue;
        }
        if (s < 0) {
            /* A free slot, the pilot's own last (a station that lands there is the pilot); none free: the reader
             * heard longest ago gives its slot up. */
            int64_t oldest = now + 1;
            for (int i = 0; i < SLOT_MAX && s < 0; i++)
                if (!slots[i].used && i != pilot) s = i;
            if (s < 0 && !slots[pilot].used) s = pilot;
            for (int i = 0; i < SLOT_MAX && (s < 0 || oldest <= now); i++) {
                if (i == pilot || i == offer_to || slots[i].heard_ms >= oldest) continue;
                oldest = slots[i].heard_ms;
                s = i;
            }
            if (s < 0) continue;
        }
        memset(&slots[s], 0, sizeof slots[s]);
        memcpy(slots[s].key, k, KEY_LEN);
        if (fresh) slot_fresh(&slots[s]);
        snprintf(slots[s].id, sizeof slots[s].id, "%s", id);
        snprintf(slots[s].node, sizeof slots[s].node, "%s", node);
        snprintf(slots[s].name, sizeof slots[s].name, "%s", name);
        slots[s].heard_ms = now;
        slots[s].used = 1;
        if (s == pilot) { steer_ms = pilot_asked_ms = now; steered = 0; }
    }
    closedir(d);
}

/* Lines after the /metrics ones (every station reads them): «uh_pilot <id> <ms since the pilot was heard> <name>»,
 * «uh_steer <ms since the pilot's last channels were taken>» (what a takeover goes by; not said for a pilot that never
 * steered through this agent: see pilot_left),
 * «uh_reader <id> <ms> <name>» for the readers heard lately, «uh_offer <id> <ms left>» while the pilot offers the
 * drone, «uh_changes <n>». */
static size_t slot_text(char *out, size_t cap, int64_t now, int fresh) {
    size_t used = 0;
    /* No pilot (its station was forgotten): «0», an id no station has. */
    int armed = armed_now(now);
    /* First, so that a full group never pushes it out: this agent takes a long hold, and the time in use. */
    int n = snprintf(out, cap, "uh_hold %d\n", hold_ms);
    if (n > 0 && (size_t)n < cap) used = (size_t)n;
    n = snprintf(out + used, cap - used, "uh_pilot %s %lld %s\n", slots[pilot].used ? slots[pilot].id : "0",
                 (long long)(now - slots[pilot].heard_ms), slots[pilot].name[0] ? slots[pilot].name : "-");
    if (n > 0 && used + (size_t)n < cap) used += (size_t)n;
    if (slots[pilot].used && steered) {
        int64_t steer = now - steer_ms;
        n = snprintf(out + used, cap - used, "uh_steer %lld\n", (long long)(steer > STEER_SAID_MAX ? STEER_SAID_MAX : steer));
        if (n > 0 && used + (size_t)n < cap) used += (size_t)n;
    }
    /* «uh_armed 1|0|u»: the flight controller's own word; «uh_start <this start's number>» only to a station that
     * said start=1 (see struct slot): any other one goes on with its key as it is. */
    n = snprintf(out + used, cap - used, "uh_armed %s\n", armed < 0 ? "u" : armed ? "1" : "0");
    if (n > 0 && used + (size_t)n < cap) used += (size_t)n;
    if (fresh && start_nonce[0]) {
        n = snprintf(out + used, cap - used, "uh_start %s\n", start_nonce);
        if (n > 0 && used + (size_t)n < cap) used += (size_t)n;
    }
    /* What a station acts on goes before the readers' list: a full group with long names may cut that list short,
     * never these lines. */
    if (offer_to >= 0 && now < offer_until) {
        n = snprintf(out + used, cap - used, "uh_offer %s %lld\n", slots[offer_to].id, (long long)(offer_until - now));
        if (n > 0 && used + (size_t)n < cap) used += (size_t)n;
    }
    n = snprintf(out + used, cap - used, "uh_changes %u\n", pilot_changes);
    if (n > 0 && used + (size_t)n < cap) used += (size_t)n;
    if (take_nonce[0]) {
        n = snprintf(out + used, cap - used, "uh_take %s\n", take_nonce);
        if (n > 0 && used + (size_t)n < cap) used += (size_t)n;
    }
    /* «uh_held»: the sticks going out now are still the former pilot's, for so long at most (hold_cap_ms). */
    if (hold_cap_ms >= 0 && last_frame_ms >= 0 && last_frame_ms != failed_frame_ms) {
        n = snprintf(out + used, cap - used, "uh_held %d\n", hold_cap_ms);
        if (n > 0 && used + (size_t)n < cap) used += (size_t)n;
    }
    for (int i = 0; i < SLOT_MAX; i++) {
        if (!slots[i].used || i == pilot || now - slots[i].heard_ms > READER_SEEN_MS) continue;
        char line[128];
        n = snprintf(line, sizeof line, "uh_reader %s %lld %s\n", slots[i].id, (long long)(now - slots[i].heard_ms),
                     slots[i].name[0] ? slots[i].name : "-");
        if (n <= 0 || used + (size_t)n >= cap) break;
        memcpy(out + used, line, (size_t)n);
        used += (size_t)n;
    }
    return used;
}

/* The status answer to the station `sl`, tagged with its own key; seq: its request's number. */
static void status_answer_k(int sock, const uint8_t *key, int fresh, const uint8_t *seq, struct sockaddr_storage *from,
                            socklen_t fromlen, int64_t now) {
    /* Status (little endian): "UH" version 0x82 seq state frames(u32) rejected(u32) age_ms(u16) failsafe
     * control temp(i16, 0.1 °C) load(u16, ×100) uptime(u32 s) flags(bit 0: /metrics read, bit 1: the video
     * is watched, bit 2: spares go from the video's own port, bit 3: the encoder bridge is there, bit 4: control=2, the
     * controls are switched by the status request, bit 6: the hold time is taken from the status request, bit 7:
     * the channels' port cannot be written: at another speed than the scan's, or it does not open)
     * fec_pct(u8) flows(u8)
     * fec_data(u32) fec_spares(u32) copies(u32), (v5) fc(u8: bit 0 a port in the config, bit 1 the data go out
     * now, bit 2 the port is at another speed, bit 3 the port does not open, bit 4 MSP, bit 5 MAVLink, bit 6 CRSF,
     * bit 7 the channels go as CRSF RC_CHANNELS_PACKED)
     * fc_bytes(u32) fc_packets(u32) fc_asks(u32) fc_refused(u32), mlen(u16) then mlen bytes of /metrics lines,
     * then the tag. */
    uint8_t r[63 + METRICS_MAX + SLOT_TEXT_MAX + VP_BLOCK + MAC_LEN], tag[32];
    /* The whole answer goes in one packet through the tunnel: its MTU 1420 less IPv4 and UDP (28). */
    _Static_assert(sizeof r <= 1420 - 28, "the status answer must fit the tunnel in one piece");
    int64_t age = last_frame_ms < 0 ? 0xFFFF : now - last_frame_ms;
    r[0] = 'U'; r[1] = 'H'; r[2] = VERSION; r[3] = 0x82;
    memcpy(r + 4, seq, 4);
    r[8] = (uint8_t)state_at(now);
    memcpy(r + 9, &frames, 4); memcpy(r + 13, &rejected, 4);
    uint16_t a = age > 0xFFFF ? 0xFFFF : (uint16_t)age;
    r[17] = a & 0xff; r[18] = a >> 8; r[19] = (uint8_t)failsafe; r[20] = (uint8_t)control;
    pthread_mutex_lock(&health_lock);
    uint16_t t = (uint16_t)temp_dc, mlen = (uint16_t)strlen(metrics_text);
    r[21] = t & 0xff; r[22] = t >> 8; r[23] = load_c & 0xff; r[24] = load_c >> 8;
    memcpy(r + 25, &uptime_s, 4);
    r[29] = (uint8_t)((metrics_ok ? 1 : 0) | (fec_sock >= 0 ? 2 : 0) | (fec_raw_ok ? 4 : 0) | (enc_host[0] ? 8 : 0) |
                      (control_cap ? 16 : 0) | (enc_host[0] ? 32 : 0) | 64 |
                      (rc_path[0] && (rc_speed_bad || rc_open_failed) ? 128 : 0));
    r[30] = (uint8_t)fec_pct; r[31] = (uint8_t)fec_flows_live(now);
    memcpy(r + 32, &fec_data, 4); memcpy(r + 36, &fec_spares, 4); memcpy(r + 40, &copies, 4);
    r[44] = (uint8_t)((port[0] ? 1 : 0) | (fc_reading(now) && fc_fd >= 0 && !fc_speed_bad ? 2 : 0) |
                      (fc_speed_bad ? 4 : 0) | (fc_open_failed ? 8 : 0) |
                      (port[0] ? (mavlink ? 32 : crsf ? 64 : 16) : 0) |
                      (rc_path[0] && rc_proto == RC_CRSF ? 128 : 0));
    memcpy(r + 45, &fc_bytes, 4); memcpy(r + 49, &fc_packets, 4);
    memcpy(r + 53, &fc_asks, 4); memcpy(r + 57, &fc_refused, 4);
    memcpy(r + 63, metrics_text, mlen);
    pthread_mutex_unlock(&health_lock);
    mlen = (uint16_t)(mlen + slot_text((char *)r + 63 + mlen, SLOT_TEXT_MAX, now, fresh));
    r[61] = mlen & 0xff; r[62] = mlen >> 8;
    size_t len = 63 + mlen;
    if (enc_host[0]) { vp_block(r + len); len += VP_BLOCK; }  /* (bit 5) the video presets on the camera */
    hmac_sha256k(key, r, len, tag);  /* to the station that asked, with its own key */
    memcpy(r + len, tag, MAC_LEN);
    sendto(sock, r, len + MAC_LEN, 0, (struct sockaddr *)from, fromlen);
}

static void status_answer(int sock, struct slot *sl, const uint8_t *seq, struct sockaddr_storage *from,
                          socklen_t fromlen, int64_t now) {
    status_answer_k(sock, sl->key, sl->fresh, seq, from, fromlen, now);
}

/* A fresh station's status request tagged with the key as it wrote it (see struct slot): answered, nothing else. */
static int hello(int sock, const uint8_t *b, int n, struct sockaddr_storage *from, socklen_t fromlen) {
    for (int i = 0; i < SLOT_MAX; i++) {
        if (!slots[i].used || !slots[i].fresh || !tag_ok(slots[i].base, b, (size_t)(n - MAC_LEN), b + n - MAC_LEN)) continue;
        int64_t now = now_ms();
        if (now - hello_window_ms >= 1000) { hello_window_ms = now; hello_window = 0; }
        if (hello_window++ < HELLOS_PER_S) {
            hellos++;
            status_answer_k(sock, slots[i].base, 1, b + 4, from, fromlen, now);
        }
        return 1;
    }
    return 0;
}

/* ---- The controls after a camera restart in flight (type 11, owner 2026-12-22, bench 2.1.46) ---------------------
 * The image starts this agent at boot STATUS ONLY (S97uhagent, a key kept for this camera). A drone flown over IP whose
 * camera restarted in the air had to wait 1-2 s more, until the station logged in and put an agent with the controls in
 * its place. Now that station asks this very agent:
 *   - only with take=1 in the config, only the station whose key the config holds (slot 0, the pilot);
 *   - the request (text lines) names the number this start made for itself (uh_take): a request recorded in an earlier
 *     boot, whose key is the same, gives nothing;
 *   - ONE such request is looked at in a start, whatever its outcome (its copies, sent because the answer may be lost,
 *     only get the answer again): nothing recorded can be tried later, when the ports are ready;
 *   - from the request on that station talks with a NEW key, HMAC(boot key, number + the station's salt): nothing
 *     recorded with the boot key, channels included, is ever taken again;
 *   - the ports only as the boot scan holds them, at that very speed: nothing is opened first, no speed is changed.
 * The controls are then as in an agent started with control=2: off until the station's status request switches them on.
 * Anything not in order: nothing changes, the answer goes with the old key, the station starts its own agent as before. */
static void take_start(void) {
    uint8_t seed[32 + 16 + 40] = {0}, mixed[32];
    if (!take_ok || control || control_cap) return;
    FILE *f = fopen("/dev/urandom", "r");
    size_t got = f ? fread(seed, 1, 32, f) : 0;
    if (f) fclose(f);
    if (got != 32) return;
    /* A pool still poor this early in the boot: the clocks and the kernel's own name of this boot beside it. */
    int64_t us = now_us();
    struct timespec wall;
    clock_gettime(CLOCK_REALTIME, &wall);
    memcpy(seed + 32, &us, sizeof us);
    int64_t ns = (int64_t)wall.tv_sec * 1000000000LL + wall.tv_nsec;
    memcpy(seed + 40, &ns, sizeof ns);
    f = fopen("/proc/sys/kernel/random/boot_id", "r");
    if (f) { got = fread(seed + 48, 1, 36, f); fclose(f); }
    hmac_sha256k(slots[0].key, seed, sizeof seed, mixed);
    for (int i = 0; i < TAKE_NONCE; i++) snprintf(take_nonce + 2 * i, 3, "%02x", mixed[i]);
}

/* The session file the stations read (whose agent runs here, with which key): this one steers now. */
static void take_session(const char *wkey) {
    char tmp[140], line[512];
    snprintf(tmp, sizeof tmp, "%s.new", session_path);
    FILE *in = fopen(session_path, "r");
    if (!in) return;
    int fd = open(tmp, O_WRONLY | O_CREAT | O_TRUNC, 0600);
    FILE *out = fd >= 0 ? fdopen(fd, "w") : NULL;
    if (!out) { if (fd >= 0) close(fd); fclose(in); return; }
    while (fgets(line, sizeof line, in)) {
        static const char *const own[] = {"control=", "wkey=", "port=", "baud=", "protocol=", "rc_port=", "rc_baud=",
                                          "rc_protocol=", "failsafe=", "take="};
        int drop = 0;
        for (size_t i = 0; i < sizeof own / sizeof own[0]; i++) drop |= !strncmp(line, own[i], strlen(own[i]));
        if (!drop) fputs(line, out);
    }
    fclose(in);
    static const char *const names[] = {"msp", "mavlink", "crsf"};
    if (port[0]) fprintf(out, "port=%s\nbaud=%d\nprotocol=%s\n", port, baud, names[mavlink ? 1 : crsf ? 2 : 0]);
    if (strcmp(rc_path, port)) fprintf(out, "rc_port=%s\nrc_baud=%d\nrc_protocol=%s\n", rc_path, rc_baud, names[rc_proto]);
    fprintf(out, "failsafe=%s\ncontrol=2\nwkey=%s\n", failsafe == FS_HOLD ? "hold" : "stop", wkey);
    if (fclose(out) != 0 || rename(tmp, session_path) != 0) unlink(tmp);
}

static int take_port_ok(const char *path, int speed) {
    return !strncmp(path, "/dev/", 5) && speed > 0 && held_speed(path) == speed;
}

static int take_proto(const char *v) {
    return !strcmp(v, "msp") ? RC_MSP : !strcmp(v, "mavlink") ? RC_MAVLINK : !strcmp(v, "crsf") ? RC_CRSF : -1;
}

/* 1 = the controls are this station's now (off until its next status request), 0 = nothing changed. */
static int take_controls(char *text, int64_t now) {
    char fc[128] = "", rc[128] = "", wkey[200] = "", nonce[2 * TAKE_NONCE + 1];
    uint8_t salt[KEY_LEN], msg[7 + 2 * TAKE_NONCE + KEY_LEN], key[32];
    int fc_speed = 0, fc_proto = -1, rc_speed = 0, proto = -1, fs = -1, wait = 500, hold = hold_ms, salted = 0;
    int64_t hold_long = -1;
    memcpy(nonce, take_nonce, sizeof nonce);
    take_nonce[0] = 0;
    if (pilot != 0 || control || control_cap) return 0;
    char *save = NULL;
    for (char *line = strtok_r(text, "\n", &save); line; line = strtok_r(NULL, "\n", &save)) {
        char *v = strchr(line, '=');
        if (!v) continue;
        *v++ = 0;
        if (!strcmp(line, "salt")) salted = parse_key(v, salt);
        else if (!strcmp(line, "port")) snprintf(fc, sizeof fc, "%s", v);
        else if (!strcmp(line, "baud")) fc_speed = atoi(v);
        else if (!strcmp(line, "protocol")) fc_proto = take_proto(v);
        else if (!strcmp(line, "rc_port")) snprintf(rc, sizeof rc, "%s", v);
        else if (!strcmp(line, "rc_baud")) rc_speed = atoi(v);
        else if (!strcmp(line, "rc_protocol")) proto = take_proto(v);
        else if (!strcmp(line, "failsafe")) fs = !strcmp(v, "stop") ? FS_STOP : !strcmp(v, "hold") ? FS_HOLD : -1;
        else if (!strcmp(line, "timeout_ms")) wait = atoi(v);
        else if (!strcmp(line, "hold_ms")) hold = atoi(v);
        else if (!strcmp(line, "hold_long_ms")) hold_long = ms_of(v);
        else if (!strcmp(line, "wkey")) snprintf(wkey, sizeof wkey, "%s", v);
    }
    if (!salted || fs < 0 || wait < 100 || wait > 2000 || hold < 0 || hold > HOLD_OLD_MAX_MS) return 0;
    for (const char *c = wkey; *c; c++)
        if (hexval(*c) < 0) return 0;
    /* The flight controller's port: the one this agent has already, or (it has none) the one the scan holds. */
    if (!fc[0] || fc_proto < 0 || !take_port_ok(fc, fc_speed)) return 0;
    if (port[0] && (strcmp(port, fc) || baud != fc_speed || fc_proto != (mavlink ? RC_MAVLINK : crsf ? RC_CRSF : RC_MSP)))
        return 0;
    if (!rc[0]) { snprintf(rc, sizeof rc, "%s", fc); rc_speed = fc_speed; proto = fc_proto; }
    else if (proto < 0 || !take_port_ok(rc, rc_speed)) return 0;
    /* All in order: nothing above changed anything, everything below is done at once. */
    if (!port[0]) {
        snprintf(port, sizeof port, "%s", fc);
        baud = fc_speed; mavlink = fc_proto == RC_MAVLINK; crsf = fc_proto == RC_CRSF;
    }
    snprintf(rc_path, sizeof rc_path, "%s", rc);
    rc_baud = rc_speed; rc_proto = proto; rc_proto_set = 1; rc_checked_ms = 0;
    failsafe = fs; timeout_ms = wait; hold_ms = hold_of(hold, hold_long);
    last_frame_ms = -1; ch_count = 0;
    control_cap = 1;
    memcpy(msg, "uh-take", 7);
    memcpy(msg + 7, nonce, 2 * TAKE_NONCE);
    memcpy(msg + 7 + 2 * TAKE_NONCE, salt, KEY_LEN);
    hmac_sha256k(slots[0].key, msg, sizeof msg, key);
    memcpy(slots[0].key, key, KEY_LEN);
    slots[0].fresh = 0;  /* this key is this start's own already; the boot key says nothing here any more */
    slots[0].last_seq = slots[0].ch_seq = zone_seq = 0;
    memset(slots[0].last_tag, 0, MAC_LEN);
    memset(slots[0].ch_tag, 0, MAC_LEN);
    slots[0].heard_ms = steer_ms = pilot_asked_ms = now;
    steered = 0;
    /* The stations tell an agent that may steer (never stopped in the air) from the status-only one the image started
     * by the config's name in the command line («uhagent.boot.conf»): this one is not status only any more. */
    char *mark = conf_arg ? strstr(conf_arg, ".boot.conf") : NULL;
    if (mark) memcpy(mark, ".conf\0\0\0\0\0", 10);
    take_session(wkey);
    fprintf(stderr, "uhagent: the controls taken by the station\n");
    return 1;
}

/* A type 11 packet; mine: tagged with slot 0's key as it is now. Its first line is «nonce=<uh_take>». Not numbered like
 * the others (the number of this start is what makes it new): a later packet of the station's never spoils its copy. */
static void take_request(int sock, const uint8_t *b, int n, int mine, struct sockaddr_storage *from, socklen_t fromlen) {
    int64_t now = now_ms();
    char text[2 * 255 + 1], want[8 + 2 * TAKE_NONCE + 1];
    size_t len = (size_t)b[8] * 2;
    int copy = take_seen && !memcmp(b + n - MAC_LEN, take_tag, MAC_LEN);
    if (!copy) {
        memcpy(text, b + 9, len);
        text[len] = 0;
        size_t head = (size_t)snprintf(want, sizeof want, "nonce=%s\n", take_nonce);
        if (!mine || !take_nonce[0] || strncmp(text, want, head)) { rejected++; return; }
        memcpy(take_tag, b + n - MAC_LEN, MAC_LEN);
        take_seen = 1;
        slots[0].heard_ms = now;
        take_controls(text + head, now);
    }
    status_answer(sock, &slots[0], b + 4, from, fromlen, now);  /* with the new key: taken; with the old one: refused */
}

static void handle(int sock, const uint8_t *b, int n, struct sockaddr_storage *from, socklen_t fromlen) {
    if (n < 9 + MAC_LEN || b[0] != 'U' || b[1] != 'H' || b[2] != VERSION) { rejected++; return; }
    int count = b[8];
    if ((count > 32 && b[3] != 5 && b[3] != 11) || n != 9 + 2 * count + MAC_LEN) { rejected++; return; }
    /* Whose packet: the pilot's key first (the 50 Hz channels), then the readers'. */
    int me = pilot;
    if (!slots[me].used || !tag_ok(slots[me].key, b, (size_t)(n - MAC_LEN), b + n - MAC_LEN)) {
        me = -1;
        for (int i = 0; i < SLOT_MAX && me < 0; i++)
            if (slots[i].used && i != pilot && tag_ok(slots[i].key, b, (size_t)(n - MAC_LEN), b + n - MAC_LEN)) me = i;
        if (me < 0 && b[3] == 2 && hello(sock, b, n, from, fromlen)) return;
        if (me < 0 && b[3] == 11) { take_request(sock, b, n, 0, from, fromlen); return; }  /* maybe its copy */
        if (me < 0) { rejected++; return; }
    }
    if (b[3] == 11) { take_request(sock, b, n, me == 0, from, fromlen); return; }
    struct slot *sl = &slots[me];
    int is_pilot = me == pilot;
    uint32_t seq = b[4] | b[5] << 8 | b[6] << 16 | (uint32_t)b[7] << 24;
    if (b[3] == 6) { if (is_pilot) zone_forward(seq, b + 9, count, from, fromlen); return; }
    int64_t now = now_ms();
    /* Only newer than anything of the same kind seen with this key (channels count apart from the rest): no replay. */
    uint32_t *last = b[3] == 1 ? &sl->ch_seq : &sl->last_seq;
    uint8_t *last_tag = b[3] == 1 ? sl->ch_tag : sl->last_tag;
    if (seq <= *last) {
        /* The station's copy of the frame just taken (same number, same tag): dropped quietly, never applied. */
        if (seq == *last && !memcmp(b + n - MAC_LEN, last_tag, MAC_LEN)) { copies++; return; }
        rejected++;
        return;
    }
    if (b[3] < 1 || b[3] > 10 || b[3] == 6) { rejected++; return; }
    *last = seq;
    memcpy(last_tag, b + n - MAC_LEN, MAC_LEN);
    sl->heard_ms = now;
    if (b[3] == 7) {
        /* The pilot offers the drone to a reader (its id as text, NUL-padded) or takes the offer back (no values). */
        if (!is_pilot) return;
        char id[SLOT_ID + 1] = "";
        size_t len = (size_t)count * 2 > SLOT_ID ? SLOT_ID : (size_t)count * 2;
        char raw[SLOT_ID + 1];
        memcpy(raw, b + 9, len);
        raw[len] = 0;
        slot_id(id, raw);
        int to = id[0] ? slot_of(id) : -1;
        offer_to = to != pilot ? to : -1;
        offer_until = offer_to >= 0 ? now + OFFER_MS : 0;
        return;
    }
    if (b[3] == 10) {  /* a reader accepts the drone offered to it */
        if (!is_pilot && me == offer_to && now < offer_until) pilot_to(me, "handover", b, count);
        return;
    }
    if (b[3] == 8) {  /* a reader takes the drone: only when pilot_left, and only with a radio that gives channels */
        if (!is_pilot && pilot_left(now) && sl->ch_ms > 0 && now - sl->ch_ms <= TAKER_CH_MS)
            pilot_to(me, "takeover", b, count);
        return;
    }
    if (b[3] == 9) {  /* a reader opened its flight: only while the pilot sits on its home screen */
        if (!is_pilot && pilot_home(now)) {
            pilot_to(me, "opened", b, count);
            steered = 0;  /* it only opened the flight: its radio may be the drone's own one (see pilot_left) */
        }
        return;
    }
    if (!is_pilot && b[3] == 1 && count >= 4) sl->ch_ms = now;  /* its radio works: nothing else of it is taken */
    /* A reader's channels, encoder requests, presets: never taken; its read-only questions: see pilot_quiet. */
    if (!is_pilot && b[3] != 2 && !(b[3] == 4 && pilot_quiet(now))) return;
    if (b[3] == 3) {
        char path[ENC_PATH_MAX + 1] = "";
        size_t len = (size_t)count * 2 > ENC_PATH_MAX ? ENC_PATH_MAX : (size_t)count * 2;
        memcpy(path, b + 9, len);
        path[len] = 0;
        if (!strcmp(path, "/night/on") || !strcmp(path, "/night/off")) {
            int status = ircut(!strcmp(path, "/night/on"));
            enc_answer(sock, b + 4, status, status == 200 ? "ok" : "no ircut", from, fromlen);
            return;
        }
        if (!enc_host[0] || !enc_path_ok(path)) { enc_answer(sock, b + 4, 400, "refused", from, fromlen); return; }
        pthread_mutex_lock(&enc_lock);
        int busy = enc_pending;
        if (!busy) {
            memcpy(enc_path, path, sizeof enc_path);
            memcpy(enc_seq, b + 4, 4);
            enc_from = *from;
            enc_fromlen = fromlen;
            enc_sock = sock;
            enc_pending = 1;
            pthread_cond_signal(&enc_cond);
        }
        pthread_mutex_unlock(&enc_lock);
        if (busy) enc_answer(sock, b + 4, 503, "busy", from, fromlen);
        return;
    }
    if (b[3] == 4) {
        if (is_pilot) pilot_asked_ms = now;
        fc_ask(b + 9, count, now);
        return;
    }
    if (b[3] == 5) {
        /* The station's video presets (text, NUL-padded): kept on the camera, the status answer says its id. */
        char text[VP_TABLE_MAX + 1];
        size_t len = (size_t)count * 2 > VP_TABLE_MAX ? VP_TABLE_MAX : (size_t)count * 2;
        memcpy(text, b + 9, len);
        text[len] = 0;
        if (enc_host[0] && vp_take(text, 1) < 0) rejected++;
        return;
    }
    if (b[3] == 1) {
        if (control_cap && !control) return;  /* switched off (control=2): not taken, nothing goes to the FC */
        ch_count = count > MAX_CH ? MAX_CH : count;
        for (int i = 0; i < ch_count; i++) {
            uint16_t v = b[9 + 2 * i] | b[10 + 2 * i] << 8;
            ch[i] = v < 800 ? 800 : v > 2200 ? 2200 : v;
        }
        last_frame_ms = steer_ms = now;
        if (control) steered = 1;
        failed_frame_ms = -1;
        hold_cap_ms = -1;
        memcpy(held_id, slots[pilot].id, sizeof held_id);
        frames++;
    } else if (b[3] == 2) {
        heard_note(now);
        fc_wish(sl, b, count, from, fromlen, now);
        if (!is_pilot) {
            /* A reader: only its wish for the flight controller's data (it sees the flight too, owner 2026-12-11);
             * nothing else of its request is taken. */
            fc_keep(sock, now);
            status_answer(sock, sl, b + 4, from, fromlen, now);
            return;
        }
        if (count >= 1) fec_set(b[9] | b[10] << 8);
        pilot_flies = count >= 2 && (b[11] & 8);
        pthread_mutex_lock(&vp_lock);
        vp_st_want = count >= 2 && (b[11] & 4);  /* the pilot's home screen: the main video may pause (VP_ST_LEASE_MS) */
        vp_st_heard_ms = now;
        pthread_mutex_unlock(&vp_lock);
        if (control_cap) {
            /* (v5, control=2) bit 1 of the second value: the controls on. A change starts from idle: no old
             * channels, no failsafe positions, nothing written until the station's next channels. */
            int on = count >= 2 && (b[11] & 2);
            if (on != control) { control = on; last_frame_ms = -1; ch_count = 0; }
            if (on) rc_open(now);  /* its state (speed, opens) in this very answer */
        }
        if (enc_host[0]) vp_request(b + 9, count, now);
        if (count >= 12) {
            int h = b[9 + 22] | b[9 + 23] << 8;
            (void)state_at(now);  /* a hold that has ended is ended before the time changes */
            hold_ms = hold_of(h, count >= 14 ? (int64_t)(b[9 + 26] | b[9 + 27] << 8) * 100 : -1);
            held_own();
        }
        roam_note(from, fromlen, now);  /* signed and new: a path to the station that works */
        if (count >= 13 && !boot_quiet(now)) follow_request(from, b[9 + 24] | b[9 + 25] << 8, now);
        if (count < 13 || !(b[9 + 24] | b[9 + 25]) || (b[11] & 4)) follow_drop();  /* and the paused one is not put back */
        fc_keep(sock, now);
        status_answer(sock, sl, b + 4, from, fromlen, now);
    }
}

/* ---- The flight controller found by the camera itself: uhagent --scan-fc ----------------------------------------
 * Owner, 2026-12-10: «польотник визначався автоматично і бaудрейт його теж: підключаєш будь-який польотник, камера
 * сканує і зберігає». Run once at boot (Uhiles S00uhfc), before Waybeam starts the encoder, so no speed is ever
 * changed under a running video pipeline. Every port but the console is opened ONCE; speeds are changed with termios
 * on that open descriptor (never a reopen per speed: on the owner's SSC30KQ an open of ttyS3 while Betaflight streams
 * hung the camera ~1 time in 10, «Стенд з портом» 2026-12-10). With --hold the process keeps every port open for the
 * rest of the boot (it never reads them), so a later open by the agent or the station is never the first one. The one
 * thing it writes is the wake byte (sc_wake below).
 *
 *   1. A saved flight controller (/etc/uhfc.conf) that still answers at its speed is taken at once (<1 s, no scan).
 *   2. Else every port at each common speed: listen first (MSP DisplayPort, MAVLink, CRSF, LTM and SmartPort stream by
 *      themselves); a quiet port gets only read-only questions (MSP_API_VERSION, MSP_FC_VARIANT, MAVLink
 *      MAV_CMD_REQUEST_MESSAGE for a HEARTBEAT); a port that streams something unknown is never written to.
 *   3. Every speed change is noted in the camera's log on the flash BEFORE it is made (PROBE_LOG, the station's
 *      format «<boot id> <time> begin|end <port> <speed>»): a watchdog reset in the middle leaves a «begin» from an
 *      earlier boot; that port/speed goes to the avoid list and is never tried again (the state says «hung=»).
 *      The saved flight controller silent at the scan: its ports are left at its speeds
 *      («waiting=» in the state), so it is read when it comes.
 *   4. /tmp/uhfc.state (status, port, baud, protocol, variant, everything found, how long), /etc/uhfc.conf (only when
 *      found and changed), /tmp/uh-uart-boot («<port> <speed>» of every port held: the station never opens these to
 *      read or set their speed).
 * Options (tests): --ports "<p> <p>" --state F --conf F --list F --log F --avoid F --bootid F --cmdline F --listen MS
 *                  --probe MS --slow-probe MS --hold --wake MS --pid F
 */
#define SC_MAX 8
#define SC_BUF 4096

struct uh_termios2 {
    tcflag_t c_iflag, c_oflag, c_cflag, c_lflag;
    cc_t c_line;
    cc_t c_cc[19];
    speed_t c_ispeed, c_ospeed;
};
#define UH_TCGETS2 _IOR('T', 0x2A, struct uh_termios2)
#define UH_TCSETS2 _IOW('T', 0x2B, struct uh_termios2)
#define UH_CBAUD 0010017
#define UH_BOTHER 0010000

typedef struct {
    char path[64];
    int fd, orig, speed, done, stream;
    int64_t named_by;  /* recognised: its name (MSP_FC_VARIANT, the heartbeat's autopilot) waited for until then */
    char proto[12], variant[12];
    uint8_t buf[SC_BUF];
    int len;
} sc_port;

static sc_port sc[SC_MAX];
static int sc_n = 0;
static char sc_state[128] = "/tmp/uhfc.state", sc_conf[128] = "/etc/uhfc.conf", sc_list[128] = "/tmp/uh-uart-boot";
static char sc_log[128] = "/etc/uhyliant-fc-probe.log", sc_avoid[128] = "/etc/uhfc.avoid";
static char sc_bootid_path[128] = "/proc/sys/kernel/random/boot_id", sc_cmdline[128] = "/proc/cmdline";
static char sc_pid[128] = "/tmp/uh-uart-hold.pid";
static char sc_boot[64] = "-";
static int sc_listen = 300, sc_probe = 350, sc_slow_probe = 1100;
static char sc_avoided[32][80];
static int sc_avoided_n = 0;
/* 115200 first (Betaflight/INAV MSP DisplayPort), 57600 (ArduPilot telemetry), CRSF's 420000/416666, then the rest. */
static const int sc_speeds[] = {115200, 57600, 420000, 230400, 416666, 38400, 19200, 9600};

static void sc_read_file(const char *path, char *out, size_t cap) {
    out[0] = 0;
    FILE *f = fopen(path, "r");
    if (!f) return;
    size_t n = fread(out, 1, cap - 1, f);
    out[n] = 0;
    fclose(f);
}

static int sc_get_speed(int fd) {
    struct uh_termios2 t2;
    if (ioctl(fd, UH_TCGETS2, &t2) == 0 && t2.c_ispeed) return (int)t2.c_ispeed;
    struct termios t;
    if (tcgetattr(fd, &t) != 0) return 0;
    speed_t s = cfgetispeed(&t);
    for (unsigned i = 0; i < sizeof sc_speeds / sizeof sc_speeds[0]; i++)
        if (speed_of(sc_speeds[i]) == s && s != B0) return sc_speeds[i];
    return 0;
}

static int sc_set_speed(int fd, int b) {
    speed_t s = speed_of(b);
    if (s != B0) {
        struct termios t;
        if (tcgetattr(fd, &t) != 0) return -1;
        cfmakeraw(&t);
        t.c_cflag |= CLOCAL | CREAD;
        t.c_cflag &= ~CRTSCTS;
        cfsetispeed(&t, s);
        cfsetospeed(&t, s);
        return tcsetattr(fd, TCSANOW, &t);
    }
    struct uh_termios2 t2;  /* 420000 and the like: the kernel's «other» speed */
    if (ioctl(fd, UH_TCGETS2, &t2) != 0) return -1;
    t2.c_iflag &= ~(IGNBRK | BRKINT | PARMRK | ISTRIP | INLCR | IGNCR | ICRNL | IXON);
    t2.c_oflag &= ~OPOST;
    t2.c_lflag &= ~(ECHO | ECHONL | ICANON | ISIG | IEXTEN);
    t2.c_cflag &= ~(CSIZE | PARENB | UH_CBAUD | CRTSCTS);
    t2.c_cflag |= CS8 | CLOCAL | CREAD | UH_BOTHER;
    t2.c_ispeed = t2.c_ospeed = (speed_t)b;
    return ioctl(fd, UH_TCSETS2, &t2);
}

/* Appends to a text buffer and never runs past it (a full buffer keeps what fits). */
static void sc_add(char *buf, size_t size, size_t *at, const char *fmt, ...) {
    if (*at + 1 >= size) return;
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(buf + *at, size - *at, fmt, ap);
    va_end(ap);
    if (n < 0) return;
    *at = (size_t)n < size - *at ? *at + (size_t)n : size - 1;
}

static void sc_note(const char *word, const char *path, int speed) {
    FILE *f = fopen(sc_log, "a");
    if (!f) return;
    fprintf(f, "%s %lld %s %s %d\n", sc_boot, (long long)time(NULL), word, path, speed);
    fflush(f);
    fsync(fileno(f));
    fclose(f);
}

static int sc_is_avoided(const char *path, int speed) {
    char key[80];
    snprintf(key, sizeof key, "%.63s %d", path, speed);
    for (int i = 0; i < sc_avoided_n; i++)
        if (!strcmp(sc_avoided[i], key)) return 1;
    return 0;
}

/* The log kept short (its last 120 lines), and a «begin» left by an earlier boot = the camera died on that change. */
static void sc_check_log(char *hung, size_t cap) {
    static char text[16384];
    hung[0] = 0;
    sc_read_file(sc_log, text, sizeof text);
    int lines = 0;
    for (char *p = text; *p; p++) lines += *p == '\n';
    char *start = text;
    while (lines > 120 && (start = strchr(start, '\n'))) { start++; lines--; }
    if (start != text) {
        FILE *f = fopen(sc_log, "w");
        if (f) { fputs(start, f); fflush(f); fsync(fileno(f)); fclose(f); }
    }
    char last[160] = "";
    for (char *line = start; line && *line;) {
        char *nl = strchr(line, '\n');
        size_t n = nl ? (size_t)(nl - line) : strlen(line);
        if (n > 0 && n < sizeof last) { memcpy(last, line, n); last[n] = 0; }
        line = nl ? nl + 1 : NULL;
    }
    char boot[64], word[16], path[64];
    long long at;
    int speed;
    if (sscanf(last, "%63s %lld %15s %63s %d", boot, &at, word, path, &speed) == 5 && !strcmp(word, "begin") &&
        strcmp(boot, sc_boot)) {
        snprintf(hung, cap, "%s %d", path, speed);
        FILE *f = fopen(sc_avoid, "a");
        if (f) { fprintf(f, "%s\n", hung); fflush(f); fsync(fileno(f)); fclose(f); }
        sc_note("hung", path, speed);  /* so the same «begin» is not taken again at the next boot */
    }
    static char avoid[4096];
    sc_read_file(sc_avoid, avoid, sizeof avoid);
    for (char *line = avoid; line && *line && sc_avoided_n < 32;) {
        char *nl = strchr(line, '\n');
        size_t n = nl ? (size_t)(nl - line) : strlen(line);
        if (n > 0 && n < 80) { memcpy(sc_avoided[sc_avoided_n], line, n); sc_avoided[sc_avoided_n++][n] = 0; }
        line = nl ? nl + 1 : NULL;
    }
}

static int sc_change(sc_port *p, int speed) {
    if (p->speed == speed) return 0;
    sc_note("begin", p->path, speed);
    int r = sc_set_speed(p->fd, speed);
    sc_note("end", p->path, speed);
    if (r == 0) p->speed = speed;
    tcflush(p->fd, TCIFLUSH);
    return r;
}

/* --- recognising what streams ---------------------------------------------------------------------------------- */

static const struct { uint32_t id; uint8_t extra; } mav_extra[] = {
    {0, 50},    {1, 124},   {2, 137},   {22, 220},  {24, 24},   {26, 170},  {27, 144},  {29, 115},  {30, 39},
    {32, 185},  {33, 104},  {35, 244},  {36, 222},  {42, 28},   {62, 183},  {65, 118},  {74, 20},   {77, 143},
    {87, 150},  {111, 34},  {116, 76},  {125, 203}, {147, 154}, {163, 127}, {178, 47},  {193, 71},  {230, 163},
    {241, 90},  {242, 104}, {245, 130}, {253, 83},  {11030, 144},
};

static int mav_extra_of(uint32_t id) {
    for (unsigned i = 0; i < sizeof mav_extra / sizeof mav_extra[0]; i++)
        if (mav_extra[i].id == id) return mav_extra[i].extra;
    return -1;
}

static int sc_msp(const uint8_t *b, int n, char *variant) {
    int good = 0;
    for (int i = 0; i + 6 <= n; i++) {
        if (b[i] != '$') continue;
        if (b[i + 1] == 'M' && (b[i + 2] == '>' || b[i + 2] == '!')) {
            int len = b[i + 3];
            if (i + 6 + len > n) continue;
            uint8_t x = 0;
            for (int k = 3; k < 5 + len; k++) x ^= b[i + k];
            if (x != b[i + 5 + len]) continue;
            good++;
            if (b[i + 4] == 2 && len == 4 && variant) { memcpy(variant, b + i + 5, 4); variant[4] = 0; }
        } else if (b[i + 1] == 'X' && (b[i + 2] == '>' || b[i + 2] == '!') && i + 9 <= n) {
            int len = b[i + 6] | b[i + 7] << 8;
            if (len > 512 || i + 9 + len > n) continue;
            uint8_t c = 0;
            for (int k = 3; k < 8 + len; k++) c = crc8_dvb_s2(c, b[i + k]);
            if (c == b[i + 8 + len]) good++;
        }
    }
    return good;
}

static int sc_mavlink(const uint8_t *b, int n, char *variant) {
    int good = 0;
    for (int i = 0; i + 8 <= n; i++) {
        int v2 = b[i] == 0xFD, head = v2 ? 10 : 6;
        if (b[i] != 0xFE && !v2) continue;
        int len = b[i + 1];
        if (i + head + len + 2 > n) continue;
        uint32_t id = v2 ? (uint32_t)(b[i + 7] | b[i + 8] << 8 | b[i + 9] << 16) : b[i + 5];
        int extra = mav_extra_of(id);
        if (extra < 0) continue;
        uint16_t crc = 0xFFFF;
        for (int k = 1; k < head + len; k++) crc_acc(b[i + k], &crc);
        crc_acc((uint8_t)extra, &crc);
        if ((crc & 0xff) != b[i + head + len] || (crc >> 8) != b[i + head + len + 1]) continue;
        good++;
        if (id == 0 && variant) {
            uint8_t p[9] = {0};
            memcpy(p, b + i + head, len < 9 ? len : 9);
            /* HEARTBEAT: type at 4, autopilot at 5 (8 = «invalid»: a gimbal, a camera, a ground station) */
            if (p[5] == 3) strcpy(variant, "ARDU");
            else if (p[5] == 12) strcpy(variant, "PX4");
        }
    }
    return good;
}

/* CRSF frames; *rx: some are RC_CHANNELS_PACKED (0x16) or LINK_STATISTICS (0x14), which only a radio receiver sends:
 * then the port is a receiver's output to the camera, not the flight controller's receiver input (never driven). */
static int sc_crsf(const uint8_t *b, int n, int *rx) {
    int good = 0;
    for (int i = 0; i + 4 <= n; i++) {
        if (b[i] != 0xC8 && b[i] != 0xEA && b[i] != 0xEE && b[i] != 0xEC) continue;
        int len = b[i + 1];
        if (len < 2 || len > 62 || i + 2 + len > n) continue;
        uint8_t c = 0;
        for (int k = 2; k < 1 + len; k++) c = crc8_dvb_s2(c, b[i + k]);
        if (c == b[i + 1 + len]) {
            good++;
            if (rx && (b[i + 2] == 0x16 || b[i + 2] == 0x14)) *rx = 1;
            i += 1 + len;
        }
    }
    return good;
}

static int sc_ltm(const uint8_t *b, int n) {
    int good = 0;
    for (int i = 0; i + 4 <= n; i++) {
        if (b[i] != '$' || b[i + 1] != 'T') continue;
        int len;
        switch (b[i + 2]) {
        case 'G': case 'O': len = 14; break;
        case 'A': case 'N': case 'X': len = 6; break;
        case 'S': len = 7; break;
        default: continue;
        }
        if (i + 4 + len > n) continue;
        uint8_t x = 0;
        for (int k = 0; k < len; k++) x ^= b[i + 3 + k];
        if (x == b[i + 3 + len]) good++;
    }
    return good;
}

static int sc_sport(const uint8_t *b, int n) {
    int good = 0;
    for (int i = 0; i + 2 < n; i++) {
        if (b[i] != 0x7E || b[i + 1] == 0x7E) continue;
        uint8_t f[8];
        int k = 0, j = i + 2;  /* after the sensor id: 0x10, app id (2), value (4), crc */
        while (k < 8 && j < n && b[j] != 0x7E) {
            uint8_t c = b[j++];
            if (c == 0x7D && j < n) c = b[j++] ^ 0x20;
            f[k++] = c;
        }
        if (k < 8 || f[0] != 0x10) continue;
        unsigned sum = 0;
        for (int m = 0; m < 7; m++) { sum += f[m]; sum += sum >> 8; sum &= 0xff; }
        if ((uint8_t)(0xFF - sum) == f[7]) good++;
    }
    return good;
}

/* What a port's bytes are: the protocol's name, else "". */
static const char *sc_identify(const uint8_t *b, int n, char *variant) {
    if (sc_msp(b, n, variant) >= 1) return "MSP";
    if (sc_mavlink(b, n, variant) >= 1) return "MAVLink";
    int rx = 0;
    if (sc_crsf(b, n, &rx) >= 2) {
        if (variant) snprintf(variant, 12, "%s", rx ? "RX" : "");
        return "CRSF";
    }
    if (sc_ltm(b, n) >= 2) return "LTM";
    if (sc_sport(b, n) >= 2) return "SmartPort";
    return "";
}

static void sc_ask(sc_port *p) {
    /* MSP_API_VERSION and MSP_FC_VARIANT (no payload: read-only questions). */
    static const uint8_t msp[] = {'$', 'M', '<', 0, 1, 1, '$', 'M', '<', 0, 2, 2};
    /* MAVLink 2 COMMAND_LONG (76) from a ground station (255/190) to 1/1: MAV_CMD_REQUEST_MESSAGE (512), param1 = 0
     * (a HEARTBEAT). Asks for a message; changes nothing. Trailing zero bytes trimmed (MAVLink 2). */
    uint8_t m[12 + 33];
    uint8_t pl[33] = {0};
    pl[28] = 512 & 0xff; pl[29] = 512 >> 8; pl[30] = 1; pl[31] = 1;
    int len = 32;
    m[0] = 0xFD; m[1] = (uint8_t)len; m[2] = 0; m[3] = 0; m[4] = 0; m[5] = 255; m[6] = 190;
    m[7] = 76; m[8] = 0; m[9] = 0;
    memcpy(m + 10, pl, len);
    uint16_t crc = 0xFFFF;
    for (int i = 1; i < 10 + len; i++) crc_acc(m[i], &crc);
    crc_acc(152, &crc);
    m[10 + len] = crc & 0xff; m[11 + len] = crc >> 8;
    if (write(p->fd, msp, sizeof msp) < 0) return;
    if (write(p->fd, m, 12 + len) < 0) return;
}

/* Reads every port in `want` for up to ms; stops early once each has a protocol. */
static void sc_listen_for(int *want, int count, int ms) {
    int64_t end = now_ms() + ms;
    for (;;) {
        struct pollfd pf[SC_MAX];
        int map[SC_MAX], np = 0, left = 0;
        int64_t now = now_ms(), until = end;
        for (int i = 0; i < count; i++) {
            sc_port *p = &sc[want[i]];
            if (p->proto[0] && (p->variant[0] || now >= p->named_by)) continue;
            if (p->proto[0] && p->named_by > until) until = p->named_by;  /* found: its name may come a bit later */
            left++;
            pf[np].fd = p->fd; pf[np].events = POLLIN; pf[np].revents = 0; map[np++] = want[i];
        }
        int64_t wait = until - now;
        if (!left || wait <= 0) return;
        if (poll(pf, np, (int)wait) <= 0) continue;
        for (int i = 0; i < np; i++) {
            if (!(pf[i].revents & POLLIN)) continue;
            sc_port *p = &sc[map[i]];
            if (p->len >= SC_BUF) p->len = 0;  /* a full window with nothing recognised: start again */
            ssize_t r = read(p->fd, p->buf + p->len, SC_BUF - p->len);
            if (r <= 0) continue;
            p->len += (int)r;
            const char *proto = sc_identify(p->buf, p->len, p->variant);
            if (*proto && !p->proto[0]) {
                snprintf(p->proto, sizeof p->proto, "%s", proto);
                /* MSP: the variant's answer is a few ms behind; MAVLink: the autopilot is in the heartbeat (1/s). */
                p->named_by = now_ms() + (!strcmp(proto, "MAVLink") ? 1100 : 200);
            }
        }
    }
}

/* One look at a port set: listen, then the read-only questions to the quiet ones. */
static void sc_look(int *want, int count, int speed) {
    for (int i = 0; i < count; i++) { sc[want[i]].len = 0; sc[want[i]].variant[0] = 0; }
    sc_listen_for(want, count, sc_listen);
    int quiet[SC_MAX], nq = 0;
    for (int i = 0; i < count; i++) {
        sc_port *p = &sc[want[i]];
        if (p->proto[0]) continue;
        if (p->len >= 8) { p->stream = speed; continue; }  /* something streams here, not at this speed: never written to */
        sc_ask(p);
        quiet[nq++] = want[i];
    }
    if (nq) sc_listen_for(quiet, nq, speed == 115200 || speed == 57600 ? sc_slow_probe : sc_probe);
}

static void sc_write_file(const char *path, const char *text, int durable) {
    char tmp[160];
    snprintf(tmp, sizeof tmp, "%s.new", path);
    FILE *f = fopen(tmp, "w");
    if (!f) return;
    fputs(text, f);
    fflush(f);
    if (durable) fsync(fileno(f));
    fclose(f);
    rename(tmp, path);
}

static int sc_rank(const char *proto) {
    return !strcmp(proto, "MSP") ? 0 : !strcmp(proto, "MAVLink") ? 1 : !strcmp(proto, "CRSF") ? 2 : 3;
}

/* The flight controller's CRSF receiver input must not stay silent for long (trial 2.1.54-rc1, 2026-12-26: 22 minutes
 * without commands, healed by itself). Betaflight up to 4.5.x and 2025.12.5 (rx/crsf.c) knows a new frame by the time
 * since the last one's first byte, in SIGNED 32-bit microseconds. Noise at power-on whose second byte is 0 or 1, then
 * silence for more than 2^31 us (35.8 min: the drone stands, the controls are off), and that time is negative: every
 * command is dropped until 2^32 us (71.6 min) after the noise. A restart of the camera does not help then.
 * So one zero byte goes there every few minutes for the whole boot, station or not. A lone byte is no frame: it has
 * no type, no channels and no checksum, no firmware takes it for a command or for a radio that is there. Betaflight
 * counts it as an unfinished frame: with the controls off, every third one (15 min) makes it set that UART up again,
 * and the first control frame may be the one lost to that. The kernel puts each write in its queue whole, so it never
 * lands inside the agent's frame; right before one it may cost one frame of 50 a second, rarely two. Only the port the
 * channels go to, only at the speed the scan left it. */
#define SC_WAKE_MS 300000
static int sc_wake_ms = SC_WAKE_MS;

static void sc_wake(const sc_port *p) {
    static const uint8_t zero = 0;
    if (!p || !speed_ok(p->fd, p->speed)) return;
    if (write(p->fd, &zero, 1) < 0) return;  /* the next one will do */
}

static int sc_main(int argc, char **argv) {
    char ports[512] = "", hold = 0;
    for (int i = 1; i < argc; i++) {
        const char *a = argv[i], *v = i + 1 < argc ? argv[i + 1] : "";
        if (!strcmp(a, "--hold")) { hold = 1; continue; }
        char *dst = !strcmp(a, "--ports") ? ports : !strcmp(a, "--state") ? sc_state : !strcmp(a, "--conf") ? sc_conf
                  : !strcmp(a, "--list") ? sc_list : !strcmp(a, "--log") ? sc_log : !strcmp(a, "--avoid") ? sc_avoid
                  : !strcmp(a, "--bootid") ? sc_bootid_path : !strcmp(a, "--cmdline") ? sc_cmdline
                  : !strcmp(a, "--pid") ? sc_pid : NULL;
        if (dst) { snprintf(dst, dst == ports ? sizeof ports : 128, "%s", v); i++; continue; }
        if (!strcmp(a, "--listen")) { sc_listen = atoi(v); i++; continue; }
        if (!strcmp(a, "--wake")) { sc_wake_ms = atoi(v) > 0 ? atoi(v) : SC_WAKE_MS; i++; continue; }
        if (!strcmp(a, "--probe")) { sc_probe = atoi(v); i++; continue; }
        if (!strcmp(a, "--slow-probe")) { sc_slow_probe = atoi(v); i++; continue; }
    }
    int64_t t0 = now_ms();
    char text[256];
    sc_read_file(sc_bootid_path, text, sizeof text);
    if (sscanf(text, "%63s", sc_boot) != 1) snprintf(sc_boot, sizeof sc_boot, "-");
    char hung[96];
    sc_check_log(hung, sizeof hung);

    /* The ports: every /dev/ttyS* but ttyS0 and the kernel's console. */
    char console[32] = "";
    sc_read_file(sc_cmdline, text, sizeof text);
    char *c = strstr(text, "console=");
    if (c) sscanf(c + 8, "%31[A-Za-z0-9]", console);
    glob_t g = {0};
    if (ports[0]) {
        for (char *tok = strtok(ports, " "); tok && sc_n < SC_MAX; tok = strtok(NULL, " ")) {
            snprintf(sc[sc_n].path, sizeof sc[sc_n].path, "%s", tok);
            sc_n++;
        }
    } else if (glob("/dev/ttyS*", 0, NULL, &g) == 0) {
        for (size_t i = 0; i < g.gl_pathc && sc_n < SC_MAX; i++) {
            const char *name = strrchr(g.gl_pathv[i], '/') + 1;
            if (!strcmp(name, "ttyS0") || (console[0] && !strcmp(name, console))) continue;
            snprintf(sc[sc_n].path, sizeof sc[sc_n].path, "%s", g.gl_pathv[i]);
            sc_n++;
        }
        globfree(&g);
    }
    int open_n = 0;
    for (int i = 0; i < sc_n; i++) {
        sc_port *p = &sc[i];
        p->fd = open(p->path, O_RDWR | O_NOCTTY | O_NONBLOCK);
        if (p->fd < 0) { p->done = 1; continue; }
        p->orig = p->speed = sc_get_speed(p->fd);
        open_n++;
    }

    /* 1. The saved flight controller, if it still answers at its speed. */
    char saved[512], sport[64] = "", sproto[16] = "", svariant[16] = "", rcport[64] = "";
    int sbaud = 0, quick = 0, rcbaud = 0, rcknown = 0;
    sc_read_file(sc_conf, saved, sizeof saved);
    for (char *line = strtok(saved, "\n"); line; line = strtok(NULL, "\n")) {
        if (!strncmp(line, "port=", 5)) snprintf(sport, sizeof sport, "%s", line + 5);
        else if (!strncmp(line, "baud=", 5)) sbaud = atoi(line + 5);
        else if (!strncmp(line, "protocol=", 9)) snprintf(sproto, sizeof sproto, "%s", line + 9);
        else if (!strncmp(line, "variant=", 8)) snprintf(svariant, sizeof svariant, "%s", line + 8);
        else if (!strncmp(line, "rc=", 3)) {
            /* «rc=<port> <speed> CRSF»: the flight controller's receiver input; «rc=none»: there was none */
            rcknown = 1;
            if (sscanf(line + 3, "%63s %d", rcport, &rcbaud) != 2 || strncmp(rcport, "/dev/", 5)) rcport[0] = 0;
        }
    }
    for (int i = 0; i < sc_n && sport[0] && sbaud > 0 && rcknown; i++) {
        sc_port *p = &sc[i];
        if (p->fd < 0 || strcmp(p->path, sport) || sc_is_avoided(p->path, sbaud)) continue;
        if (sc_change(p, sbaud) != 0) break;
        int one[1] = {i};
        p->len = 0;
        sc_ask(p);  /* MSP and MAVLink answer at once; streams come anyway */
        sc_listen_for(one, 1, 1000);
        if (p->proto[0] && !strcmp(p->proto, sproto)) { p->done = 1; quick = 1; }
        else p->proto[0] = 0;
        break;
    }
    /* The saved receiver input too (only listened to: the flight controller's CRSF telemetry), else a full scan. */
    if (quick && rcport[0] && strcmp(rcport, sport)) {
        quick = 0;
        for (int i = 0; i < sc_n; i++) {
            sc_port *p = &sc[i];
            if (p->fd < 0 || strcmp(p->path, rcport) || sc_is_avoided(p->path, rcbaud)) continue;
            if (sc_change(p, rcbaud) != 0) break;
            int one[1] = {i};
            p->len = 0;
            sc_listen_for(one, 1, 1000);
            if (!strcmp(p->proto, "CRSF") && strcmp(p->variant, "RX")) { p->done = 1; quick = 1; }
            else p->proto[0] = 0;
            break;
        }
        if (!quick)
            for (int i = 0; i < sc_n; i++)  /* the main one is found: the full scan looks only at the others */
                if (!strcmp(sc[i].path, sport)) sc[i].done = 1;
    }

    /* 2. Every port at every speed (the saved one first), unless the saved one answered. */
    if (!quick) {
        int speeds[16], ns = 0;
        if (sbaud > 0) speeds[ns++] = sbaud;
        for (unsigned i = 0; i < sizeof sc_speeds / sizeof sc_speeds[0]; i++)
            if (sc_speeds[i] != sbaud) speeds[ns++] = sc_speeds[i];
        for (int s = 0; s < ns; s++) {
            int want[SC_MAX], nw = 0;
            for (int i = 0; i < sc_n; i++) {
                sc_port *p = &sc[i];
                if (p->fd < 0 || p->proto[0] || sc_is_avoided(p->path, speeds[s])) continue;
                if (sc_change(p, speeds[s]) != 0) continue;  /* a speed this UART cannot take */
                want[nw++] = i;
            }
            if (!nw) continue;
            sc_look(want, nw, speeds[s]);
        }
    }

    /* Ports without a flight controller go back to the speed they had. The saved flight controller's own ports wait at
     * its speeds instead: it may only be silent yet (its power comes later, a slow start), and now, before the video
     * starts, is the last moment a speed may be changed. The agent then reads it the moment it speaks. */
    int late = -1, later = -1;  /* …its receiver input and itself, silent at the scan */
    for (int i = 0; i < sc_n; i++) {
        sc_port *p = &sc[i];
        if (p->fd < 0 || p->proto[0]) continue;
        int is_main = !strcmp(p->path, sport), is_rc = rcport[0] && !strcmp(p->path, rcport);  /* one CRSF wire: both */
        int wait = is_main ? sbaud : is_rc ? rcbaud : 0;
        if (wait > 0 && !sc_is_avoided(p->path, wait) && sc_change(p, wait) == 0) {
            if (p->stream) continue;  /* something speaks there, and not as it did: not waited for, never written to */
            if (is_main) later = i;
            if (is_rc) late = i;
            continue;
        }
        if (p->orig > 0 && !sc_is_avoided(p->path, p->orig)) sc_change(p, p->orig);
    }

    /* 3. The result. */
    int best = -1;
    for (int i = 0; i < sc_n; i++) {
        sc_port *p = &sc[i];
        if (p->fd < 0 || !p->proto[0]) continue;
        if (best < 0 || (!strcmp(p->path, sport) && strcmp(sc[best].path, sport)) ||
            (strcmp(sc[best].path, sport) && sc_rank(p->proto) < sc_rank(sc[best].proto)))
            best = i;
    }
    static char state[2048], list[1024];
    size_t at = 0, lat = 0;
    sc_add(state, sizeof state, &at, "status=%s\nquick=%d\nms=%lld\nports=%d\n", best >= 0 ? "found" : "none",
                   quick, (long long)(now_ms() - t0), open_n);
    if (best >= 0)
        sc_add(state, sizeof state, &at, "port=%s\nbaud=%d\nprotocol=%s\nvariant=%s\n", sc[best].path,
                       sc[best].speed, sc[best].proto, sc[best].variant);
    for (int i = 0; i < sc_n; i++) {
        sc_port *p = &sc[i];
        if (p->fd < 0) continue;
        if (p->proto[0])
            sc_add(state, sizeof state, &at, "found=%s %d %s %s\n", p->path, p->speed, p->proto,
                           p->variant[0] ? p->variant : "-");
        else if (p->stream)
            sc_add(state, sizeof state, &at, "unknown=%s %d\n", p->path, p->stream);
        if (hold && p->speed > 0) sc_add(list, sizeof list, &lat, "%s %d\n", p->path, p->speed);
    }
    /* The channels' port: the flight controller's CRSF receiver input (the best one itself when it is CRSF). */
    int rc = -1;
    for (int i = 0; i < sc_n; i++) {
        sc_port *p = &sc[i];
        if (p->fd < 0 || strcmp(p->proto, "CRSF") || !strcmp(p->variant, "RX")) continue;
        if (rc < 0 || i == best) rc = i;
    }
    char rcline[96] = "none";
    if (rc >= 0) {
        snprintf(rcline, sizeof rcline, "%s %d CRSF", sc[rc].path, sc[rc].speed);
        sc_add(state, sizeof state, &at, "rc=%s\n", rcline);
    }
    if (best < 0 && later >= 0) {
        /* Nobody answered, but the saved one may still come: the station goes on reading there. */
        sc_add(state, sizeof state, &at, "waiting=%s %d %s %s\n", sc[later].path, sc[later].speed, sproto,
               svariant[0] ? svariant : "-");
        if (late >= 0) sc_add(state, sizeof state, &at, "waiting_rc=%s %d CRSF\n", sc[late].path, sc[late].speed);
    }
    if (hung[0]) sc_add(state, sizeof state, &at, "hung=%s\n", hung);
    if (best >= 0) {
        /* The flash only when the flight controller changed (a quick boot writes nothing). A variant not heard this
         * time (MSP's name may be late) keeps the saved one. */
        char conf[400], same[256], old[512], variant[16];
        snprintf(same, sizeof same, "port=%s\nbaud=%d\nprotocol=%s\n", sc[best].path, sc[best].speed, sc[best].proto);
        sc_read_file(sc_conf, old, sizeof old);
        snprintf(variant, sizeof variant, "%s", sc[best].variant);
        char *was = strstr(old, "variant=");
        if (!variant[0] && !strncmp(old, same, strlen(same)) && was) sscanf(was + 8, "%11[^\n]", variant);
        snprintf(conf, sizeof conf, "%svariant=%s\nrc=%s\n", same, variant, rcline);
        if (strcmp(old, conf)) sc_write_file(sc_conf, conf, 1);
    }
    sc_write_file(sc_list, list, 0);
    sc_write_file(sc_state, state, 0);
    fputs(state, stdout);
    fflush(stdout);
    if (!hold) {
        for (int i = 0; i < sc_n; i++)
            if (sc[i].fd >= 0) close(sc[i].fd);
        return 0;
    }
    /* 4. Held open for the rest of the boot, never read, the receiver input kept awake. O_NOCTTY: setsid gives no
     * controlling terminal. */
    pid_t pid = fork();
    if (pid < 0) return 0;
    if (pid > 0) return 0;
    setsid();
    int null = open("/dev/null", O_RDWR);
    if (null >= 0) { dup2(null, 0); dup2(null, 1); dup2(null, 2); if (null > 2) close(null); }
    snprintf(text, sizeof text, "%d\n", (int)getpid());
    sc_write_file(sc_pid, text, 0);
    if (best < 0) rc = late;  /* nobody answered: the saved receiver input, its controller may still come */
    for (;;) {
        sc_wake(rc >= 0 ? &sc[rc] : NULL);
        poll(NULL, 0, sc_wake_ms);
    }
}

int main(int argc, char **argv) {
    if (argc > 1 && !strcmp(argv[1], "--scan-fc")) return sc_main(argc - 1, argv + 1);
    load_config(argc > 1 ? argv[1] : "/etc/uhagent.conf");
    if (argc > 1) conf_arg = argv[1];
    start_begin();
    if (start_cfg) slot_fresh(&slots[0]);
    take_start();
    signal(SIGPIPE, SIG_IGN);
    pthread_t health;
    pthread_create(&health, NULL, health_loop, NULL);
    pthread_t encoder;
    pthread_create(&encoder, NULL, enc_loop, NULL);
    if (vp_path_conf[0]) snprintf(vp_path, sizeof vp_path, "%s", vp_path_conf);
    if (enc_host[0]) {
        vp_load();
        pthread_t presets;
        pthread_create(&presets, NULL, vp_loop, NULL);
    }
    if (!zone_set && enc_host[0]) snprintf(zone_host, sizeof zone_host, "%s", enc_host);
    if (zone_host[0] && zone_port > 0) {
        memset(&zone_to, 0, sizeof zone_to);
        zone_to.sin_family = AF_INET;
        zone_to.sin_port = htons((uint16_t)zone_port);
        if (inet_pton(AF_INET, zone_host, &zone_to.sin_addr) == 1) zone_sock = socket(AF_INET, SOCK_DGRAM, 0);
    }
    /* IPv6 and IPv4 on one socket (ZeroTier gives IPv6); plain IPv4 where the kernel has no IPv6. */
    int sock = socket(AF_INET6, SOCK_DGRAM, 0);
    if (sock >= 0) {
        int off = 0;
        setsockopt(sock, IPPROTO_IPV6, IPV6_V6ONLY, &off, sizeof off);
        struct sockaddr_in6 addr = {0};
        addr.sin6_family = AF_INET6;
        addr.sin6_port = htons((uint16_t)udp_port);
        addr.sin6_addr = in6addr_any;
        if (bind(sock, (struct sockaddr *)&addr, sizeof addr) < 0) { close(sock); sock = -1; }
    }
    if (sock < 0) {
        sock = socket(AF_INET, SOCK_DGRAM, 0);
        struct sockaddr_in addr4 = {0};
        addr4.sin_family = AF_INET;
        addr4.sin_port = htons((uint16_t)udp_port);
        addr4.sin_addr.s_addr = htonl(INADDR_ANY);
        if (sock < 0 || bind(sock, (struct sockaddr *)&addr4, sizeof addr4) < 0) { perror("uhagent: udp"); return 3; }
    }
    if (prio_on) prio_socket(sock);
    if (enc_host[0]) {
        pthread_t follow;
        follow_init();
        pthread_create(&follow, NULL, follow_loop, NULL);
    }
    if (fec_start() < 0) { perror("uhagent: fec"); return 3; }
    if (control) rc_open(now_ms());
    int64_t next = now_ms(), keys_next = 0;
    slots[0].heard_ms = steer_ms = pilot_asked_ms = agent_start_ms = next;  /* the pilot's silence counts from the agent's start */
    mkdir(keys_dir, 0700);
    struct stat conf_st;
    if (conf_arg && slots[0].id[0] && stat(conf_arg, &conf_st) == 0)
        older_word(slots[0].id, slots[0].node, &conf_st.st_mtim, 1);
    /* Only this thread (Linux: a thread's own nice); the helper threads above were started at 0 and stay there. Not
     * root (tests): refused, nothing else changes. */
    if (prio_on) setpriority(PRIO_PROCESS, 0, AGENT_NICE);
    for (;;) {
        /* Slept to the microsecond: a wait cut to whole milliseconds woke the loop several times a tick for nothing. */
        int64_t due = next;
        if (fc_watch(now_ms()) && fc_next_ms < due) due = fc_next_ms;
        int64_t wait = due * 1000 - now_us();
        if (wait < 0) wait = 0;
        struct timeval tv = {(time_t)(wait / 1000000), (suseconds_t)(wait % 1000000)};
        int64_t now = now_ms();
        fd_set rd;
        FD_ZERO(&rd);
        FD_SET(sock, &rd);
        int top = sock;
        if (fec_sock >= 0 && fec_pct > 0) {  /* spares: each packet at once; only counting: every tick */
            FD_SET(fec_sock, &rd);
            if (fec_sock > top) top = fec_sock;
        }
        if (zone_sock >= 0) {  /* the camera's tracker answers on the zone's socket */
            FD_SET(zone_sock, &rd);
            if (zone_sock > top) top = zone_sock;
        }
        if (select(top + 1, &rd, NULL, NULL, &tv) > 0) {
            if (FD_ISSET(sock, &rd)) {
                /* Every frame waiting (channels, status requests) before the video's spares. */
                for (int k = 0; k < 8; k++) {
                    uint8_t b[9 + 2 * 255 + MAC_LEN];
                    struct sockaddr_storage from;
                    socklen_t fl = sizeof from;
                    int n = (int)recvfrom(sock, b, sizeof b, k ? MSG_DONTWAIT : 0, (struct sockaddr *)&from, &fl);
                    if (n <= 0) break;
                    handle(sock, b, n, &from, fl);
                }
            }
            if (fec_sock >= 0 && fec_pct > 0 && FD_ISSET(fec_sock, &rd)) fec_read(now_ms());
            if (zone_sock >= 0 && FD_ISSET(zone_sock, &rd)) trk_pass(sock);
        }
        now = now_ms();
        /* (also at once when the flight controller has just said «disarmed» and a pilot waits to be forgotten) */
        armed_sure = armed_word && armed_last == 0;
        armed_word = 0;
        if (now >= keys_next || (forget_waits && armed_sure)) {
            keys_take(now);
            keys_next = now + 1000;
        }
        armed_sure = 0;
        armed_note(now);
        roam_tick(sock, now);
        fec_tick(now);
        if (fc_watch(now) && now >= fc_next_ms) {
            fc_read(sock, now);
            fc_flush(sock);
            fc_next_ms += FC_FLUSH_MS;
            if (fc_next_ms <= now) fc_next_ms = now + FC_FLUSH_MS;
        } else if (fc_len && now - fc_first_ms >= FC_FLUSH_MS) {
            fc_flush(sock);
        }
        if (fc_fd >= 0 && !fc_reading(now)) fc_keep(sock, now);
        mav_streams_tick(now);
        if (now < next) continue;
        /* 50 times a second only while the channels may go out or the spares' groups need closing; else 20. */
        int tick = control || fec_pct > 0 ? TICK_MS : IDLE_TICK_MS;
        next += tick;
        if (next < now) next = now + tick;
        if (fec_sock >= 0 && fec_pct <= 0) watch_drain();
        int st = state_at(now);
        const uint16_t *out = NULL;
        int n = 0;
        if (st == ST_ACTIVE || st == ST_HOLD) { out = ch; n = ch_count; }
        else if (st == ST_FAILSAFE && failsafe == FS_VALUES && fs_count) { out = fs_ch; n = fs_count; }
        rc_drain();
        if (!control || !out || !n) {  /* no control, idle or "stop": nothing to the flight controller */
            if (rc_went) rc_stopped();
            continue;
        }
        int fd = rc_open(now);
        if (fd < 0 || rc_speed_bad) continue;  /* at another speed: nothing (never garbage on its receiver input) */
        if (!rc_line_free(fd, now)) continue;  /* the frame before is still on its way: this one would be old */
        int w = rc_write(fd, out, n);
        if (w > 0) { rc_frame_len = w; rc_went = 1; rc_line_took(w); }
        if (w < 0 && errno != EAGAIN) rc_close();
        else sent++;
    }
}
