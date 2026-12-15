/* 65tass CPU profiling and reports. GPL v2 or later. */
#include "profile.h"
#include <stdio.h>
#include <string.h>
#include <ctype.h>
#include <sys/stat.h>
#ifdef _WIN32
#include <wchar.h>
#endif
#include "profile_cpu.h"
#include "arguments.h"
#include "64tass.h"
#include "opcodes.h"
#include "memblocksobj.h"
#include "variables.h"
#include "namespaceobj.h"
#include "labelobj.h"
#include "codeobj.h"
#include "unicode.h"

#define MAX_CYCLES UINT64_C(1000000000000)
#define OPT arguments.profile

struct row {
    uint64_t cycles, hits;
    unsigned int id;
    const char *file;
    linenum_t line;
};

/* Allocate only for explicit profiling. Storage does not grow with runtime. */
static struct {
    struct prof_cpu cpu;
    char *names[ADDRESS_COUNT], *files[ADDRESS_COUNT];
    struct {
        const char *advice;
        unsigned int opcode, saving;
    } hint[ADDRESS_COUNT];
    struct row rows[2 * ADDRESS_COUNT];
    unsigned int start, stop, top;
    const char *input;
    bool bad_cpu, conflict;
    const char *last_file;
} *prof;

static bool problem(const char *msg) {
    fprintf(stderr, "65tass: profile: %s\n", msg);
    return false;
}

static bool number(const char *s, uint64_t limit, uint64_t *result) {
    unsigned int base = 10;
    uint64_t n = 0;
    if (*s == '$') { s++; base = 16; }
    else if (*s == '0' && (s[1] == 'x' || s[1] == 'X')) { s += 2; base = 16; }
    if (!*s) return false;
    while (*s) {
        unsigned int d = (unsigned char)*s++;
        if (d >= '0' && d <= '9') d -= '0';
        else if ((d | 32) >= 'a' && (d | 32) <= 'f') d = (d | 32) - 'a' + 10;
        else return false;
        if (d >= base || n > limit / base || n * base + d > limit) return false;
        n = n * base + d;
    }
    *result = n;
    return true;
}

static bool collision(const char *path, bool output) {
    const char *report = OPT.report ? OPT.report : "-";
    if (!path) return false;
    if (dash_name(report)) return output && dash_name(path);
#ifdef _WIN32
    {
        wchar_t *a, *b, *x, *y;
        bool same;
        if (!_stricmp(path, report)) return true;
        a = utf8_to_wchar(path, SIZE_MAX);
        b = utf8_to_wchar(report, SIZE_MAX);
        x = a ? _wfullpath(NULL, a, 0) : NULL;
        y = b ? _wfullpath(NULL, b, 0) : NULL;
        same = x && y && !_wcsicmp(x, y);
        free(x); free(y); free(a); free(b);
        return same;
    }
#else
    {
        struct stat a, b;
        return !strcmp(path, report) || (stat(path, &a) == 0 && stat(report, &b) == 0 &&
                a.st_dev == b.st_dev && a.st_ino == b.st_ino);
    }
#endif
}

