/* 65tass NMOS CPU profiler. GPL v2 or later.
   Instruction timing from cycles.c. No host code or device access. */
#include "profile_cpu.h"
#include "cycles.h"
#include "opcodes.h"
#include "main.h"

enum { CARRY=1, ZERO=2, IRQ_MASK=4, DECIMAL=8, BREAK_FLAG=16, RESERVED=32, OVERFLOW=64, NEGATIVE=128 };

typedef struct prof_cpu Cpu;

const char *profile_mnemonic(uint8_t code, char name[4]) {
    uint32_t m = c6502i.mnemonic[c6502i.disasm[code] & 255];
    if (code == 0xeb) return "sbc";
    if (code == 0x2b) return "anc";
    name[0] = (char)(m >> 16);
    name[1] = (char)(m >> 8);
    name[2] = (char)m;
    name[3] = 0;
    return name;
}

static void flag(Cpu *c, unsigned int bit, bool set) {
    c->flags = (uint8_t)(set ? c->flags | bit : c->flags & ~bit);
}

static uint8_t nz(Cpu *c, unsigned int v) {
    flag(c, NEGATIVE, (v & 128) != 0);
    flag(c, ZERO, (uint8_t)v == 0);
    return (uint8_t)v;
}

static void compare(Cpu *c, unsigned int a, unsigned int b) {
    flag(c, CARRY, a >= b);
    nz(c, a - b);
}

/* NMOS decimal mode derives flags before final decimal correction. */
static void adc(Cpu *c, uint8_t b) {
    unsigned int a = c->a, carry = c->flags & CARRY;
    unsigned int sum = a + b + carry;
    flag(c, ZERO, (uint8_t)sum == 0);
    if (c->flags & DECIMAL) {
        unsigned int lo = (a & 15) + (b & 15) + carry;
        if (lo > 9) lo = ((lo + 6) & 15) + 16;
        sum = (a & 240) + (b & 240) + lo;
    }
    flag(c, NEGATIVE, (sum & 128) != 0);
    flag(c, OVERFLOW, (~(a ^ b) & (a ^ sum) & 128) != 0);
    if ((c->flags & DECIMAL) && sum >= 160) sum += 96;
    flag(c, CARRY, sum > 255);
    c->a = (uint8_t)sum;
}

static void sbc(Cpu *c, uint8_t b) {
    int a = c->a, borrow = (c->flags & CARRY) ? 0 : 1;
    int diff = a - b - borrow;
    nz(c, (unsigned int)diff);
    flag(c, OVERFLOW, ((a ^ b) & (a ^ diff) & 128) != 0);
    flag(c, CARRY, diff >= 0);
    if (c->flags & DECIMAL) {
        int lo = (a & 15) - (b & 15) - borrow;
        if (lo < 0) lo = ((lo - 6) & 15) - 16;
        diff = (a & 240) - (b & 240) + lo;
        if (diff < 0) diff -= 96;
    }
    c->a = (uint8_t)diff;
}

static void push(Cpu *c, uint8_t value) {
    c->mem[0x100 + c->sp--] = value;
}
static uint8_t pop(Cpu *c) {
    return c->mem[0x100 + ++c->sp];
}
static uint16_t word(const Cpu *c, uint16_t addr) {
    return (uint16_t)(c->mem[addr] | (c->mem[(uint16_t)(addr + 1)] << 8));
}

static unsigned int raster(const Cpu *c) {
    return (unsigned int)((c->clock / c->period) % c->lines);
}

static void request_irq(Cpu *c) {
    if (c->pending) return;
    c->pending = true;
    c->requested = c->clock;
    c->trigger_line = c->compare;
}

/* Each step is shorter than one line. Clock zero is line 0, cycle offset 0.
   The comparator for line zero fires one cycle later than other lines. */
static void advance(Cpu *c, unsigned int ticks) {
    uint64_t before = c->clock;
    c->clock += ticks;
    if (c->period && !c->pending && c->compare < c->lines) {
        uint64_t frame = c->period * c->lines;
        uint64_t match = before - before % frame + c->compare * c->period + (c->compare == 0);
        if (match <= before) match += frame;
        if (match <= c->clock) {
            request_irq(c);
            c->requested = match;
        }
    }
}

static uint8_t read_byte(const Cpu *c, uint16_t addr) {
    if (c->period) {
        switch (addr) {
        case 0xd011: return (uint8_t)((c->mem[addr] & 127) | ((raster(c) & 256) >> 1));
        case 0xd012: return (uint8_t)raster(c);
        case 0xd019: return (uint8_t)(0x70 | (c->pending ? (c->mem[0xd01a] & 1 ? 129 : 1) : 0));
        case 0xd01a: return (uint8_t)(c->mem[addr] | 0xf0);
        }
    }
    return c->mem[addr];
}

