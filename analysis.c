/* 65tass, phase 7. Distributed under GPL v2 or later.
   Record suggestions during assembly, but write only the converged pass.
   The observer never modifies the instruction or the assembly address. */
#include "analysis.h"
#include <stdio.h>
#include <string.h>
#include <errno.h>
#include "64tass.h"
#include "arguments.h"
#include "cycles.h"
#include "error.h"
#include "file.h"
#include "instruction.h"
#include "opcodes.h"
#include "section.h"
#include "unicode.h"

struct site_s {
    const struct file_list_s *file;
    struct linepos_s point;
    address_t pc;
    unsigned int cod;
    char source[96];
};

struct finding_s {
    struct site_s site;
    const char *kind;
    char advice[128];
    int bytes, cycles;
};

static struct finding_s *rows;
static size_t count, capacity;
static struct site_s here_ins, mapper;
static const struct section_s *section;
static const struct cpu_s *cpu;
static address_t next_pc;
static unsigned int known, warned, previous;
static bool prefix, tail_call;
static uint32_t operand;
static int length;

static void location(struct site_s *s, unsigned int cod, linepos_t point) {
    s->file = current_file_list;
    s->point = *point;
    s->pc = current_address->l_address;
    s->cod = cod;
    if (arguments.opt_report != NULL) {
        const char *p = (const char *)pline;
        size_t len;
        p += strspn(p, " \t");
        len = strcspn(p, ";\r\n");
        if (len >= sizeof s->source) {
            len = sizeof s->source - 1;
            while (len > 0 && (p[len] & 0xc0) == 0x80) len--;
        }
        while (len && (p[len-1] == ' ' || p[len-1] == '\t')) len--;
        memcpy(s->source, p, len);
        s->source[len] = 0;
    }
}

static void record(const struct site_s *site, const char *kind, const char *text, int bytes, int cycles) {
    struct finding_s *r;
    if (arguments.opt_report == NULL) return;
    if (count == capacity) extend_array(&rows, &capacity, 64);
    r = &rows[count++];
    r->site = *site;
    r->kind = kind;
    snprintf(r->advice, sizeof r->advice, "%s", text);
    r->bytes = bytes;
    r->cycles = cycles;
}

static void model(const struct site_s *s, const char *text) {
    if (diagnostics.cpu_model)
        err_msg_analysis(s->file, &s->point, "cpu-model", text, diagnostic_errors.cpu_model);
    record(s, "cpu-model", text, -1, -1);
}

void analysis_boundary(void) {
    if (mapper.file != NULL) {
        model(&mapper, "MAP without a following EOM in this code sequence");
        mapper.file = NULL;
    }
    known = warned = 0;
    previous = 256;
    section = NULL;
    prefix = false;
}

void analysis_reset(void) {
    count = 0;
    mapper.file = NULL;
    analysis_boundary();
}

void analysis_destroy(void) {
    free(rows);
    rows = NULL;
    capacity = count = 0;
}

static void suspicious(const char *text) {
    err_msg_analysis(here_ins.file, &here_ins.point, "suspicious-address", text,
                     diagnostic_errors.suspicious_address);
    record(&here_ins, "suspicious-address", text, -1, -1);
}

enum { RA = 1, RX = 2, RY = 4, RZ = 8 };

/* Use canonical disassembly, so aliases have the same effects. Reads
   precede writes, including the index in e.g. LDX $1000,Y. */
