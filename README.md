
# 65tass

65tass is a multi pass optimizing macro assembler for the 65xx series of
processors.

## Installation

Executables for released versions are not difficult to come by.

On Linux there's a good chance it is already included in the package manager of
the distribution. It's also in ports for the BSDs. If the packaged version
is out of date, you can compile from source.

For Windows 65tass is packaged in MSYS2 for a variety of target architectures
including Aarch64. For old versions of Windows (down to XP running on a 686)
Sourceforge hosts binaries. Manual compilation for even older Windows versions
or 32 bit DOS should be possible for those who dare.

## Compilation

The only dependencies are a working C compiler and Make.

The Makefile was written to support both GNU Make and BSD Make.

The project provides platform-specific makefiles:

- `makefileLinuxGCC` builds a native Linux `65tass` binary with GCC.
  Run `make -f makefileLinuxGCC`.
- `makefileWindowsMingw` cross-compiles `65tass.exe` with MinGW; adjust `CC`
  if the compiler has a different name.
- `makefileWindowsCL` builds `65tass.exe` natively with Microsoft C (`nmake
  -f makefileWindowsCL`).

The MinGW build uses `.mingw.o` files so it can share a directory with
the native Linux build. MSVC uses `.obj`. Both Windows builds produce
`65tass.exe`. Use separate directories to keep both executables.

### Makefile targets

If no target is given it just compiles the binary. Other useful targets:

- clean: removes the selected build's objects and executable (`65tass` on
  Linux or `65tass.exe` on Windows)
- distclean: same as clean
- test: build and run the assembly and runner tests (`makefileLinuxGCC`)

These targets assume that "prefix" is set otherwise the destination will be
/usr/local. It's recommended to check what these targets actually do to avoid
surprises.

- install-man: installs the man file man1
- install-doc: installs the reference manual to doc dir
- install: install everything, with symbols
- install-strip: install everything, without symbols
- uninstall: remove what was installed

## Usage

This document would become way too long if I'd go into details so please check
the reference manual!

As it's a command line assembler the source files are edited in a text editor.
Sample syntax highlight configuration files are included for these editors:

- Crimson editor
- Gedit
- Jedit
- Kate
- Mcedit
- Notepad++
- PSPad
- Sublime
- VIM

I saw that there exists a VSCode extension as well. Last time I've checked it
didn't display warning messages and so may need manual tweaking at source
level.

Relaunch64 directly supports 65tass and can even do code completion for simple
projects.

65tass is normally used as a part of a build system. For example it's invoked
from a Makefile, script or batch file. Some text editors may be configured to
invoke binary for compilation which might be handy.

Diagnostic messages are printed to console by default but may be saved to a
file. There are various output formats for the results.

## 65tass additions

65tass adds signed and unsigned aliases for the standard integer data
directives: `.u8`/`.s8`, `.u16`/`.s16`, `.u24`/`.s24`, and `.u32`/`.s32`.
They are aliases for `.byte`/`.char`, `.word`/`.sint`, `.long`/`.lint`, and
`.dword`/`.dint`, respectively.

For floating-point output, `.f88`, `.f124`, `.f168`, and `.f248` write signed
8.8, 12.4, 16.8, and 24.8 fixed-point values, while `.f32` writes a 32-bit
IEEE-754 single-precision value. A decimal literal can instead carry a
`pf88`, `pf124`, `pf168`, `pf248`, `pf32` or `pf40` suffix.
`pf32` uses the first four bytes of the Microsoft MBF/F40 encoding.
`.text 1.24pf40` writes all five bytes in C64 BASIC order.

The command-line conversion helpers `-f32tof40`/`-f64tof40` and
`-f32tof8.8`, `-f32tof12.4`, `-f32tof16.8`, `-f32tof24.8` (with analogous
`-f64...` forms) print fixed-point or MBF/F40 representations for a supplied
number.

## Listing layout