bool profile_init(int argc, char **argv) {
    struct prof_cpu *c;
    int j;
    size_t i;
    uint64_t n;
    if (!OPT.mode) {
        if (OPT.start || OPT.stop || OPT.cycles || OPT.report || OPT.raster || OPT.frames ||
                OPT.vector || OPT.top || OPT.labels || OPT.map) return problem("specify --profile or --profile-prg");
        return true;
    }
    if (arguments.cpumode != &c6502 && arguments.cpumode != &c6502i)
        return problem("only NMOS 6502/6510 supported");
    if (OPT.mode == PROFILE_PRG) {
        if (argc != 1 || arguments.output_len || arguments.symbol_output_len || arguments.list.name ||
                arguments.make.name || arguments.source_map.name || arguments.source_map.vice ||
                arguments.opt_report || arguments.error.json || arguments.error.name)
            return problem("--profile-prg expects one PRG without assembler outputs");
    } else if (OPT.labels || OPT.map) return problem("--profile-labels and --profile-map require --profile-prg");
    for (j = 0; j < argc; j++)
        if (collision(argv[j], false)) return problem("report conflicts with input");
    if (collision(OPT.labels, false) || collision(OPT.map, false) ||
        collision(arguments.opt_report, true) || collision(arguments.list.name, true) ||
        collision(arguments.make.name, true) || collision(arguments.source_map.name, true) ||
        collision(arguments.source_map.vice, true) || collision(arguments.error.json, true) ||
        collision(arguments.error.name, true)) return problem("report conflicts with another file");
    for (i = 0; i < arguments.output_len; i++)
        if (collision(arguments.output[i].name, true) || collision(arguments.output[i].mapname, true))
            return problem("report conflicts with output");
    for (i = 0; i < arguments.symbol_output_len; i++)
        if (collision(arguments.symbol_output[i].name, true)) return problem("report conflicts with labels");

    prof = calloc(1, sizeof *prof);
    if (!prof) return problem("out of memory");
    prof->input = argv[0];
    prof->start = prof->stop = ADDRESS_COUNT;
    prof->top = ADDRESS_COUNT * 2;
    c = &prof->cpu;
    c->vector = 0xfffe;
    c->limit = 1000000;
    if (OPT.top) {
        if (!number(OPT.top, prof->top, &n) || !n) return problem("invalid --profile-top");
        prof->top = (unsigned int)n;
    }
    if (OPT.cycles && (!number(OPT.cycles, MAX_CYCLES, &c->limit) || !c->limit))
        return problem("invalid --profile-cycles");
    if (OPT.raster || OPT.frames) {
        if (!OPT.raster || !strcmp(OPT.raster, "pal")) { c->period = 63; c->lines = 312; }
        else if (!strcmp(OPT.raster, "ntsc")) { c->period = 65; c->lines = 263; }
        else return problem("expected --profile-raster=pal or ntsc");
        if (OPT.frames) {
            uint64_t frame = c->period * c->lines;
            if (!number(OPT.frames, MAX_CYCLES / frame, &n) || !n) return problem("invalid --profile-frames");
            if (!OPT.cycles || n * frame < c->limit) c->limit = n * frame;
        }
    }
    if (OPT.vector) {
        if (!c->period || !number(OPT.vector, 65534, &n)) return problem("invalid --profile-vector or missing raster mode");
        c->vector = (unsigned int)n;
    }
    return true;
}

void profile_destroy(void) {
    unsigned int i;
    if (!prof) return;
    for (i = 0; i < ADDRESS_COUNT; i++) {
        free(prof->names[i]);
        free(prof->files[i]);
    }
    free(prof);
    prof = NULL;
}

void profile_source(address_t pc, address_t len, const char *file, linenum_t line) {
    if (OPT.mode == PROFILE_ASM) {
        if (current_cpu != &c6502 && current_cpu != &c6502i) prof->bad_cpu = true;
        if (file != prof->last_file) {
            prof->last_file = file;
            if (collision(file, false)) prof->conflict = true;
        }
    }
    if (len > ADDRESS_COUNT) len = ADDRESS_COUNT;
    while (len--) {
        struct prof_site *s = &prof->cpu.site[pc++ & 65535];
        s->file = file;
        s->line = line;
    }
}

/* The phase 7 rows remain alive until compile_destroy. Skip overwritten
   addresses and use at most one suggestion at each instruction. */
void profile_hint(address_t pc, unsigned int opcode, const char *file, linenum_t line,
                  const char *advice, int saving) {
    if (pc >= ADDRESS_COUNT || prof->cpu.site[pc].file != file ||
        prof->cpu.site[pc].line != line) return;
    prof->hint[pc].advice = advice;
    prof->hint[pc].opcode = opcode;
    prof->hint[pc].saving = (unsigned int)saving;
}

static bool matches(const char *name, const char *option) {
    if (!option) return false;
    if (!arguments.caseinsensitive) return !strcmp(name, option);
    while (*name && *option && tolower((unsigned char)*name) == tolower((unsigned char)*option)) {
        name++; option++;
    }
    return *name == *option;
}

static bool symbol(unsigned int addr, const char *name) {
    char **p = &prof->names[addr];
    size_t len = strlen(name);
    if (matches(name, OPT.start)) prof->start = addr;
    if (matches(name, OPT.stop)) prof->stop = addr;
    if (*p) {
        size_t old = strlen(*p);
        if (old < len || (old == len && strcmp(*p, name) <= 0)) return true;
        free(*p);
    }
    *p = malloc(len + 1);
    if (!*p) return problem("out of memory");
    memcpy(*p, name, len+1);
    return true;
}