static void write_byte(Cpu *c, uint16_t addr, uint8_t v) {
    if (c->period) {
        unsigned int old = c->compare;
        switch (addr) {
        case 0xd011: c->compare = (old & 255) | ((v & 128u) << 1); break;
        case 0xd012: c->compare = (old & 256) | v; break;
        case 0xd019:
            if (v & 1) c->pending = false;
            return;
        }
        if (old != c->compare && c->compare == raster(c)) request_irq(c);
    }
    c->mem[addr] = v;
    c->valid[addr] = 1;
}

static void enter(Cpu *c, bool irq, struct prof_event *event) {
    struct prof_frame *f = &c->stack[c->depth++];
    f->fn = &c->function[irq ? 1 : 0][c->pc];
    f->recursive = false;
    /* A routine re-entered by an IRQ has a separate time budget. Only
       fold calls into their ancestor on the same side of an IRQ. */
    if (!irq && f->fn->active) {
        unsigned int i = c->depth-1;
        while (i && !c->stack[i-1].irq) {
            if (c->stack[--i].fn == f->fn) {
                f->recursive = true;
                break;
            }
        }
    }
    f->fn->calls++;
    f->fn->active++;
    f->sp = c->sp;
    f->irq = irq;
    f->event = event;
    f->cycles = 0;
    if (irq) {
        f->line = c->trigger_line;
        f->request = c->requested;
        f->second_cycles = 0;
        f->second = false;
        c->irq_depth++;
    }
}

static void charge(Cpu *c, unsigned int ticks) {
    struct prof_frame *f = &c->stack[c->depth - 1];
    f->cycles += ticks;
    f->fn->self += ticks;
    if (c->irq_depth) c->irq_cycles += ticks;
}

static void leave(Cpu *c, const char *why, bool partial) {
    struct prof_frame *f = &c->stack[--c->depth];
    struct prof_function *fn = f->fn;
    /* Count a recursive routine's inclusive time once for percentages. */
    fn->active--;
    if (!f->recursive) fn->total += f->cycles;
    fn->sum += f->cycles;
    if (fn->peak < f->cycles) fn->peak = f->cycles;
    if (partial) fn->partial++;
    if (f->irq) {
        struct prof_line *line = &c->line[f->line];
        line->cycles += f->cycles;
        if (line->peak < f->cycles) line->peak = f->cycles;
        if (f->second) {
            unsigned int i = c->depth;
            while (!c->stack[i-1].irq) i--;
            c->stack[i-1].second_cycles += f->cycles;
        }
        if (f->second_cycles) {
            uint64_t pair = f->cycles + f->second_cycles;
            line->pairs++;
            line->pair_cycles += pair;
            if (pair > line->pair_peak) line->pair_peak = pair;
        }
        c->irq_depth--;
        if (f->event != NULL) {
            f->event->elapsed = c->clock - f->event->entry + (partial ? 0u : 1u);
            f->event->cycles = f->cycles;
            f->event->exit = why;
        }
    } else if (c->depth) c->stack[c->depth - 1].cycles += f->cycles;
}

static bool interrupt(Cpu *c) {
    struct prof_event *event = NULL;
    struct prof_line *line = &c->line[c->trigger_line];
    uint16_t handler = word(c, (uint16_t)c->vector);
    uint64_t delay = c->clock - c->requested;
    bool second = false;
    if (c->limit - c->clock < 7) return false;
    if (!c->valid[c->vector] || !c->valid[c->vector+1] || !c->valid[handler]) {
        c->reason = "missing IRQ vector or handler";
        c->failed = true;
        return false;
    }
    if (c->interrupts < MAX_EVENTS) {
        event = &c->events[c->interrupts];
        event->request = c->requested;
        event->entry = c->clock;
        event->line = c->trigger_line;
        event->handler = handler;
        event->depth = c->irq_depth + 1;
    }
    if (c->irq_depth) {
        unsigned int i = c->depth;
        while (!c->stack[i-1].irq) i--;
        c->nested++;
        if (c->requested / c->period == c->stack[i-1].request / c->period + 1) {
            line->second++;
            second = true;
            if (event) event->second = true;
            c->doubles++;
        }
    }
    if (!line->count || delay < line->min_delay) line->min_delay = delay;
    if (delay > line->max_delay) line->max_delay = delay;
    line->count++;
    if (delay > c->max_latency) c->max_latency = delay;
    c->interrupts++;
    push(c, (uint8_t)(c->pc >> 8));
    push(c, (uint8_t)c->pc);
    push(c, c->flags);
    c->flags |= IRQ_MASK;
    c->masked = true;
    c->pc = handler;
    enter(c, true, event);
    c->stack[c->depth-1].second = second;
    charge(c, 7);
    advance(c, 7);
    return true;
}