static void registers(const char *op, Adr_types mode, bool ce, bool illegal) {
    unsigned int read = 0, write = 0, bit;
    switch (mode) {
    case ADR_ADDR_X: case ADR_ZP_X: case ADR_LONG_X: case ADR_ZP_X_I:
    case ADR_ADDR_K_X_I: read |= RX; break;
    case ADR_ADDR_Y: case ADR_ZP_Y: case ADR_ZP_I_Y: case ADR_ZP_LI_Y:
    case ADR_ZP_S_I_Y: case ADR_ZP_R_I_Y: read |= RY; break;
    case ADR_ZP_I_Z: case ADR_ZP_LI_Z: read |= RZ; break;
    default: break;
    }
    if (strstr("lda pla txa tya tza tba tsc tdc", op)) write |= RA;
    if (strstr("ldx plx tax tsx", op)) write |= RX;
    if (strstr("ldy ply tay tsy", op)) write |= RY;
    if (ce && strstr("ldz plz taz", op)) write |= RZ;
    if (strstr("sta pha cmp bit tax tay taz tab tcd tcs tsb trb", op)) read |= RA;
    if (strstr("stx phx cpx txa txs", op)) read |= RX;
    if (strstr("sty phy cpy tya tys", op)) read |= RY;
    if (ce && strstr("stz phz cpz tza", op)) read |= RZ;
    if (strstr("adc sbc and ora eor", op) ||
        ((mode == ADR_REG || mode == ADR_IMPLIED) && strstr("asl lsr rol ror inc dec neg asr", op))) {
        read |= RA; write |= RA;
    }
    if (strstr("inx dex", op)) { read |= RX; write |= RX; }
    if (strstr("iny dey", op)) { read |= RY; write |= RY; }
    if (ce && strstr("inz dez", op)) { read |= RZ; write |= RZ; }
    if (ce && strcmp(op, "map") == 0) read |= RA | RX | RY | RZ;
    if (illegal) {
        if (strstr("lax lds", op)) write |= RA | RX;
        if (strstr("sax sha shs", op)) read |= RA | RX;
        if (strcmp(op, "shx") == 0) read |= RX;
        if (strcmp(op, "shy") == 0) read |= RY;
        if (strcmp(op, "dcp") == 0) read |= RA;
        if (strstr("slo sre rla rra isb anc arr asr ane", op)) { read |= RA; write |= RA; }
        if (strcmp(op, "ane") == 0) read |= RX;
        if (strcmp(op, "sbx") == 0) { read |= RA | RX; write |= RX; }
    }
    for (bit = RA; bit <= RZ; bit <<= 1) {
        if ((read & bit & ~(known | warned)) != 0 && diagnostics.register_use) {
            char msg[96];
            char reg = bit == RA ? 'A' : bit == RX ? 'X' : bit == RY ? 'Y' : 'Z';
            snprintf(msg, sizeof msg, "register %c read before a local write in this code sequence", reg);
            err_msg_analysis(here_ins.file, &here_ins.point, "register-use", msg, diagnostic_errors.register_use);
            record(&here_ins, "register-use", msg, -1, -1);
            warned |= bit;
        }
    }
    known |= write;
}

/* Treat poorly modelled NMOS opcodes as barriers, never as candidates.
   These byte values have different meanings on other processors. */
static bool uncertain(unsigned int cod) {
    switch (cod) {
    case 0x8b: case 0xab: /* ANE, immediate LAX */
    case 0x93: case 0x9b: case 0x9c: case 0x9e: case 0x9f: /* masked stores */
    case 0xbb: case 0x6b: /* LDS and ARR: conservative */
        return true;
    default: return false;
    }
}

