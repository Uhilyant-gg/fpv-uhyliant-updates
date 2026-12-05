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
 * UART 50 times a second (MSP_SET_RAW_RC or MAVLink RC_CHANNELS_OVERRIDE). When the station's frames stop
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
 * Config, one key=value per line:
 *   key=<32 hex>  udp=5770  control=0|1
 *   port=/dev/ttyS2  baud=115200  protocol=msp|mavlink   (needed only with control=1)
 *   failsafe=stop|hold|values  timeout_ms=500  hold_ms=1000  fs=1500,1500,1000,1500,...
 *   metrics=127.0.0.1:80  temp_cmd=ipcinfo --temp      (tests point them elsewhere)
 *
 * Build: zig cc -target arm-linux-musleabihf -Os -static (tools/build_agent.py). Tests run it natively.
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <pthread.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

#define VERSION 3
#define METRICS_MAX 700 /* bytes of /metrics lines in one status answer */
#define MAX_CH 16
#define KEY_LEN 16
#define MAC_LEN 16
#define TICK_MS 20

enum { FS_STOP, FS_HOLD, FS_VALUES };
enum { ST_IDLE, ST_ACTIVE, ST_HOLD, ST_FAILSAFE };

static char port[128] = "";
static int baud = 115200, mavlink = 0, udp_port = 5770, failsafe = FS_STOP;
static int timeout_ms = 500, hold_ms = 1000;
static uint8_t key[KEY_LEN];
static int have_key = 0;
static uint16_t fs_ch[MAX_CH];
static int fs_count = 0;
static int control = 0;
static char metrics_host[64] = "127.0.0.1";
static int metrics_port = 80;
static char temp_cmd[128] = "ipcinfo --temp";

static uint16_t ch[MAX_CH];
static int ch_count = 0;
static uint32_t last_seq = 0;
static int64_t last_frame_ms = -1;
static uint32_t frames = 0, rejected = 0, sent = 0;
static uint8_t mav_seq = 0;