The 65tass listing uses only spaces and fixed columns, so it looks the same in
every editor: offset, cycles (with `--list-cycles`), hex bytes (8 data bytes
fit), monitor, source. `--list-classic` gives back the 64tass layout with tabs.

    ;Offset  ;Cycles    ;Hex                     ;Monitor          ;Source
    .1000    [ 2     ]  a2 00                    ldx #$00                  ldx #$00
    .1002    [ 2     ]  e8                       inx               loop    inx
    .1005    [ 2/3   ]  d0 fb                    bne $1002                 bne loop
    >0836               43 49 41 4f 20 44 41 4c                            .text "CIAO DAL 6502",13

## CPU cycles in the listing

`--list-cycles` adds a `;Cycles` column to the listing (off by default). It
covers all supported CPUs: NMOS 6502 with illegal opcodes (C64, VIC-20, C128,
Plus/4, C16), 65DTV02, 65C02/R65C02/W65C02, 65816 (following `.as/.al`,
`.xs/.xl` and `.dpage`), 65CE02 and 4510 (Commodore 65, from the C65 System
Specification). Branches show `not taken/taken`, with `p` when the taken
branch crosses a page; `?` marks opcodes without documented timing (45GS02
prefixed instructions, 65EL02 extensions).

    65tass --m4510 --list-cycles -L list.txt a.asm

`.cycles [<iterations>]` ... `.endcycles` writes the total of a block into the
listing. The iteration count is the explicit hypothesis: the loop branch at
the end of the block counts taken `iterations-1` times and not taken once.

            .cycles 16
    loop    inx
            cpx #$10
            bne loop
            .endcycles      ; listing: ;******  Cycles: 111 (16 iterations, ...)

With a label (`name .endcycles`) the total is a constant tuple
`(minimum, maximum)` that the source can check, for example
`.cerror name[1] > 63, "too slow"`.

## Diagnostics in JSON

`--error-json=<file>` writes the error and warning messages in JSON as well
(`-` for the standard output), for editors, language servers and CI. The text
messages do not change. One object, one diagnostic per line:

    65tass -Wall --error-json=errors.json a.asm

    {"program":"65tass","version":"1.60.3243+","format":1,"diagnostics":[
    {"severity":"warning","name":"-Wleading-zeros","message":"leading zeros ignored","file":"a.asm","line":12,"column":13,"source":"        lda 0001","included_from":[],"notes":[]}
    ],"errors":0,"warnings":1}

`name` is the diagnostic option (`-Wshadow`...) or null, `column` counts
characters from 1, `included_from` is the include chain and `notes` the notes
of the message. `--error-json-append` appends, `--no-error-json` turns it off.
See README.txt for the details.

## Source map

`--source-map=<file>` writes, for every source line which produces bytes, the
CPU address, the offset, the length and the file and line, also inside macros
and included files, with the chain of callers (`m` macro, `i` include):

    65tass --source-map=a.map a.asm -o a.prg

    F 1 a.asm
    F 2 inc/io.asm
    1000 1000 2 1:11
    1004 1004 1 1:3 m1:8 m1:12
    1009 1009 1 2:2 i1:13
    0400 100f 2 1:21

`--source-map-vice=<file>` gives the same lines as VICE monitor labels
(`al 1004 .a_3`). See README.txt for the details.

## C64 and C65 memory checks

Use `--check-c64` to check the placement of instructions and data. For
example, a byte placed at `$d020` conflicts with I/O at the default
`$01=$37`. The same address exposes RAM with `--check-c64=34`.

    ./65tass --check-c64 --map=c64.map -o demo.prg test/src/memory/logical.asm
    ./65tass --check-c64=34 --no-output test/src/memory/ram.asm
    ./65tass --m4510 --check-c65=20,20,a0,80 --map=c65.map -o demo65.prg test/src/memory/map4510.asm