static bool symbols(Namespace *ns, const char *prefix, unsigned int depth) {
    size_t i, n = strlen(prefix);
    if (!ns || !ns->len) return true;
    if (depth >= MAX_DEPTH) return problem("symbol nesting limit");
    for (i = 0; i <= ns->mask; i++) {
        Label *l = ns->data[i];
        char *name;
        bool ok = true;
        if (!l || !l->name.len || !l->name.data || l->name.data[0] < 'A' ||
            (l->name.len > 1 && !l->name.data[1])) continue;
        if (l->value->obj != CODE_OBJ && l->value->obj != NAMESPACE_OBJ) continue;
        name = malloc(n + l->name.len + 2);
        if (!name) return problem("out of memory");
        memcpy(name, prefix, n);
        if (n) name[n] = '.';
        memcpy(name + n + (n != 0), l->name.data, l->name.len);
        name[n + (n != 0) + l->name.len] = 0;
        if (l->value->obj == CODE_OBJ) {
            Code *code = Code(l->value);
            if (code->pass == code->apass)
                ok = symbol((code->addr + (address_t)code->offs) & 65535, name);
        }
        if (ok && l->owner) ok = symbols(get_namespace(l->value), name, depth+1);
        free(name);
        if (!ok) return false;
    }
    return true;
}

static bool image(const Memblocks *m, unsigned int depth) {
    size_t i;
    if (depth >= MAX_DEPTH) return problem("section nesting limit");
    for (i = 0; i < m->p; i++) {
        const struct memblock_s *b = &m->data[i];
        if (b->ref) {
            if (!image(b->ref, depth+1)) return false;
        } else if (b->len) {
            if (b->addr >= ADDRESS_COUNT || b->len > ADDRESS_COUNT - b->addr)
                return problem("image exceeds 64 KiB");
            memcpy(prof->cpu.mem + b->addr, m->mem.data + b->p, b->len);
            memset(prof->cpu.valid + b->addr, 1, b->len);
        }
    }
    return true;
}

static bool prg(void) {
    FILE *f = fopen_utf8(prof->input, "rb");
    unsigned int addr;
    size_t len;
    int lo, hi;
    bool ok;
    if (!f) return problem("cannot open PRG");
    lo = fgetc(f);
    hi = fgetc(f);
    if (hi == EOF) { fclose(f); return problem("missing PRG load address"); }
    addr = (unsigned int)(lo + 256*hi);
    len = fread(prof->cpu.mem + addr, 1, ADDRESS_COUNT - addr, f);
    ok = len && fgetc(f) == EOF && !ferror(f);
    fclose(f);
    if (!ok) return problem("empty, unreadable or oversized PRG");
    memset(prof->cpu.valid + addr, 1, len);
    return true;
}

/* Read the phase 3 text map or --vice-labels. */
static bool sidecar(const char *path, bool map) {
    char buf[8192];
    FILE *f = fopen_utf8(path, "rt");
    bool ok = true, found = false;
    if (!f) return problem("cannot open labels or map");
    while (fgets(buf, sizeof buf, f)) {
        unsigned int pc, offset, len, id, line;
        int pos = 0;
        if (!strchr(buf, '\n') && !feof(f)) { ok = false; break; }
        buf[strcspn(buf, "\r\n")] = 0;
        if (!buf[0] || buf[0] == ';') continue;
        if (!map) {
            char *p;
            if (sscanf(buf, "al %8x .%n", &pc, &pos) != 1 || !pos || !buf[pos] || pc >= ADDRESS_COUNT) {
                ok = false; break;
            }
            for (p = buf + pos; *p; p++) if (*p == ':') *p = '.';
            if (!symbol(pc, buf + pos)) { ok = false; break; }
            found = true;
        } else if (buf[0] == 'F' && buf[1] == ' ') {
            if (sscanf(buf, "F %9u %n", &id, &pos) != 1 || !pos || !buf[pos] ||
                id >= ADDRESS_COUNT || prof->files[id]) { ok = false; break; }
            prof->files[id] = malloc(strlen(buf+pos)+1);
            if (!prof->files[id]) { ok = false; break; }
            strcpy(prof->files[id], buf+pos);
        } else {
            if (sscanf(buf, "%8x %8x %9u %9u:%9u", &pc, &offset, &len, &id, &line) != 5 ||
                id >= ADDRESS_COUNT || !prof->files[id] || pc >= ADDRESS_COUNT || len > ADDRESS_COUNT) {
                ok = false; break;
            }
            profile_source(pc, len, prof->files[id], line);
            found = true;
        }
    }
    if (ferror(f)) ok = false;
    fclose(f);
    return (ok && found) || problem("invalid labels or source map");
}