/* Disassembler tables intentionally print some unofficial NOPs as implied.
   The CPU must still fetch all their operands. */
static Adr_types mode_for(uint8_t code) {
    switch (code) {
    case 0x44: case 0x64: return ADR_ZP;
    case 0x34: case 0x54: case 0x74: case 0xd4: case 0xf4: return ADR_ZP_X;
    case 0x3c: case 0x5c: case 0x7c: case 0xdc: case 0xfc: return ADR_ADDR_X;
    case 0x2b: case 0x82: case 0x89: case 0xc2: case 0xe2: case 0xeb: return ADR_IMMEDIATE;
    default: return (Adr_types)(c6502i.disasm[code] >> 8);
    }
}

static bool unsupported(uint8_t code) {
    switch (code) {
    case 0x6b: case 0x8b: case 0x93: case 0x9b: case 0x9c: case 0x9e:
    case 0x9f: case 0xab: case 0xbb: return true;
    default: return false;
    }
}

static uint16_t effective(Cpu *c, Adr_types mode, uint16_t pc, bool *cross, bool *taken, unsigned int *len) {
    uint8_t arg = c->mem[(uint16_t)(pc + 1)];
    uint16_t addr = word(c, (uint16_t)(pc + 1)), base;
    *len = 2;
    switch (mode) {
    case ADR_REG: case ADR_IMPLIED: *len = 1; return 0;
    case ADR_IMMEDIATE: return (uint16_t)(pc + 1);
    case ADR_ZP: return arg;
    case ADR_ZP_X: return (uint8_t)(arg + c->x);
    case ADR_ZP_Y: return (uint8_t)(arg + c->y);
    case ADR_ZP_X_I: case ADR_ZP_I_Y:
        if (mode == ADR_ZP_X_I) arg = (uint8_t)(arg + c->x);
        base = (uint16_t)(c->mem[arg] | (c->mem[(uint8_t)(arg + 1)] << 8));
        if (mode == ADR_ZP_X_I) return base;
        addr = (uint16_t)(base + c->y);
        break;
    case ADR_ADDR_X: case ADR_ADDR_Y:
        *len = 3;
        base = addr;
        addr = (uint16_t)(base + (mode == ADR_ADDR_X ? c->x : c->y));
        break;
    case ADR_REL: {
        static const uint8_t masks[] = {NEGATIVE, OVERFLOW, CARRY, ZERO};
        uint8_t code = c->mem[pc];
        *taken = ((c->flags & masks[code >> 6]) != 0) == ((code & 32) != 0);
        base = (uint16_t)(pc + 2);
        addr = (uint16_t)(base + (int8_t)arg);
        break;
    }
    case ADR_ADDR_0_I:
        *len = 3;
        return (uint16_t)(c->mem[addr] | (c->mem[(addr & 0xff00) | (uint8_t)(addr + 1)] << 8));
    default: *len = 3; return addr;
    }
    *cross = (addr >> 8) != (base >> 8);
    return addr;
}

static void modify(Cpu *c, uint8_t code, uint16_t addr, uint8_t v, bool accumulator) {
    uint8_t carry = c->flags & CARRY;
    unsigned int group = code >> 5;
    if (!accumulator) write_byte(c, addr, v); /* NMOS dummy write, notably ASL $d019 */
    switch (group) {
    case 0: case 1:
        flag(c, CARRY, (v & 128) != 0);
        v = (uint8_t)((v << 1) | (group == 1 ? carry : 0));
        break;
    case 2: case 3:
        flag(c, CARRY, (v & 1) != 0);
        v = (uint8_t)((v >> 1) | (group == 3 ? carry << 7 : 0));
        break;
    case 6: v--; break;
    case 7: v++; break;
    }
    nz(c, v);
    if (accumulator) c->a = v;
    else write_byte(c, addr, v);
    if ((code & 3) == 3) {
        switch (group) {
        case 0: c->a = nz(c, c->a | v); break; /* SLO */
        case 1: c->a = nz(c, c->a & v); break; /* RLA */
        case 2: c->a = nz(c, c->a ^ v); break; /* SRE */
        case 3: adc(c, v); break;              /* RRA */
        case 6: compare(c, c->a, v); break;    /* DCP */
        case 7: sbc(c, v); break;              /* ISC */
        }
    }
}