Both checks are off by default. The optional values are hexadecimal bytes
for the effective C64 port or the C65 MAP registers A, X, Y, Z. The check
assumes a single configuration for the whole program. It reports overlaps,
zero page, stack and sensitive memory areas. With `--map` the extra table
shows CPU address, output offset and physical address after mapping.
Neither switch changes the CPU selection or the bytes written.

Use `-Werror=memory` to stop the build on a conflict, `-Wno-memory` to keep
only the extended map or `--no-check-memory` to cancel the check.
See README.txt for the memory model and its limits.

## Include a source file once

Use `.includeonce` when several parts of a program need the same definitions
or routine. The following example emits one copy of `helper` at `$1004`.

    * = $1000
    jsr helper
    rts
    .includeonce "inc/helper.inc"
    .includeonce "./inc/helper.inc"

The first inclusion determines the scope. The guard applies across all
input files in each assembly pass. An earlier `.include` or `.binclude`
also counts. Use those directives to request another copy explicitly.
Relative paths and `-I` work as for `.include`.

    ./65tass -b -o demo.bin test/src/once/basic.asm
    bash test/run_tests.sh once/

## Optimization report and static checks

Generate a report without writing a binary, or print it to standard output.

    ./65tass --opt-report=report.txt --no-output test/src/analysis/savings.asm
    ./65tass --opt-report=- --no-output -Wregister-use -Wsuspicious-address -Wcpu-model program.asm

Each row gives the source location, CPU address, opcode, instruction, advice
and estimated savings in bytes and cycles. On a 6502 the second of two
consecutive `clc` instructions can save one byte and two cycles. The report
does not edit the source or change the emitted bytes. Check entry points,
stack use, flags and timing before applying a suggestion.

`--opt-report` runs the optimization and immediate checks independently of
the corresponding console warnings. A possible missing `#` changes the
meaning of a memory read. These checks and rows with unknown costs (`?`)
are excluded from totals. `--no-opt-report` cancels the report.

- `-Wregister-use` warns on a register read before a local write. A caller
  may have supplied the value.
- `-Wsuspicious-address` checks indirect pointers at the end of the direct
  page and jumps or calls into their own operands.
- `-Wcpu-model` checks processor-specific hazards, including MAP without
  EOM on the 4510 and the meaning of STZ on the 65CE02 family.

For undocumented NMOS opcodes, use `--m6502`. JAM (also known as KIL)
halts the CPU until reset. Use `-Werror=cpu-model` to reject it and other
flagged hazards. The NMOS example is for assembly only.

    ./65tass --m6502 --opt-report=- --no-output test/src/analysis/nmos.asm

## Incremental assembly on Linux

Run the same command twice from the project root.

    ./65tass --incremental -M demo.d -o demo.prg examples/incremental/screen.asm

The first run writes the program and a Make dependency file. The second
prints `Up to date` and leaves both files untouched. Omit `-M demo.d` to
use `demo.prg.d`. Give each independent program a separate output and
dependency file. To force a normal assembly, omit `--incremental` or use
`--no-incremental`.

The check covers sources, includes, binary inputs, earlier candidates on
the include search path, command arguments, the assembler and all requested
output files. It compares Linux file metadata, including nanosecond change
times. Standard input, standard output as a target and append modes always
run the assembly. A skipped build does not replay console diagnostics.

All sources passed to one invocation share symbols and passes. They rebuild
together. Try the two independent programs in [examples/incremental](examples/incremental).

    make -C examples/incremental
    make -C examples/incremental

Changing `screen.inc` rebuilds only `screen.prg`. Changing `common.inc`
rebuilds both programs. See README.txt for the dependency file format
and limitations. Use `./65tass -h` or `./65tass --help` for the quick
guide to all implemented phases.

## Built-in NMOS 6502/6510 profiler