static bool entry(struct prof_cpu *c) {
    unsigned int pc = 0;
    uint64_t n;
    while (pc < ADDRESS_COUNT && !c->valid[pc]) pc++;
    if (pc == ADDRESS_COUNT) return problem("empty image");
    if (OPT.start) {
        if (number(OPT.start, 65535, &n)) pc = (unsigned int)n;
        else if (prof->start != ADDRESS_COUNT) pc = prof->start;
        else return problem("unknown --profile-start");
    } else if (pc == 0x801 && c->mem[0x805] == 0x9e) {
        /* Single BASIC SYS <decimal address> at $0801. */
        unsigned int i = 0x806, target = 0;
        while (i < ADDRESS_COUNT-1 && c->mem[i] == ' ') i++;
        if (isdigit(c->mem[i])) {
            while (i < ADDRESS_COUNT-1 && isdigit(c->mem[i]) && target < ADDRESS_COUNT) {
                target = target * 10 + c->mem[i++] - '0';
            }
            if (!c->mem[i] && target < ADDRESS_COUNT) pc = target;
        }
    }
    if (OPT.stop) {
        if (number(OPT.stop, 65535, &n)) prof->stop = (unsigned int)n;
        if (prof->stop == ADDRESS_COUNT) return problem("unknown --profile-stop");
    }
    c->stop = prof->stop;
    c->pc = (uint16_t)pc;
    return true;
}

static int by_cost(const void *p, const void *q) {
    const struct row *a = p, *b = q;
    if (a->cycles != b->cycles) return a->cycles > b->cycles ? -1 : 1;
    return (int)a->id - (int)b->id;
}

static int by_source(const void *p, const void *q) {
    const struct row *a = p, *b = q;
    int order = strcmp(a->file, b->file);
    if (order) return order;
    if (a->line != b->line) return a->line > b->line ? 1 : -1;
    return (int)a->id - (int)b->id;
}

static double percent(uint64_t cycles) {
    return prof->cpu.clock ? 100.0 * (double)cycles / (double)prof->cpu.clock : 0.0;
}

static const char *label(unsigned int pc) {
    return prof->names[pc] ? prof->names[pc] : "-";
}

static unsigned int ranked(unsigned int n) {
    qsort(prof->rows, n, sizeof *prof->rows, by_cost);
    return n > prof->top ? prof->top : n;
}

static void functions(FILE *out, unsigned int start) {
    unsigned int i, n = 0;
    struct row *r = prof->rows;
    for (i = 0; i < 2 * ADDRESS_COUNT; i++) {
        const struct prof_function *f = &prof->cpu.function[i >> 16][i & 65535];
        if (!f->calls) continue;
        r[n].id = i;
        r[n++].cycles = f->total;
    }
    n = ranked(n);
    fputs("\nFunctions by inclusive cycles (percent of all CPU cycles)\n"
          "Kind  PC        Calls         Self   Self%    Inclusive   Incl%      Avg     Peak  Partial  Name\n", out);
    for (i = 0; i < n; i++) {
        unsigned int pc = r[i].id & 65535, irq = r[i].id >> 16;
        const struct prof_function *f = &prof->cpu.function[irq][pc];
        fprintf(out, "%-5s $%04x %9" PRIu64 " %12" PRIu64 " %6.2f%% %12" PRIu64 " %6.2f%% %8.1f %8" PRIu64 " %8" PRIu64 "  %s\n",
                irq ? "IRQ" : pc == start ? "MAIN" : "JSR", pc, f->calls, f->self, percent(f->self),
                f->total, percent(f->total), (double)f->sum / (double)f->calls, f->peak, f->partial, label(pc));
    }
    fputs("Self includes JSR at the caller. Inclusive adds callees, excluding interrupts.\n"
          "Inclusive shares overlap. Avg and Peak include partial calls. IRQ entry costs 7 cycles.\n", out);
}