bool analysis_instruction(unsigned int cod, uint32_t adr, int ln, linepos_t point) {
    uint32_t mnemonic;
    char op[4];
    Adr_types mode;
    bool ce, illegal, halt, unsafe;
    if (ln < 0 || current_address != &current_section->address) return false;
    if (section != current_section || current_cpu != cpu || next_pc != current_address->l_address)
        analysis_boundary();
    cpu = current_cpu;
    section = current_section;
    next_pc = current_address->l_address + (unsigned int)ln + 1;
    if (cycles_prefix) {
        prefix = true;
        return false;
    }
    if (prefix || cpu->disasm == NULL) {
        prefix = false;
        previous = 256;
        known = warned = 0;
        return false;
    }
    cod &= 255;
    location(&here_ins, cod, point);
    operand = adr;
    length = ln;
    tail_call = previous == 0x20;
    previous = cod;
    mnemonic = cpu->mnemonic[cpu->disasm[cod] & 255];
    op[0] = (char)(mnemonic >> 16); op[1] = (char)(mnemonic >> 8);
    op[2] = (char)mnemonic; op[3] = 0;
    mode = (Adr_types)(cpu->disasm[cod] >> 8);
    ce = cpu == &c65ce02 || cpu == &c4510 || cpu == &c45gs02;
    illegal = cpu == &c6502i || cpu == &c65dtv02;
    halt = cpu == &c6502i && strcmp(op, "jam") == 0;
    unsafe = cpu == &c6502i && uncertain(cod);
    if (halt) model(&here_ins, "NMOS JAM (KIL) halts the CPU until reset");
    if (unsafe) model(&here_ins, "undocumented NMOS opcode: verify on the target CPU, no savings assumed");
    if (cpu == &c4510 || cpu == &c45gs02) {
        if (cod == 0x5c && mapper.file == NULL) mapper = here_ins;
        if (cod == 0xea) mapper.file = NULL;
    }
    if (ce && strcmp(op, "stz") == 0 && !(known & RZ))
        model(&here_ins, "STZ stores register Z on this CPU, check its value before assuming zero");
    if (diagnostics.suspicious_address) {
        if ((mode == ADR_ZP_I || mode == ADR_ZP_I_Y || mode == ADR_ZP_I_Z)
            && (adr & 255) == 255 && cpu != &w65816 && cpu != &c65el02)
            suspicious("indirect pointer at $ff crosses the end of the direct page");
        if ((cod == 0x4c || cod == 0x20) && ln == 2 &&
            ((uint16_t)(adr - here_ins.pc) == 1 || (uint16_t)(adr - here_ins.pc) == 2))
            suspicious("jump or call targets its own operand");
    }
    if (diagnostics.register_use || ce) registers(op, mode, ce, illegal);
    if (halt || strstr("jmp jml rts rtl rti rtn brk bra brl stp", op)) analysis_boundary();
    else if (strstr("jsr jsl bsr", op)) known = warned = 0;
    return !halt && !unsafe;
}

void analysis_immediate(unsigned int cod, unsigned int imm, uint32_t value, linepos_t point) {
    struct site_s s;
    int old, replacement;
    if (current_address != &current_section->address || prefix) return;
    if (current_cpu == &c6502i && (imm == 0xab || imm == 0x80)) return;
    location(&s, cod, point);
    old = cycles_fixed(current_cpu, cod, value, 1, s.pc + 2, false);
    replacement = cycles_fixed(current_cpu, imm, value, 1, s.pc + 2, false);
    if (value > 255 || current_cpu == &w65816 || current_cpu == &c65el02) {
        record(&s, "immediate", "check # and operand width only if a constant was intended", -1, -1);
    } else {
        record(&s, "immediate", "use # only if a constant was intended (changes the memory read)",
               0, old >= 0 && replacement >= 0 ? old - replacement : -1);
    }
}

/* The optimizer supplies a mnemonic. Only cost a replacement when its
   one-byte opcode is actually present on the selected processor. */
static int short_opcode(const char *name) {
    unsigned int i;
    for (i = 0; i < 256; i++) {
        Adr_types mode = (Adr_types)(cpu->disasm[i] >> 8);
        uint32_t m;
        if (mode != ADR_IMPLIED && mode != ADR_REG) continue;
        m = cpu->mnemonic[cpu->disasm[i] & 255];
        if (m == ((uint32_t)name[0] << 16 | (uint32_t)name[1] << 8 | (uint32_t)name[2])) return (int)i;
    }
    return -1;
}