Run an assembly project or a CBM PRG in the CPU simulator. Start with
[three working examples](examples/profile12). No external emulator is needed.

    ./65tass --profile --opt-report=opt.txt examples/profile12/functions.asm
    ./65tass --profile --profile-frames=3 examples/profile12/raster.asm
    ./65tass --profile --profile-frames=200 --profile-top=20 \
        --profile-report=irq.txt examples/profile12/double_irq.asm

In the first example, `update` runs 100 times. Its own instructions use
1,700 cycles (40.47%). Including `draw` brings the cost to 3,100 cycles
(73.79% of 4,201). The phase 7 suggestion saves an estimated 9 cycles per
call, or 900 cycles for this run. Review stack use before changing the code.

The function table ranks entry points, JSR targets and IRQ handlers. It
reports calls, self and inclusive costs, shares of total CPU time, average,
peak and unfinished calls. Inclusive percentages overlap. IRQs have their
own cost, separate from the interrupted function. The raster table shows
the delay before interrupt entry and the combined cost of nested IRQs on
successive lines. The timeline shows the first 128 IRQs. Totals cover the
entire run. Use `--profile-raster=ntsc` to override the PAL frame default.

Save a PRG with labels and a source map to profile it again later.

    ./65tass -o demo.prg --vice-labels -l demo.lbl --source-map=demo.map \
        examples/profile12/functions.asm
    ./65tass --profile-prg --profile-labels=demo.lbl --profile-map=demo.map \
        --profile-start=start --profile-stop=done demo.prg

Use `--profile-cycles=10000000` for longer runs. The default is one million
cycles. A frame budget replaces that default. The CPU model omits ROM,
bank switching, CIA timers, sprites and VIC-II bus stalls. Check raster
stability with VICE or hardware. See README.txt for options and limits.

## VICE debugger, CPU profiles and editor support

Build `./65tass` first. The two Python tools use the standard library.
Run these examples from the project root. Try the saved trace without VICE:

    python3 -I tools/vice65.py examples/vice9/main.asm --trace examples/vice9/loop.trace

With VICE 3.10, start a separate local C64 and stop at `done`:

    python3 -I tools/vice65.py examples/vice9/main.asm --launch x64sc \
        -c "reload start" -c "break done" -c line -c continue -c step -c "profile 8"

From PowerShell in a WSL checkout, use `python.exe` and `--launch x64sc.exe`
on one line. The debugger can assemble in WSL and talk to Windows VICE.
Omit the `-c` arguments for an interactive prompt. Use `help` for commands.
`reload start` writes the PRG into emulated RAM and sets PC to `start`.
The example runs DEX three times (6 cycles) and BNE three times (8 cycles).
See [the example sources](examples/vice9) and README.txt for details.

For a Linux/WSL editor with a stdio LSP client, configure this command:

    python3 -I tools/lsp65.py --main examples/vice9/main.asm

Or try the [Neovim configuration](examples/vice9/nvim.lua):

    nvim -u examples/vice9/nvim.lua examples/vice9/main.asm

Open `loop.inc`, place the cursor on the operand in `bne loop` and press
`gd` for the definition or `gr` for references. Use Ctrl-X Ctrl-O in insert
mode for completion. Try changing the operand to `missing` before saving.
The server checks unsaved buffers using `--error-json` and `-a`.
Use `--raw` for projects assembled without `-a`.

