/* 65tass: static placement checks for the C64 and C65. GPL-2.0-or-later */
#include "memcheck.h"
#include <string.h>
#include "64tass.h"
#include "arguments.h"
#include "error.h"
#include "macro.h"
#include "section.h"

/* Preserve origin and kind before the output writer merges overlapping
   blocks. Each run is linear in all three address spaces. */
struct run_s {
    address_t pc, offset, physical, len;
    const struct section_s *section;
    const struct file_list_s *file;
    struct linepos_s point;
    bool code, mapped;
};

static struct run_s *runs;
static size_t count, capacity;

void memcheck_reset(void) {
    count = 0;
}

void memcheck_destroy(void) {
    free(runs);
    runs = NULL;
    count = capacity = 0;
}

/* C65 System Specification 2.3.4: each half has a four-bit block
   mask and a twelve-bit additive page offset. */
static address_t translate(address_t pc, bool *mapped) {
    const uint8_t *reg = arguments.bank + ((pc & 0x8000) ? 2 : 0);
    *mapped = arguments.memory == MEMORY_C65 && pc <= 0xffff &&
              (reg[1] & (0x10u << ((pc >> 13) & 3))) != 0;
    if (!*mapped) return pc;
    return (pc + ((address_t)reg[0] << 8) + ((address_t)(reg[1] & 15) << 16)) & 0xfffff;
}

static const char *region(address_t addr) {
    if (addr < 2) return "CPU port (zero page)";
    if (addr < 0x100) return "zero page";
    if (addr < 0x200) return "stack";
    if (arguments.memory == MEMORY_C65) {
        if (addr >= 0x100000) return "outside C65 address space";
        if (addr >= 0x80000) return NULL;
        if (addr >= 0x40000) return "reserved expansion area";
        if (addr >= 0x20000) return "system ROM";
    } else {
        unsigned int port = arguments.bank[0] & 7;
        if (addr >= 0x10000) return "outside C64 address space";
        if (addr >= 0xe000) return (port & 2) ? "RAM under KERNAL ROM" : NULL;
        if (addr >= 0xd000 && (port & 3)) return (port & 4) ? "I/O" : "RAM under character ROM";
        if (addr >= 0xa000 && addr < 0xc000 && (port & 3) == 3) return "RAM under BASIC ROM";
    }
    return NULL;
}

/* All bank boundaries and hardware regions start on 4K boundaries
   except the CPU port, zero page and stack. */
static address_t available(address_t a) {
    if (a < 2) return 2 - a;
    if (a < 0x100) return 0x100 - a;
    if (a < 0x200) return 0x200 - a;
    return 0x1000 - (a & 0xfff);
}

void memcheck_add(address_t len, bool code, linepos_t point) {
    address_t pc = current_address->l_address;
    address_t off = current_address->address;
    while (len != 0) {
        struct run_s *r;
        bool mapped;
        address_t phys = translate(pc, &mapped);
        address_t n = available(pc);
        if (n > available(off)) n = available(off);
        if (n > available(phys)) n = available(phys);
        if (n > len) n = len;

        if (count == capacity) {
            size_t grow = capacity ? capacity : 512;
            extend_array(&runs, &capacity, grow);
        }
        r = &runs[count++];
        r->pc = pc;
        r->offset = off;
        r->physical = phys;
        r->len = n;
        r->mapped = mapped;
        r->code = code;
        r->section = current_section;
        r->file = current_file_list;
        r->point = *point;
        r->point.pos = macro_error_translate2(point->pos);
        pc = (pc + n) & all_mem;
        off = (off + n) & all_mem2;
        len -= n;
    }
}

static bool selected(const struct run_s *r, const struct section_s *root) {
    const struct section_s *s = r->section;
    while (s != root) {
        if (s == NULL || s->defpass != pass) return false;
        s = s->parent;
    }
    return true;
}

static const char *kind(const struct run_s *r) {
    return r->code ? "code" : "data";
}

static const char *machine(void) {
    return arguments.memory == MEMORY_C64 ? "C64" : "C65";
}

static bool same_region(address_t a, address_t b) {
    const char *x = region(a), *y = region(b);
    return x == y || (x != NULL && y != NULL && strcmp(x, y) == 0);
}

/* Report a contiguous area once, retaining the individual source
   coordinates in runs[] for the two overlap sweeps. */
static size_t group(size_t i, struct run_s *r) {
    *r = runs[i++];
    while (i < count) {
        const struct run_s *next = runs + i;
        if (next->section != r->section || next->file != r->file ||
            next->code != r->code || next->mapped != r->mapped ||
            next->pc != r->pc + r->len || next->physical != r->physical + r->len ||
            next->offset != r->offset + r->len || next->offset < r->offset ||
            !same_region(next->physical, r->physical) ||
            !same_region(next->offset, r->offset)) break;
        r->len += next->len;
        i++;
    }
    return i;
}

