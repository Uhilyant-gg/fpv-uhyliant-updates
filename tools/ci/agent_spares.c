/* The camera agent's spare packets on ARM: gf_add by NEON gives the same bytes as the plain table, for every factor,
 * length and alignment, and writes nothing past the end. Built and run by agent_spares.py; with a number (on a camera,
 * by hand): also the time of one packet, the table against gf_add. */
#define main agent_main
#include "../../src/agent/uhagent.c"
#undef main

static void plain(uint8_t *a, const uint8_t *s, int n, uint8_t c) {
    const uint8_t *t = gf_mul[c];
    for (int b = 0; b < n; b++) {
        a[b] ^= t[s[b]];
        __asm__ volatile("" ::: "memory");
    }
}

static double us(void) {
    struct timespec t;
    clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &t);
    return t.tv_sec * 1e6 + t.tv_nsec / 1e3;
}

int main(int argc, char **argv) {
    static uint8_t s[1520], x[1520], y[1520];
#ifndef __ARM_NEON
    puts("built without NEON: the spares would take the camera's core again");
    return 2;
#endif
    gf_init();
    for (int i = 0; i < 1520; i++) s[i] = (uint8_t)(i * 7 + (i >> 8));
    for (int c = 0; c < 256; c++)
        for (int n = 0; n <= 1502; n += n < 70 ? 1 : 179)
            for (int o = 0; o < 4; o++) {
                gf_add(x + o, s + 3 - o, n, (uint8_t)c);
                plain(y + o, s + 3 - o, n, (uint8_t)c);
                if (memcmp(x, y, sizeof x)) {
                    printf("other bytes: factor %d, length %d, offset %d\n", c, n, o);
                    return 1;
                }
            }
    puts("the spares: the same bytes as by the table");
    int times = argc > 1 ? atoi(argv[1]) : 0;
    if (times > 0) {
        double a = us();
        for (int i = 0; i < times; i++) plain(y, s, 1384, (uint8_t)i);
        double b = us();
        for (int i = 0; i < times; i++) gf_add(x, s, 1384, (uint8_t)i);
        printf("one packet: the table %.1f us, gf_add %.1f us\n", (b - a) / times, (us() - b) / times);
    }
    return 0;
}
