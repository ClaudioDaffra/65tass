/* 65tass CPU profiling, GPL v2 or later. */
#ifndef PROFILE_H
#define PROFILE_H
#include "stdbool.h"
#include "inttypes.h"

struct Memblocks;
enum profile_mode { PROFILE_OFF, PROFILE_ASM, PROFILE_PRG };
struct profile_options {
    enum profile_mode mode;
    const char *start, *stop, *cycles, *report, *raster, *frames, *vector, *top;
    const char *labels, *map;
};

extern bool profile_init(int, char **);
extern void profile_source(address_t, address_t, const char *, linenum_t);
extern void profile_hint(address_t, unsigned int, const char *, linenum_t, const char *, int);
extern bool profile_run(const struct Memblocks *);
extern void profile_destroy(void);
#endif