static int64_t now_ms(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (int64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

static int hexval(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

static void load_config(const char *path) {
    FILE *f = fopen(path, "r");
    char line[512];
    if (!f) { perror("uhagent: config"); exit(2); }
    while (fgets(line, sizeof line, f)) {
        char *v = strchr(line, '=');
        if (!v) continue;
        *v++ = 0;
        v[strcspn(v, "\r\n")] = 0;
        if (!strcmp(line, "port")) snprintf(port, sizeof port, "%s", v);
        else if (!strcmp(line, "control")) control = atoi(v) == 1;
        else if (!strcmp(line, "temp_cmd")) snprintf(temp_cmd, sizeof temp_cmd, "%s", v);
        else if (!strcmp(line, "metrics")) {
            char *colon = strrchr(v, ':');
            if (colon) { *colon = 0; metrics_port = atoi(colon + 1); }
            snprintf(metrics_host, sizeof metrics_host, "%s", v);
        }
        else if (!strcmp(line, "baud")) baud = atoi(v);
        else if (!strcmp(line, "protocol")) mavlink = !strcmp(v, "mavlink");
        else if (!strcmp(line, "udp")) udp_port = atoi(v);
        else if (!strcmp(line, "timeout_ms")) timeout_ms = atoi(v);
        else if (!strcmp(line, "hold_ms")) hold_ms = atoi(v);
        else if (!strcmp(line, "failsafe")) failsafe = !strcmp(v, "hold") ? FS_HOLD : !strcmp(v, "values") ? FS_VALUES : FS_STOP;
        else if (!strcmp(line, "key") && strlen(v) == KEY_LEN * 2) {
            have_key = 1;
            for (int i = 0; i < KEY_LEN; i++) {
                int a = hexval(v[2 * i]), b = hexval(v[2 * i + 1]);
                if (a < 0 || b < 0) { have_key = 0; break; }
                key[i] = (uint8_t)(a * 16 + b);
            }
        } else if (!strcmp(line, "fs")) {
            fs_count = 0;
            for (char *p = strtok(v, ","); p && fs_count < MAX_CH; p = strtok(NULL, ","))
                fs_ch[fs_count++] = (uint16_t)atoi(p);
        }
    }
    fclose(f);
    if (timeout_ms < 100) timeout_ms = 100;
    if (hold_ms < 0) hold_ms = 0;
    if (hold_ms > 5000) hold_ms = 5000;
    if (!have_key || (control && !port[0])) { fprintf(stderr, "uhagent: config needs a key (and a port for control)\n"); exit(2); }
}

static speed_t speed_of(int b) {
    switch (b) {
    case 9600: return B9600;
    case 19200: return B19200;
    case 38400: return B38400;
    case 57600: return B57600;
    case 230400: return B230400;
    case 460800: return B460800;
    case 921600: return B921600;
    default: return B115200;
    }
}

static int open_port(void) {
    int fd = open(port, O_WRONLY | O_NOCTTY | O_NONBLOCK);
    if (fd < 0) return -1;
    struct termios t;
    if (tcgetattr(fd, &t) == 0) {  /* a pty or a file in the tests has no line settings to change */
        cfmakeraw(&t);
        cfsetispeed(&t, speed_of(baud));
        cfsetospeed(&t, speed_of(baud));
        t.c_cflag |= CLOCAL;
        tcsetattr(fd, TCSANOW, &t);
    }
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

static void hmac_sha256(const uint8_t *msg, size_t n, uint8_t out[32]) {
    uint8_t pad[64], inner[32];
    sha256_ctx c;
    memset(pad, 0x36, sizeof pad);
    for (int i = 0; i < KEY_LEN; i++) pad[i] ^= key[i];
    sha256_init(&c); sha256_update(&c, pad, 64); sha256_update(&c, msg, n); sha256_final(&c, inner);
    memset(pad, 0x5c, sizeof pad);
    for (int i = 0; i < KEY_LEN; i++) pad[i] ^= key[i];
    sha256_init(&c); sha256_update(&c, pad, 64); sha256_update(&c, inner, 32); sha256_final(&c, out);
}

static int tag_ok(const uint8_t *msg, size_t n, const uint8_t *tag) {
    uint8_t want[32], d = 0;
    hmac_sha256(msg, n, want);
    for (int i = 0; i < MAC_LEN; i++) d |= want[i] ^ tag[i];  /* constant time */
    return d == 0;
}

/* The camera's health, read in a thread of its own so the 50 Hz control loop never waits for it. */
static pthread_mutex_t health_lock = PTHREAD_MUTEX_INITIALIZER;
static int16_t temp_dc = 0x7FFF;      /* chip temperature, 0.1 °C; 0x7FFF = unknown */
static uint16_t load_c = 0xFFFF;      /* 1-minute load average × 100; 0xFFFF = unknown */
static uint32_t uptime_s = 0;
static int metrics_ok = 0;
static char metrics_text[METRICS_MAX + 1] = "";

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
}

static void read_proc(void) {
    FILE *f = fopen("/proc/loadavg", "r");
    double load = -1, up = -1;
    if (f) { if (fscanf(f, "%lf", &load) != 1) load = -1; fclose(f); }
    f = fopen("/proc/uptime", "r");
    if (f) { if (fscanf(f, "%lf", &up) != 1) up = -1; fclose(f); }
    pthread_mutex_lock(&health_lock);
    load_c = load < 0 ? 0xFFFF : load * 100 > 65000 ? 65000 : (uint16_t)(load * 100 + 0.5);
    uptime_s = up < 0 ? 0 : (uint32_t)up;
    pthread_mutex_unlock(&health_lock);
}

/* majestic's /metrics (no login): only the lines about the video encoder go to the station. */
static void read_metrics(void) {
    static char body[65536];
    char kept[METRICS_MAX + 1] = "";
    size_t used = 0, got = 0;
    int ok = 0, s = socket(AF_INET, SOCK_STREAM, 0);
    if (s >= 0) {
        struct timeval tv = {0, 400000};
        setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
        setsockopt(s, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof tv);
        struct sockaddr_in a = {0};
        a.sin_family = AF_INET;
        a.sin_port = htons((uint16_t)metrics_port);
        if (inet_pton(AF_INET, metrics_host, &a.sin_addr) == 1 && connect(s, (struct sockaddr *)&a, sizeof a) == 0) {
            const char req[] = "GET /metrics HTTP/1.0\r\nHost: localhost\r\nConnection: close\r\n\r\n";
            if (write(s, req, sizeof req - 1) == (ssize_t)(sizeof req - 1)) {
                ssize_t n;
                while (got < sizeof body - 1 && (n = read(s, body + got, sizeof body - 1 - got)) > 0) got += (size_t)n;
            }
        }
        close(s);
    }
    body[got] = 0;
    char *text = strstr(body, "\r\n\r\n");
    if (got > 12 && !strncmp(body, "HTTP/1.", 7) && !strncmp(body + 9, "200", 3) && text) {
        ok = 1;
        char *save = NULL;
        for (char *line = strtok_r(text + 4, "\n", &save); line; line = strtok_r(NULL, "\n", &save)) {
            size_t len = strcspn(line, "\r");
            if (line[0] == '#' || !strstr(line, "venc") || used + len + 1 > METRICS_MAX) continue;
            memcpy(kept + used, line, len);
            used += len;
            kept[used++] = '\n';
        }
        kept[used] = 0;
    }
    pthread_mutex_lock(&health_lock);
    metrics_ok = ok;
    memcpy(metrics_text, kept, used + 1);
    pthread_mutex_unlock(&health_lock);
}

static void *health_loop(void *unused) {
    (void)unused;
    for (int i = 0;; i++) {
        read_proc();
        read_metrics();
        if (i % 5 == 0) read_temp();  /* ipcinfo starts a process: every 5 s is enough for a temperature */
        sleep(1);
    }
    return NULL;
}

static int state_at(int64_t now) {
    if (last_frame_ms < 0) return ST_IDLE;
    int64_t age = now - last_frame_ms;
    if (age <= timeout_ms) return ST_ACTIVE;
    if (failsafe == FS_HOLD && age <= timeout_ms + hold_ms) return ST_HOLD;
    return ST_FAILSAFE;
}

/* Packet: "UH" version type(1 = channels, 2 = status) seq(u32 LE) count(u8) count*u16 LE, then
 * HMAC-SHA256(key, everything before) cut to 16 bytes. */
static void handle(int sock, const uint8_t *b, int n, struct sockaddr_storage *from, socklen_t fromlen) {
    if (n < 9 + MAC_LEN || b[0] != 'U' || b[1] != 'H' || b[2] != VERSION) { rejected++; return; }
    int count = b[8];
    if (count > 32 || n != 9 + 2 * count + MAC_LEN || !tag_ok(b, (size_t)(n - MAC_LEN), b + n - MAC_LEN)) {
        rejected++;
        return;
    }
    uint32_t seq = b[4] | b[5] << 8 | b[6] << 16 | (uint32_t)b[7] << 24;
    int64_t now = now_ms();
    /* Only newer than anything seen with this key (channels and status share the count): no replay. */
    if (seq <= last_seq) { rejected++; return; }
    if (b[3] != 1 && b[3] != 2) { rejected++; return; }
    last_seq = seq;
    if (b[3] == 1) {
        ch_count = count > MAX_CH ? MAX_CH : count;
        for (int i = 0; i < ch_count; i++) {
            uint16_t v = b[9 + 2 * i] | b[10 + 2 * i] << 8;
            ch[i] = v < 800 ? 800 : v > 2200 ? 2200 : v;
        }
        last_frame_ms = now;
        frames++;
    } else if (b[3] == 2) {
        /* Status (little endian): "UH" version 0x82 seq state frames(u32) rejected(u32) age_ms(u16) failsafe
         * control temp(i16, 0.1 °C) load(u16, ×100) uptime(u32 s) flags(bit 0: /metrics read) mlen(u16)
         * then mlen bytes of /metrics lines, then the tag. */
        uint8_t r[32 + METRICS_MAX + MAC_LEN], tag[32];
        int64_t age = last_frame_ms < 0 ? 0xFFFF : now - last_frame_ms;
        r[0] = 'U'; r[1] = 'H'; r[2] = VERSION; r[3] = 0x82;
        memcpy(r + 4, b + 4, 4);
        r[8] = (uint8_t)state_at(now);
        memcpy(r + 9, &frames, 4); memcpy(r + 13, &rejected, 4);
        uint16_t a = age > 0xFFFF ? 0xFFFF : (uint16_t)age;
        r[17] = a & 0xff; r[18] = a >> 8; r[19] = (uint8_t)failsafe; r[20] = (uint8_t)control;
        pthread_mutex_lock(&health_lock);
        uint16_t t = (uint16_t)temp_dc, mlen = (uint16_t)strlen(metrics_text);
        r[21] = t & 0xff; r[22] = t >> 8; r[23] = load_c & 0xff; r[24] = load_c >> 8;
        memcpy(r + 25, &uptime_s, 4);
        r[29] = (uint8_t)(metrics_ok ? 1 : 0);
        r[30] = mlen & 0xff; r[31] = mlen >> 8;
        memcpy(r + 32, metrics_text, mlen);
        pthread_mutex_unlock(&health_lock);
        hmac_sha256(r, 32 + mlen, tag);
        memcpy(r + 32 + mlen, tag, MAC_LEN);
        sendto(sock, r, 32 + mlen + MAC_LEN, 0, (struct sockaddr *)from, fromlen);
        (void)sent;
    }
}

int main(int argc, char **argv) {
    load_config(argc > 1 ? argv[1] : "/etc/uhagent.conf");
    signal(SIGPIPE, SIG_IGN);
    pthread_t health;
    pthread_create(&health, NULL, health_loop, NULL);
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
    int fd = -1;
    int64_t next = now_ms();
    for (;;) {
        int64_t now = now_ms();
        int wait = (int)(next - now);
        if (wait < 0) wait = 0;
        struct timeval tv = {wait / 1000, (wait % 1000) * 1000};
        fd_set rd;
        FD_ZERO(&rd);
        FD_SET(sock, &rd);
        if (select(sock + 1, &rd, NULL, NULL, &tv) > 0) {
            uint8_t b[128];
            struct sockaddr_storage from;
            socklen_t fl = sizeof from;
            int n = (int)recvfrom(sock, b, sizeof b, 0, (struct sockaddr *)&from, &fl);
            if (n > 0) handle(sock, b, n, &from, fl);
        }
        now = now_ms();
        if (now < next) continue;
        next += TICK_MS;
        if (next < now) next = now + TICK_MS;
        int st = state_at(now);
        const uint16_t *out = NULL;
        int n = 0;
        if (st == ST_ACTIVE || st == ST_HOLD) { out = ch; n = ch_count; }
        else if (st == ST_FAILSAFE && failsafe == FS_VALUES && fs_count) { out = fs_ch; n = fs_count; }
        if (!control || !out || !n) continue;  /* no control, idle or "stop": nothing to the flight controller */
        if (fd < 0) fd = open_port();
        if (fd < 0) continue;
        int w = mavlink ? write_mavlink(fd, out, n) : write_msp(fd, out, n);
        if (w < 0 && errno != EAGAIN) { close(fd); fd = -1; }
        else sent++;
    }
}