static void interrupts(FILE *out, const struct prof_cpu *c) {
    unsigned int i, frame = c->period * c->lines;
    fprintf(out, "\nRaster %s %ux%u (%u cycles/frame), vector=$%04x\n"
            "IRQs=%" PRIu64 " nested=%" PRIu64 " doubles=%" PRIu64 " cycles=%" PRIu64 " (%.2f%%) entry_cycles=%" PRIu64 " max_delay=%" PRIu64 "\n",
            c->period == 63 ? "PAL" : "NTSC", c->lines, c->period, frame, c->vector,
            c->interrupts, c->nested, c->doubles, c->irq_cycles, percent(c->irq_cycles), 7*c->interrupts, c->max_latency);
    fputs("Line      IRQs    Second       Cycles   CPU%      Avg     Peak  Peak/frame  Delay min..max\n", out);
    for (i = 0; i < c->lines; i++) {
        const struct prof_line *l = &c->line[i];
        if (!l->count) continue;
        fprintf(out, "%4u %9" PRIu64 " %9" PRIu64 " %12" PRIu64 " %6.2f%% %8.1f %8" PRIu64 " %10.2f%%  %" PRIu64 "..%" PRIu64 "\n",
                i, l->count, l->second, l->cycles, percent(l->cycles), (double)l->cycles / (double)l->count,
                l->peak, 100.0 * (double)l->peak / frame, l->min_delay, l->max_delay);
    }
    for (i = 0; i < c->lines; i++) {
        const struct prof_line *l = &c->line[i];
        if (!l->pairs) continue;
        fprintf(out, "Double raster %u+%u: pairs=%" PRIu64 " cycles=%" PRIu64 " (%.2f%%) avg=%.1f peak=%" PRIu64 " (%.2f%% of frame)\n",
                i, (i+1) % c->lines, l->pairs, l->pair_cycles, percent(l->pair_cycles),
                (double)l->pair_cycles / (double)l->pairs, l->pair_peak, 100.0 * (double)l->pair_peak / frame);
    }
    fprintf(out, "IRQ timeline (first %u events, zero-based frame and line:offset)\n", MAX_EVENTS);
    fputs("Frame  Line  Delay   First  Depth   CPU   Elapsed  Handler  Kind    Exit           Name\n", out);
    for (i = 0; i < MAX_EVENTS && i < c->interrupts; i++) {
        const struct prof_event *e = &c->events[i];
        uint64_t first = e->entry + 7;
        fprintf(out, "%5" PRIu64 " %5u %6" PRIu64 " %4u:%02u %4u %6" PRIu64 " %8" PRIu64 "    $%04x  %-7s %-14s %s\n",
                e->request / frame, e->line, e->entry - e->request,
                (unsigned int)((first / c->period) % c->lines), (unsigned int)(first % c->period), e->depth,
                e->cycles, e->elapsed, e->handler, e->second ? "double" : e->depth > 1 ? "nested" : "raster",
                e->exit, label(e->handler));
    }
    fputs("Double = nested IRQ requested on the next line. Elapsed includes nested IRQs.\n"
          "CPU model only. No VIC-II DMA, badlines, sprites, CIA, ROM or banking. Verify timing in VICE.\n", out);
}

static void costs(FILE *out, const struct row *r) {
    fprintf(out, "%12" PRIu64 " %12" PRIu64 " %6.2f%%  ", r->hits, r->cycles, percent(r->cycles));
}

