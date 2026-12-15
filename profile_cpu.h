/* 65tass, phase 12. GPL v2 or later. Internal profiler state. */
#ifndef PROFILE_CPU_H
#define PROFILE_CPU_H
#include "inttypes.h"
#include "stdbool.h"

#define ADDRESS_COUNT 65536u
#define MAX_EVENTS 128
#define MAX_DEPTH 256

struct prof_cost {
    uint64_t hits, cycles;
};
struct prof_site {
    struct prof_cost cost;
    const char *file;
    linenum_t line;
    uint64_t crosses;
    uint8_t opcode;
    bool changed;
};
struct prof_function {
    uint64_t calls, self, total, sum, peak, partial;
    unsigned int active;
};
struct prof_event {
    uint64_t request, entry, elapsed, cycles;
    unsigned int line, depth, handler;
    bool second;
    const char *exit;
};
struct prof_line {
    uint64_t count, second, cycles, peak, min_delay, max_delay;
    uint64_t pairs, pair_cycles, pair_peak;
};
struct prof_frame {
    struct prof_function *fn;
    struct prof_event *event;
    uint64_t cycles;
    uint64_t request;
    uint64_t second_cycles;
    unsigned int line;
    uint8_t sp;
    bool irq, second, recursive;
};
struct prof_cpu {
    uint8_t mem[ADDRESS_COUNT], valid[ADDRESS_COUNT];
    uint8_t a, x, y, sp, flags;
    uint16_t pc;
    unsigned int stop, vector, depth, irq_depth;
    uint64_t clock, limit, instructions, irq_cycles, interrupts;
    struct prof_frame stack[MAX_DEPTH];
    struct prof_function function[2][ADDRESS_COUNT]; /* JSR and IRQ */
    struct prof_site site[ADDRESS_COUNT];
    struct prof_cost op[256];
    /* Raster positions use zero-based lines and cycle offsets. */
    unsigned int lines, period, compare, trigger_line;
    bool pending, masked, failed;
    uint64_t requested, nested, doubles, max_latency;
    struct prof_line line[312];
    struct prof_event events[MAX_EVENTS];
    const char *reason;
};
extern void profile_execute(struct prof_cpu *);
extern const char *profile_mnemonic(uint8_t, char [4]);
#endif