For an editor with a [Debug Adapter Protocol](https://microsoft.github.io/debug-adapter-protocol/overview)
client, set the stdio adapter command to:

    python3 -I tools/vice65.py examples/vice9/main.asm --dap --launch x64sc

Send a `launch` request with `entry` set to `start` (the default).
Set a breakpoint at line 5 and continue. The adapter exposes the current
CPU frame and registers. For a running local emulator use `--port 6502`
instead of `--launch x64sc` and send `attach`. This preserves existing RAM.

## Big-endian data and 65816 bank mirrors

The default byte order remains little-endian. The following directives
write the most significant byte first for each value in a list.

| Width | Unsigned | Signed |
|---|---|---|
| 16 bits | `.bigword` | `.bigsint` |
| 24 bits | `.biglong` | `.biglint` |
| 32 bits | `.bigdword` | `.bigdint` |

    table   .bigword $1234, $abcd   ; 12 34 ab cd
            .word table[0]          ; 34 12
            .bigsint -2             ; ff fe

On the 65816, declare a mirror only when the hardware maps the specified
range to the same storage in both banks. This example assumes data bank 0.

            .cpu "65816"
            .databank $00
            .dbmirror $00, $7e, $0000, $1fff
            lda $7e1234             ; ad 34 12
            .dbmirror ?
            lda $7e1234             ; af 34 12 7e

Only unindexed data accesses can use the mirror. The declaration leaves
symbol values, jump destinations and output addresses unchanged. See
[examples/formats10](examples/formats10) and the reference manual.

## Extracting four bytes

In the normal expression parser, use these prefixes to load the four
bytes of a value. The following example targets the 45GS02.

    value = $44332211
        lda #<value     ; $11, bits 0-7
        ldx #>value     ; $22, bits 8-15
        ldy #<<value    ; $33, bits 16-23 (bank byte)
        ldz #>>value    ; $44, bits 24-31

The binary shifts `a << b` and `a >> b` retain their meaning. For byte
strings and MBF literals the prefixes read offsets 0 through 3 in memory
order. Use `full[4]` for the fifth byte of `full = 1.24pf40`. Labels use
the CPU address. For instance, a 16-bit CPU label has zero in bytes 2 and 3.

**Compatibility** Older 65tass and 64tass can silently read `#>>value`
as `#>(>value)`, yielding zero. Use `#<(value >> 24)` for portable code.
Parenthesize nested unary operators when that was the intent. See the
[assembly examples](examples/bytes11) and the extraction table in README.txt.

## Tests

`test/` holds a regression suite: one source per CPU (all 256 opcodes for the
CSG 4510, checked against the Commodore 65 System Specification opcode table),
directive tests and expected-error cases, with the expected binaries, listings
and messages. Build first, then run it from the project root:

    make -f makefileLinuxGCC
    bash test/run_tests.sh

The suite needs Bash and Python 3.7 or later. To build, run the suite and
test the runner itself in one step, use `make -f makefileLinuxGCC test`.
GitHub Actions runs this target only on Ubuntu with GCC.

For each successful assembly the runner compares the bytes with the expected
`.bin` and checks the file size and memory ranges against a separate
`.layout` file. Moving code can leave all the bytes of a `-b` binary unchanged.
The memory map (`--map`) still shows the new addresses.

    bash test/run_tests.sh memory/
    bash test/run_tests.sh layout/
    bash test/run_tests.sh --keep layout/gap

In `test/src/layout/gap.asm`, two bytes at `$1000` and one at `$1008`
produce this `test/expected/layout/gap.layout` file:

    size 9
    data $1000-$1001
    gap $1002-$1007
    data $1008-$1008

The six bytes of padding count towards the file size. See `test/LEGGIMI.txt`
for the options and the file format, and `roadMap/fase4_rapporto.txt` for
the checks and examples.

## Support

Bug reports and feature requests:

https://sourceforge.net/p/tass64/bugs/
https://sourceforge.net/p/tass64/feature-requests/

The current reference manual is available in README.txt and README.html. For the
last release it can be read online at:

https://tass64.sourceforge.net/

## Contributing

Development is done at:

https://sourceforge.net/p/tass64

SVN repository:

https://svn.code.sf.net/p/tass64/code/trunk

## License

GNU GENERAL PUBLIC LICENSE Version 2, June 1991

## Project status

It is actively maintained. Release frequency might vary and might be too long
for some. If so please try to compile the current repository version. It might
have bug fixes already but on the other hand it might have new problems.