static void hotspots(FILE *out, const struct prof_cpu *c) {
    struct row *r = prof->rows;
    unsigned int i, n = 0, m, shown;
    char name[4];
    fputs("\nOpcodes\n  Executions       Cycles    CPU%  Byte Mnemonic\n", out);
    for (i = 0; i < 256; i++) {
        if (!c->op[i].hits) continue;
        r[n].id = i;
        r[n].hits = c->op[i].hits;
        r[n++].cycles = c->op[i].cycles;
    }
    n = ranked(n);
    for (i = 0; i < n; i++) {
        costs(out, r+i);
        fprintf(out, "$%02x  %s\n", r[i].id, profile_mnemonic((uint8_t)r[i].id, name));
    }
    fputs("\nInstructions\n  Executions       Cycles    CPU%  PC    Op   Symbol and source\n", out);
    n = 0;
    for (i = 0; i < ADDRESS_COUNT; i++) {
        const struct prof_site *s = &c->site[i];
        if (!s->cost.hits) continue;
        r[n].id = i;
        r[n].file = s->file;
        r[n].line = s->line;
        r[n].hits = s->cost.hits;
        r[n++].cycles = s->cost.cycles;
    }
    shown = ranked(n);
    for (i = 0; i < shown; i++) {
        unsigned int pc = r[i].id;
        const struct prof_site *s = &c->site[pc];
        costs(out, r+i);
        fprintf(out, "$%04x %-4s %s", pc, s->changed ? "var" : profile_mnemonic(s->opcode, name), label(pc));
        if (s->file) fprintf(out, " %s:%" PRIu32, s->file, s->line);
        putc('\n', out);
    }
    fputs("\nOptimization hints\n", out);
    if (n) fprintf(out, "Most CPU cycles at $%04x (%.2f%%).\n", r[0].id, percent(r[0].cycles));
    if (arguments.opt_report) {
        for (i = 0, m = 0; i < n && m < prof->top; i++) {
            unsigned int pc = r[i].id;
            const struct prof_site *s = &c->site[pc];
            if (!prof->hint[pc].advice || s->changed || prof->hint[pc].opcode != s->opcode) continue;
            fprintf(out, "$%04x %s:%" PRIuline "  %s (estimate: %u x %" PRIu64 " = %" PRIu64 " cycles)\n",
                    pc, s->file, s->line, prof->hint[pc].advice, prof->hint[pc].saving,
                    s->cost.hits, s->cost.hits * prof->hint[pc].saving);
            m++;
        }
    } else fputs("Use --profile --opt-report=opt.txt on the source for weighted phase 7 suggestions.\n", out);
    for (i = 0, m = 0; i < n && m < prof->top; i++) {
        const struct prof_site *s = &c->site[r[i].id];
        if (s->crosses) {
            fprintf(out, "$%04x page crossings cost %" PRIu64 " cycles. Check branch or data alignment.\n",
                    r[i].id, s->crosses);
            m++;
        }
    }
    for (i = 0, m = 0; i < n; i++) if (r[i].file) r[m++] = r[i];
    if (!m) return;
    qsort(r, m, sizeof *r, by_source);
    for (i = 0, n = 0; i < m; i++) {
        if (n && r[i].line == r[n-1].line && !strcmp(r[i].file, r[n-1].file)) {
            r[n-1].hits += r[i].hits;
            r[n-1].cycles += r[i].cycles;
        } else r[n++] = r[i];
    }
    fputs("\nSource lines\nInstructions       Cycles    CPU%  File:line\n", out);
    n = ranked(n);
    for (i = 0; i < n; i++) {
        costs(out, r+i);
        fprintf(out, "%s:%" PRIu32 "\n", r[i].file, r[i].line);
    }
}

bool profile_run(const Memblocks *m) {
    struct prof_cpu *c = &prof->cpu;
    FILE *out;
    unsigned int start;
    bool ok;
    if (m) {
        if (prof->bad_cpu) return problem("only NMOS 6502/6510 supported");
        if (prof->conflict) return problem("report conflicts with source");
        if (!image(m, 0) || !symbols(root_namespace, "", 0)) return false;
    } else {
        if (!prg() || (OPT.labels && !sidecar(OPT.labels, false)) ||
                (OPT.map && !sidecar(OPT.map, true))) return false;
    }
    if (!entry(c)) return false;
    start = c->pc;
    out = (!OPT.report || dash_name(OPT.report)) ? stdout : fopen_utf8(OPT.report, "wt");
    if (!out) return problem("cannot open report");
    profile_execute(c);
    fprintf(out, "65tass NMOS 6502/6510 CPU profile\n"
            "Start=$%04x  PC=$%04x  Stop=%s\n"
            "Instructions=%" PRIu64 "  Cycles=%" PRIu64 "  Budget=%" PRIu64 "\n"
            "A=$%02x X=$%02x Y=$%02x SP=$%02x P=$%02x\n",
            start, c->pc, c->reason, c->instructions, c->clock, c->limit,
            c->a, c->x, c->y, c->sp, c->flags);
    if (c->failed) {
        const struct prof_site *s = &c->site[c->pc];
        fprintf(stderr, "65tass: profile: %s at $%04x (byte $%02x)", c->reason, c->pc, c->mem[c->pc]);
        if (s->file) fprintf(stderr, " %s:%" PRIu32, s->file, s->line);
        putc('\n', stderr);
    }
    functions(out, start);
    if (c->period) interrupts(out, c);
    hotspots(out, c);
    ok = !ferror(out);
    if ((out == stdout ? fflush(out) : fclose(out)) || !ok) return problem("cannot write report");
    return !c->failed;
}