static void check_region(const struct run_s *r, address_t addr, const char *view) {
    const char *name = region(addr);
    char msg[256];
    int n;
    if (name == NULL) return;
    n = sprintf(msg, "%s %s in %s at %s $%04" PRIxaddress, machine(), kind(r), name, view, addr);
    if (r->len > 1) n += sprintf(msg + n, "-$%04" PRIxaddress, addr + r->len - 1);
    if (r->pc != addr || r->offset != addr || r->physical != addr) {
        n += sprintf(msg + n, " (CPU $%04" PRIxaddress ", output $%04" PRIxaddress
                     ", physical $%04" PRIxaddress ")", r->pc, r->offset, r->physical);
    }
    if (arguments.memory == MEMORY_C64) sprintf(msg + n, " ($01=$%02x)", arguments.bank[0]);
    err_msg_memory(r->file, &r->point, msg, false);
}

struct interval_s {
    const struct run_s *run;
    address_t start, len;
};

static int by_start(const void *a, const void *b) {
    const struct interval_s *x = a, *y = b;
    if (x->start != y->start) return x->start < y->start ? -1 : 1;
    return x->run == y->run ? 0 : (x->run < y->run ? -1 : 1);
}

/* The interval reaching farthest to the right witnesses a conflict
   whenever a new interval starts inside the union of earlier ones. */
static void overlaps(struct interval_s *v, size_t n, bool physical) {
    size_t i;
    const struct interval_s *prev;
    if (n < 2) return;
    for (i = 0; i < n; i++) v[i].start = physical ? v[i].run->physical : v[i].run->offset;
    qsort(v, n, sizeof *v, by_start);
    prev = v;
    for (i = 1; i < n; i++) {
        const struct run_s *a = prev->run, *b = v[i].run;
        address_t delta = v[i].start - prev->start;
        if (delta < prev->len && !(physical && a->offset + delta == b->offset)) {
            char msg[192];
            int used;
            address_t len = prev->len - delta;
            if (len > v[i].len) len = v[i].len;
            used = sprintf(msg, "%s %s overlaps %s at %s $%04" PRIxaddress,
                           machine(), kind(b), kind(a), physical ? "physical" : "output", v[i].start);
            if (len > 1) used += sprintf(msg + used, "-$%04" PRIxaddress, v[i].start + len - 1);
            if (b->pc != a->pc + delta) {
                sprintf(msg + used, " (CPU $%04" PRIxaddress " and $%04" PRIxaddress ")", b->pc, a->pc + delta);
            } else if (b->offset != a->offset + delta) {
                sprintf(msg + used, " (output $%04" PRIxaddress " and $%04" PRIxaddress ")", b->offset, a->offset + delta);
            }
            err_msg_memory(b->file, &b->point, msg, false);
            /* Identify the line at the intersection within the earlier run. */
            while (delta >= a->len) {
                delta -= a->len;
                a++;
            }
            err_msg_memory(a->file, &a->point, "other bytes emitted here", true);
        }
        if (v[i].start + (uint64_t)v[i].len > prev->start + (uint64_t)prev->len) prev = v + i;
    }
}

void memcheck_run(void) {
    struct interval_s *v;
    size_t i, j;
    const uint8_t *saved = pline;
    struct linepos_s pos = lpoint;
    if (count == 0) return;
    new_array(&v, count);
    /* Check distinct outputs separately, including --output-section. */
    for (j = 0; j < (arguments.output_len ? arguments.output_len : 1); j++) {
        const struct section_s *root = arguments.output_len == 0 ? &root_section :
            find_this_section(arguments.output[j].section);
        size_t n = 0;
        if (root == NULL) continue;
        for (i = 0; i < count;) {
            struct run_s r;
            size_t end = group(i, &r);
            if (selected(&r, root)) {
                check_region(&r, r.physical, "physical");
                if (r.offset != r.physical) check_region(&r, r.offset, "output");
                v[n].run = runs + i;
                v[n++].len = r.len;
            }
            i = end;
        }
        overlaps(v, n, false);
        overlaps(v, n, true);
    }
    free(v);
    pline = saved;
    lpoint = pos;
}

void memcheck_print(FILE *f, const struct section_s *root) {
    size_t i;
    const uint8_t *bank = arguments.bank;
    if (root == NULL) root = &root_section;
    if (arguments.memory == MEMORY_C64) fprintf(f, "\n\nC64 $01=$%02x", bank[0]);
    else fprintf(f, "\n\nC65 MAP A,X,Y,Z=$%02x,$%02x,$%02x,$%02x", bank[0], bank[1], bank[2], bank[3]);
    fputs("\nKind  CPU  Output  Physical  Bytes  Mapping", f);
    for (i = 0; i < count;) {
        struct run_s r;
        const char *name;
        i = group(i, &r);
        if (!selected(&r, root)) continue;
        name = region(r.physical);
        fprintf(f, "\n%s $%04" PRIxaddress " $%04" PRIxaddress " $%05" PRIxaddress " %" PRIuaddress " %s%s",
                kind(&r), r.pc, r.offset, r.physical, r.len, r.mapped ? "MAP " : "",
                name != NULL ? name : (arguments.memory == MEMORY_C64 ? "RAM" : "memory"));
    }
}