void analysis_suggest(Opt_action action, const char *detail) {
    int bytes = -1, saved = -1;
    int old = cycles_fixed(cpu, here_ins.cod, operand, length, next_pc, action == OPT_NEVER);
    char text[128];
    switch (action) {
    case OPT_REMOVE: case OPT_NEVER:
        snprintf(text, sizeof text, "consider removing this instruction %s", detail);
        bytes = length + 1;
        saved = old;
        break;
    case OPT_TAIL:
        if (!tail_call) return;
        snprintf(text, sizeof text, "replace previous JSR and this RTS with JMP if stack use permits");
        bytes = 1;
        if (old >= 0) {
            int call = cycles_fixed(cpu, 0x20, 0, 2, here_ins.pc, false);
            int jump = cycles_fixed(cpu, 0x4c, 0, 2, here_ins.pc, false);
            if (call >= 0 && jump >= 0) saved = old + call - jump;
        }
        break;
    case OPT_REPLACE: case OPT_SIMPLIFY:
        {
            int op = action == OPT_REPLACE ? short_opcode(detail) : -1;
            bool shift = action == OPT_SIMPLIFY &&
                (strcmp(detail, "asl") == 0 || strcmp(detail, "lsr") == 0);
            /* ROL/ROR to ASL/LSR retains the addressing mode and operand. */
            if (shift) op = (int)here_ins.cod - 0x20;
            snprintf(text, sizeof text, "consider '%s' instead%s", detail, shift ? " with the same operand" : "");
            if (op >= 0) {
                int cost = cycles_fixed(cpu, (unsigned int)op, shift ? operand : 0,
                                        shift ? length : 0, shift ? next_pc : here_ins.pc + 1, false);
                bytes = shift ? 0 : length;
                if (old >= 0 && cost >= 0) saved = old - cost;
            }
        }
        break;
    case OPT_REVIEW:
        snprintf(text, sizeof text, "%s", detail != NULL ? detail : "check whether LDA can produce this result");
        break;
    }
    record(&here_ins, "optimize", text, bytes, saved);
}

void analysis_write(void) {
    const char *name = arguments.opt_report;
    FILE *f = dash_name(name) ? stdout : fopen_utf8(name, "wt");
    size_t i;
    uint64_t bytes = 0, cycles = 0;
    int err;
    if (f == NULL) {
        err_msg_file2(ERROR_CANT_WRTE_OPT, name, &arguments.report_pos);
        return;
    }
    clearerr(f);
    errno = 0;
    fputs("; 65tass optimization report (estimates per execution, no code changes)\n"
          "; file:line  PC  opcode  source | check | suggestion | bytes saved | cycles saved\n", f);
    for (i = 0; i < count; i++) {
        const struct finding_s *r = &rows[i];
        const struct site_s *s = &r->site;
        fprintf(f, "%s:%" PRIuline "  $%04" PRIxaddress "  %02x  %s | %s | %s | ",
                s->file->file->name, s->point.line, s->pc, s->cod, s->source, r->kind, r->advice);
        if (r->bytes < 0) fputs("? | ", f);
        else fprintf(f, "%d | ", r->bytes);
        if (r->cycles < 0) fputs("?\n", f);
        else fprintf(f, "%d\n", r->cycles);
        if (strcmp(r->kind, "optimize") == 0 && r->bytes >= 0 && r->cycles >= 0) {
            if (arguments.profile.mode == PROFILE_ASM && r->cycles > 0) {
                profile_hint(s->pc, s->cod, s->file->file->name, s->point.line, r->advice, r->cycles);
            }
            bytes += (unsigned int)r->bytes;
            cycles += (unsigned int)r->cycles;
        }
    }
    fprintf(f, "; Estimated savings: %" PRIu64 " byte%s, %" PRIu64 " cycle%s\n"
            "; Only fully costed optimizations. Excludes '?' and immediate checks. Review alternatives before editing.\n",
            bytes, bytes == 1 ? "" : "s", cycles, cycles == 1 ? "" : "s");
    err = ferror(f);
    err |= f == stdout ? fflush(f) : fclose(f);
    if (err) {
        if (!errno) errno = EIO;
        err_msg_file2(ERROR_CANT_WRTE_OPT, name, &arguments.report_pos);
    }
}
