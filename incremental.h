/* 65tass, phase 8. Distributed under GPL v2 or later. */
#ifndef INCREMENTAL_H
#define INCREMENTAL_H
#include <stdio.h>
#include "stdbool.h"

extern bool incremental_begin(int, char **, int);
extern void incremental_input(const char *, FILE *, int);
extern void incremental_header(FILE *);
extern bool incremental_commit(void);
extern void incremental_destroy(void);
#endif
