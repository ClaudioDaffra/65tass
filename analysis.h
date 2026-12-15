/* 65tass, phase 7. Distributed under GPL v2 or later. */
#ifndef ANALYSIS_H
#define ANALYSIS_H
#include "stdbool.h"
#include "inttypes.h"

typedef enum {
    OPT_REMOVE, OPT_NEVER, OPT_REPLACE, OPT_SIMPLIFY, OPT_REVIEW, OPT_TAIL
} Opt_action;

extern void analysis_reset(void);
extern void analysis_boundary(void);
extern void analysis_write(void);
extern void analysis_destroy(void);
extern bool analysis_instruction(unsigned int, uint32_t, int, linepos_t);
extern void analysis_immediate(unsigned int, unsigned int, uint32_t, linepos_t);
extern void analysis_suggest(Opt_action, const char *);
#endif