static void execute_op(Cpu *c, uint8_t code, uint16_t addr, bool taken) {
    uint8_t v = read_byte(c, addr);
    /* Group one opcodes share the same operation across addressing modes. */
    if ((code & 3) == 1) {
        switch (code >> 5) {
        case 0: c->a = nz(c, c->a | v); break;
        case 1: c->a = nz(c, c->a & v); break;
        case 2: c->a = nz(c, c->a ^ v); break;
        case 3: adc(c, v); break;
        case 4: if (code != 0x89) write_byte(c, addr, c->a); break;
        case 5: c->a = nz(c, v); break;
        case 6: compare(c, c->a, v); break;
        case 7: sbc(c, v); break;
        }
        return;
    }
    switch (code) {
    case 0x10: case 0x30: case 0x50: case 0x70:
    case 0x90: case 0xb0: case 0xd0: case 0xf0:
        if (taken) c->pc = addr;
        break;
    case 0x4c: case 0x6c: c->pc = addr; break;
    case 0x20:
        push(c, (uint8_t)((c->pc - 1) >> 8));
        push(c, (uint8_t)(c->pc - 1));
        c->pc = addr;
        enter(c, false, NULL);
        break;
    case 0x60:
        if (c->depth == 1) { c->reason = "RTS"; break; }
        if (c->stack[c->depth-1].irq || c->sp != c->stack[c->depth-1].sp) {
            c->failed = true; c->reason = "unbalanced RTS"; break;
        }
        addr = pop(c);
        addr |= (uint16_t)(pop(c) << 8);
        c->pc = (uint16_t)(addr + 1);
        leave(c, "RTS", false);
        break;
    case 0x40: {
        unsigned int i = c->depth;
        if (!c->irq_depth && i == 1) { c->reason = "RTI"; break; }
        /* Stable raster code may discard the second hardware frame with TXS. */
        while (i && (!c->stack[i-1].irq || c->stack[i-1].sp != c->sp)) i--;
        if (!i) { c->failed = true; c->reason = "unbalanced RTI"; break; }
        while (c->depth > i) leave(c, "stack-restore", false);
        c->flags = (uint8_t)((pop(c) & ~BREAK_FLAG) | RESERVED);
        addr = pop(c);
        c->pc = (uint16_t)(addr | (pop(c) << 8));
        leave(c, "RTI", false);
        break;
    }
    case 0x08: push(c, c->flags | BREAK_FLAG); break;
    case 0x28: c->flags = (uint8_t)((pop(c) & ~BREAK_FLAG) | RESERVED); break;
    case 0x48: push(c, c->a); break;
    case 0x68: c->a = nz(c, pop(c)); break;
    case 0x18: flag(c, CARRY, false); break;
    case 0x38: flag(c, CARRY, true); break;
    case 0x58: flag(c, IRQ_MASK, false); break;
    case 0x78: flag(c, IRQ_MASK, true); break;
    case 0xb8: flag(c, OVERFLOW, false); break;
    case 0xd8: flag(c, DECIMAL, false); break;
    case 0xf8: flag(c, DECIMAL, true); break;
    case 0x24: case 0x2c:
        flag(c, ZERO, (c->a & v) == 0);
        flag(c, NEGATIVE, (v & NEGATIVE) != 0);
        flag(c, OVERFLOW, (v & OVERFLOW) != 0);
        break;
    case 0x84: case 0x94: case 0x8c: write_byte(c, addr, c->y); break;
    case 0x86: case 0x96: case 0x8e: write_byte(c, addr, c->x); break;
    case 0xa0: case 0xa4: case 0xb4: case 0xac: case 0xbc: c->y = nz(c, v); break;
    case 0xa2: case 0xa6: case 0xb6: case 0xae: case 0xbe: c->x = nz(c, v); break;
    case 0xc0: case 0xc4: case 0xcc: compare(c, c->y, v); break;
    case 0xe0: case 0xe4: case 0xec: compare(c, c->x, v); break;
    case 0x88: c->y = nz(c, c->y - 1u); break;
    case 0xc8: c->y = nz(c, c->y + 1u); break;
    case 0xca: c->x = nz(c, c->x - 1u); break;
    case 0xe8: c->x = nz(c, c->x + 1u); break;
    case 0x8a: c->a = nz(c, c->x); break;
    case 0x98: c->a = nz(c, c->y); break;
    case 0x9a: c->sp = c->x; break;
    case 0xa8: c->y = nz(c, c->a); break;
    case 0xaa: c->x = nz(c, c->a); break;
    case 0xba: c->x = nz(c, c->sp); break;
    case 0x0a: case 0x2a: case 0x4a: case 0x6a: modify(c, code, addr, c->a, true); break;
    case 0x0b: case 0x2b: /* ANC */
        c->a = nz(c, c->a & v); flag(c, CARRY, (c->a & 128) != 0); break;
    case 0x4b: /* ALR */
        c->a &= v; flag(c, CARRY, (c->a & 1) != 0); c->a = nz(c, c->a >> 1); break;
    case 0xcb: /* AXS */
        compare(c, c->a & c->x, v); c->x = (uint8_t)((c->a & c->x) - v); break;
    case 0xeb: sbc(c, v); break;
    case 0xa3: case 0xa7: case 0xaf: case 0xb3: case 0xb7: case 0xbf:
        c->a = c->x = nz(c, v); break;
    case 0x83: case 0x87: case 0x8f: case 0x97: write_byte(c, addr, c->a & c->x); break;
    case 0xea: case 0x1a: case 0x3a: case 0x5a: case 0x7a: case 0xda: case 0xfa:
    case 0x80: case 0x82: case 0xc2: case 0xe2: case 0x04: case 0x44: case 0x64:
    case 0x14: case 0x34: case 0x54: case 0x74: case 0xd4: case 0xf4:
    case 0x0c: case 0x1c: case 0x3c: case 0x5c: case 0x7c: case 0xdc: case 0xfc:
        break;
    default: /* Remaining opcodes after JAM/unstable checks are memory RMW. */
        modify(c, code, addr, v, false);
        break;
    }
}

