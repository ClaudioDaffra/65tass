/*
    $Id$

    This program is free software; you can redistribute it and/or modify
    it under the terms of the GNU General Public License as published by
    the Free Software Foundation; either version 2 of the License, or
    (at your option) any later version.

    This program is distributed in the hope that it will be useful,
    but WITHOUT ANY WARRANTY; without even the implied warranty of
    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
    GNU General Public License for more details.

    You should have received a copy of the GNU General Public License along
    with this program; if not, write to the Free Software Foundation, Inc.,
    51 Franklin Street, Fifth Floor, Boston, MA 02110-1301 USA.

*/
#ifndef ARGUMENTS_H
#define ARGUMENTS_H
#include "stdbool.h"
#include "inttypes.h"
#include "profile.h"

struct Namespace;

typedef enum Output_types {
    OUTPUT_CBM, OUTPUT_RAW, OUTPUT_NONLINEAR, OUTPUT_FLAT, OUTPUT_XEX,
    OUTPUT_APPLE, OUTPUT_IHEX, OUTPUT_SREC, OUTPUT_MHEX, OUTPUT_PGX,
    OUTPUT_PGZ, OUTPUT_CODY, OUTPUT_WDC
} Output_types;

typedef enum Symbollist_types {
    LABEL_64TASS, LABEL_VICE, LABEL_VICE_NUMERIC, LABEL_DUMP, LABEL_EXPORT,
    LABEL_SIMPLE, LABEL_MESEN, LABEL_CTAGS
} Symbollist_types;

typedef enum Caret_types {
    CARET_ALWAYS, CARET_MACRO, CARET_NEVER
} Caret_types;

typedef enum Color_types {
    COLOR_ALWAYS, COLOR_AUTO, COLOR_NEVER
} Color_types;

struct argpos_s {
    uint32_t start;
    linenum_t line;
    linecpos_t pos;
};

struct output_s {
    struct argpos_s name_pos;
    const char *name;
    const char *section;
    struct argpos_s mapname_pos;
    const char *mapname;
    struct argpos_s exec_pos;
    uval_t exec;
    struct argpos_s record_size_pos;
    uval_t record_size;
    Output_types mode;
    bool append;
    bool longaddr;
    bool mapappend;
    bool mapfile;
};

struct error_output_s {
    struct argpos_s name_pos;
    const char *name;
    Caret_types caret;
    Color_types color;
    bool warning;
    bool no_output;
    bool append;
    struct argpos_s json_pos;   /* 65tass: --error-json */
    const char *json;
    bool json_append;
};

struct symbol_output_s {
    struct argpos_s name_pos;
    const char *name;
    struct argpos_s space_pos;
    struct Namespace *space;
    const char *section;
    const char *add_prefix;
    Symbollist_types mode;
    bool append;
};

struct list_output_s {
    struct argpos_s name_pos;
    const char *name;
    bool monitor;
    bool source;
    bool linenum;
    bool verbose;
    bool append;
    bool cycles;     /* 65tass: --list-cycles */
    bool classic;    /* 65tass: --list-classic (64tass tab layout) */
};

struct make_output_s {
    struct argpos_s name_pos;
    const char *name;
    bool phony;
    bool append;
};

struct source_map_output_s {   /* 65tass: --source-map, --source-map-vice */
    struct argpos_s name_pos;
    const char *name;
    struct argpos_s vice_pos;
    const char *vice;
};

struct arguments_data_s {
    uint8_t *data;
    size_t len;
};

struct include_list_s {
    struct include_list_s *next;
#if __STDC_VERSION__ >= 199901L
    char path[];
#elif __GNUC__ >= 3
    char path[];
#else
    char path[1];
#endif
};

enum memory_target { MEMORY_OFF, MEMORY_C64, MEMORY_C65 };

struct arguments_s {
    bool quiet;
    bool to_ascii;
    bool longbranch;
    bool tasmcomp;
    uint8_t caseinsensitive;
    struct output_s *output;
    size_t output_len;
    const struct cpu_s *cpumode;
    struct symbol_output_s *symbol_output;
    size_t symbol_output_len;
    struct include_list_s *include;
    struct list_output_s list;
    struct make_output_s make;
    struct arguments_data_s defines;
    struct arguments_data_s commandline;
    struct error_output_s error;
    struct argpos_s tab_size_pos;
    unsigned int tab_size;
    struct source_map_output_s source_map;
    enum memory_target memory;
    uint8_t bank[4]; /* $01 on C64, MAP registers A,X,Y,Z on C65 */
    struct argpos_s report_pos;
    const char *opt_report;
    bool incremental;
    struct profile_options profile;
};

struct diagnostics_s {
    bool shadow;
    bool strict_bool;
    bool optimize;
    bool implied_reg;
    bool jmp_bug;
    struct {
        bool pc;
        bool mem;
        bool addr;
        bool dpage;
        bool bank0;
        bool pbank;
    } wrap;
    bool label_left;
    bool branch_page;
    bool deprecated;
    bool old_equal;
    bool portable;
    struct {
        bool macro;
        bool consts;
        bool label;
        bool variable;
    } unused;
    bool case_symbol;
    bool immediate;
    bool float_compare;
    bool leading_zeros;
    bool alias;
    bool pitfalls;
    bool star_assign;
    bool ignored;
    bool long_branch;
    bool altmode;
    bool align;
    bool page;
    bool macro_prefix;
    bool float_round;
    bool size_larger;
    bool priority;
    bool memory;
    bool register_use, suspicious_address, cpu_model;
};

extern int init_arguments(int *, char ***);
extern void destroy_arguments(void);
extern struct arguments_s arguments;
extern struct diagnostics_s diagnostics, diagnostic_errors;

static inline bool optimize_active(void) {
    return diagnostics.optimize || arguments.opt_report != NULL;
}

static inline bool analysis_active(void) {
    return optimize_active() || diagnostics.register_use
        || diagnostics.suspicious_address || diagnostics.cpu_model;
}

#endif
