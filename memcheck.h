/* 65tass memory checks. GPL-2.0-or-later */
#ifndef MEMCHECK_H
#define MEMCHECK_H
#include <stdio.h>
#include "stdbool.h"
#include "inttypes.h"

struct section_s;

extern void memcheck_reset(void);
extern void memcheck_add(address_t, bool, linepos_t);
extern void memcheck_run(void);
extern void memcheck_print(FILE *, const struct section_s *);
extern void memcheck_destroy(void);
#endif