void profile_execute(Cpu *c) {
    c->sp = 0xff;
    c->flags = RESERVED | IRQ_MASK;
    c->masked = true;
    c->compare = 311;
    enter(c, false, NULL);
    while (!c->reason && c->clock < c->limit) {
        uint16_t pc = c->pc, addr;
        uint8_t code = c->mem[pc], old_flags = c->flags;
        struct prof_site *s = &c->site[pc];
        unsigned int len, ticks;
        bool cross = false, taken = false;
        bool irq = c->period && c->pending && !c->masked && (c->mem[0xd01a] & 1);
        if (signal_received) { c->failed = true; c->reason = "interrupted"; break; }
        if (pc == c->stop) { c->reason = "stop address"; break; }
        if (c->depth >= MAX_DEPTH && (irq || code == 0x20)) {
            c->failed = true; c->reason = "stack depth limit"; break;
        }
        if (irq) {
            if (!interrupt(c)) break;
            continue;
        }
        if (!c->valid[pc]) { c->failed = true; c->reason = "execution outside image"; break; }
        if (!code) { c->reason = "BRK (before execution)"; break; }
        if (!cycles_nmos(code, false, false)) { c->failed = true; c->reason = "JAM/KIL"; break; }
        if (unsupported(code)) { c->failed = true; c->reason = "unsupported opcode"; break; }
        addr = effective(c, mode_for(code), pc, &cross, &taken, &len);
        if ((len > 1 && !c->valid[(uint16_t)(pc+1)]) || (len > 2 && !c->valid[(uint16_t)(pc+2)])) {
            c->failed = true; c->reason = "truncated instruction"; break;
        }
        ticks = cycles_nmos(code, taken, cross);
        if (ticks > c->limit - c->clock) break;
        if (s->cost.hits && s->opcode != code) s->changed = true;
        s->opcode = code;
        s->cost.hits++;
        s->cost.cycles += ticks;
        if (cross && ticks > cycles_nmos(code, taken, false)) s->crosses++;
        c->op[code].hits++;
        c->op[code].cycles += ticks;
        c->instructions++;
        charge(c, ticks);
        advance(c, ticks - 1);
        c->pc = (uint16_t)(pc + len);
        execute_op(c, code, addr, taken);
        advance(c, 1);
        c->masked = (((code == 0x58 || code == 0x78 || code == 0x28) ? old_flags : c->flags) & IRQ_MASK) != 0;
    }
    {
        bool partial = !c->reason || c->failed || c->depth > 1;
        if (!c->reason) c->reason = "cycle budget";
        while (c->depth) leave(c, "partial", partial);
    }
}
