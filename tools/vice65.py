#!/usr/bin/env python3
"""65tass source debugger and CPU history profiler for the VICE binary monitor."""
# GPL v2 or later. Protocol: https://vice-emu.sourceforge.io/vice_13.html
import argparse
from bisect import bisect_right
from contextlib import contextmanager
import os
from pathlib import Path
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time


ROOT = Path(__file__).resolve().parents[1]
HELP = """reload [symbol]  Rebuild/read the PRG, load RAM, optionally set PC
break symbol     Break on execution (also accepts $1234 or scope.name)
delete symbol    Delete a breakpoint owned by this session
regs             Show registers, source line and callers
step             Advance one machine instruction
line             Advance to a different source line (bounded)
next             Step over a subroutine
continue         Run until VICE stops or the timeout expires
profile [count]  Read the most recent instructions and CPU clocks (VICE 3.10)
quit             End this debugger session"""


def word(data, pos=0):
    return struct.unpack_from('<H', data, pos)[0]


def items(data, count, pos):
    for _ in range(count):
        size = data[pos]
        pos += 1
        if not size or pos + size > len(data):
            raise ValueError('invalid VICE item length')
        yield data[pos:pos + size]
        pos += size


class Monitor:
    def __init__(self, sock):
        self.sock = sock
        self.serial = 0
        self.registers = {}
        self.request(0x83, b'\0')
        if 'PC' not in self.registers:
            raise ValueError('VICE did not advertise a PC register')

    def read(self, n):
        data = bytearray()
        while len(data) < n:
            part = self.sock.recv(n - len(data))
            if not part:
                raise ConnectionError('VICE closed the connection')
            data.extend(part)
        return bytes(data)

    def response(self):
        stx, version, n, kind, err, rid = struct.unpack('<BBIBBI', self.read(12))
        if stx != 2 or version != 2 or n > 16 * 1024 * 1024:
            raise ValueError('invalid VICE binary monitor header')
        data = self.read(n)
        if kind == 0x61:
            raise RuntimeError('VICE CPU JAM at $%04x' % word(data))
        return kind, err, rid, data

    def request(self, cmd, payload=b'', wait=False):
        self.serial += 1
        self.sock.sendall(struct.pack('<BBIIB', 2, 2, len(payload), self.serial, cmd) + payload)
        answer = None
        stopped = False
        while True:
            kind, err, rid, data = self.response()
            if rid == self.serial:
                if err:
                    raise RuntimeError('VICE command $%02x failed ($%02x)' % (cmd, err))
                answer = data
                if cmd == 0x83:
                    for entry in items(data, word(data), 2):
                        self.registers[entry[3:3+entry[2]].decode('ascii').upper()] = entry[0]
            if kind == 0x63:
                stopped = False
            if kind == 0x62:
                stopped = True
            if answer is not None and (not wait or stopped):
                return answer

    def regs(self):
        data = self.request(0x31, b'\0')
        values = {r[0]: word(r, 1) for r in items(data, word(data), 2)}
        return {k: values[v] for k, v in self.registers.items() if v in values}

    def load(self, start, body, pc):
        banks = self.request(0x82)
        names = {b[3:3+b[2]].lower(): word(b) for b in items(banks, word(banks), 2)}
        if b'ram' not in names:
            raise ValueError('VICE has no RAM bank for this machine')
        for offset in range(0, len(body), 8192):
            chunk = body[offset:offset+8192]
            addr = start + offset
            self.request(0x02, struct.pack('<BHHBH', 0, addr, addr+len(chunk)-1, 0,
                                          names[b'ram']) + chunk)
        if pc is not None:
            self.request(0x32, struct.pack('<BHBBH', 0, 1, 3, self.registers['PC'], pc))

    def breakpoint(self, addr):
        data = self.request(0x12, struct.pack('<HHBBBBB', addr, addr, 1, 1, 4, 0, 0))
        return struct.unpack_from('<I', data)[0]

    def delete(self, number):
        self.request(0x13, struct.pack('<I', number))

    def history(self, count):
        if not 1 <= count <= 65535:
            raise ValueError('history count must be between 1 and 65535')
        data = self.request(0x86, struct.pack('<BI', 0, count))
        rows = []
        for row in items(data, struct.unpack_from('<I', data)[0], 4):
            pos, pc = 2, None
            for reg in items(row, word(row), 2):
                if reg[0] == self.registers['PC']:
                    pc = word(reg, 1)
                pos += len(reg) + 1
            if pc is None:
                raise ValueError('missing PC in VICE history')
            clock = struct.unpack_from('<Q', row, pos)[0]
            rows.append((clock, pc))
        return rows


class Program:
    def __init__(self, prg, labels, source_map, base):
        raw = prg.read_bytes()
        if len(raw) < 3 or word(raw) + len(raw) - 2 > 65536:
            raise ValueError('expected a non-empty 16-bit CBM PRG')
        self.load, self.body = word(raw), raw[2:]
        self.symbols, self.lines = {}, {}
        self.positions = {}
        self.names = {}
        for line in labels.read_text(encoding='utf-8').splitlines():
            if not line.strip() or line.startswith(';'):
                continue
            al, address, name = line.split(None, 2)
            if al != 'al':
                raise ValueError('expected --vice-labels')
            name = name.lstrip('.').replace(':', '.')
            addr = int(address, 16)
            self.symbols[name] = addr
            self.names.setdefault(addr, name)
        files = {}
        sources = {}
        for row in source_map.read_text(encoding='utf-8').splitlines():
            if not row or row.startswith(';'):
                continue
            if row.startswith('F '):
                _, idx, path = row.split(' ', 2)
                files[idx] = path
                try:
                    sources[idx] = (base / path).read_text(encoding='utf-8', errors='replace').splitlines()
                except OSError:
                    sources[idx] = []
                continue
            address, offset, length, point, *callers = row.split()
            pc = int(address, 16)
            idx, line = point.split(':')
            number = int(line)
            self.positions[pc] = ((base / files[idx]).resolve(), number)
            if pc > 65535 or int(offset, 16) > 65535:
                raise ValueError('VICE debugger requires a 16-bit source map')
            location = '%s:%d' % (files[idx], number)
            chain = []
            for caller in callers:
                file_id, num = caller[1:].split(':')
                chain.append('%s:%s' % (files[file_id], num))
            text = sources[idx][number-1].strip() if 0 < number <= len(sources[idx]) else ''
            description = location + '  ' + text
            if chain:
                description += '  <- ' + ' <- '.join(chain)
            for i in range(min(int(length), 65536)):
                self.lines[(pc+i) & 65535] = (location, description)
        self.ordered = sorted(self.names)

    def resolve(self, symbol):
        name = symbol.lstrip('.').replace(':', '.')
        if re.fullmatch(r'\$[a-fA-F0-9]{1,4}', name):
            return int(name[1:], 16)
        if name in self.symbols:
            return self.symbols[name]
        matches = [a for k, a in self.symbols.items() if k.casefold() == name.casefold()]
        if len(matches) != 1:
            raise ValueError('unknown or ambiguous symbol: ' + symbol)
        return matches[0]

    def source(self, pc):
        return self.lines.get(pc, (None, '<unmapped>'))

    def profile(self, rows):
        totals = {}
        blocks = {}
        lines = {}
        if not rows:
            raise ValueError('no CPU history samples')
        for i, (clock, pc) in enumerate(rows):
            if not 0 <= pc <= 65535 or clock < 0:
                raise ValueError('invalid trace record')
            stat = totals.setdefault(pc, [0, 0, 0])
            stat[0] += 1
            if i + 1 < len(rows):
                delta = rows[i+1][0] - clock
                if delta < 0:
                    raise ValueError('CPU clocks out of order or reset')
                stat[1] += delta
                stat[2] += 1
        print('PC     hits  cycles  timed  nearest label  source')
        for pc, (hits, cycles, timed) in sorted(totals.items(), key=lambda pair: (-pair[1][1], pair[0])):
            index = bisect_right(self.ordered, pc) - 1
            name = self.names[self.ordered[index]] if index >= 0 and pc in self.lines else '-'
            for group, key in ((blocks, name), (lines, self.source(pc)[0] or '<unmapped>')):
                stat = group.setdefault(key, [0, 0, 0])
                stat[0] += hits
                stat[1] += cycles
                stat[2] += timed
            print('$%04x %5d %7s %6d  %-12s  %s' %
                  (pc, hits, cycles if timed else '?', timed, name, self.source(pc)[1]))
        for title, group in (('source line', lines), ('nearest label', blocks)):
            print(' hits  cycles  timed  ' + title)
            for key, (hits, cycles, timed) in sorted(group.items(), key=lambda pair: -pair[1][1]):
                print('%5d %7s %6d  %s' % (hits, cycles if timed else '?', timed, key))
        print('%d instructions, %d measured cycles. Last instruction has no end clock.' %
              (len(rows), sum(s[1] for s in totals.values())))


def build(args):
    path = args.source.resolve()
    if path.suffix.lower() == '.prg':
        return Program(path, args.labels or path.with_suffix('.lbl'),
                       args.map or path.with_suffix('.map'), Path.cwd())
    # Windows Python can drive Windows VICE while assembling inside the
    # same WSL distribution as this checkout. Keep map paths relative.
    unc = re.match(r'^\\\\(?:wsl\.localhost|wsl\$)\\([^\\]+)\\(.+)', str(path.parent), re.I)
    if os.name == 'nt' and unc and not args.asm:
        root = re.match(r'^\\\\(?:wsl\.localhost|wsl\$)\\([^\\]+)\\(.+)', str(ROOT), re.I)
        if not root or root[1] != unc[1]:
            raise ValueError('use --asm or put the project in the same WSL distribution')
        command = ['wsl.exe', '-d', unc[1], '--cd', '/' + unc[2].replace('\\', '/'),
                   '--exec', '/' + root[2].replace('\\', '/') + '/65tass']
    else:
        command = [args.asm or str(ROOT / ('65tass.exe' if os.name == 'nt' else '65tass'))]
    with tempfile.TemporaryDirectory(dir=path.parent, prefix='.vice65-') as tmp:
        stem = Path(tmp).name + '/program'
        flags = ['-q', '--cbm-prg', '--vice-labels', '-l', stem + '.lbl',
                 '--source-map=' + stem + '.map', '-o', stem + '.prg', '--' + args.cpu]
        if args.ascii:
            flags.append('-a')
        for folder in args.include:
            flags.extend(['-I', folder])
        flags += ['-D' + val for val in args.define]
        # WSL also forwards stdin. Keep the editor's protocol stream private.
        subprocess.run(command + flags + ['--', path.name], cwd=path.parent, check=True, timeout=60,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        return Program(*(Path(tmp) / ('program.' + ext) for ext in ('prg', 'lbl', 'map')), path.parent)


@contextmanager
def connection(args):
    host, port = '127.0.0.1', args.port
    process = None
    try:
        if args.launch:
            with socket.socket() as reserved:
                reserved.bind((host, 0))
                port = reserved.getsockname()[1]
            vice = shutil.which(args.launch)
            if not vice:
                raise ValueError('VICE executable not found: ' + args.launch)
            process = subprocess.Popen([vice, '-default', '-console', '+sound', '+saveres',
                                        '-binarymonitor', '-binarymonitoraddress',
                                        'ip4://%s:%d' % (host, port)], stdin=subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        start = time.monotonic()
        while True:
            if process and process.poll() is not None:
                raise RuntimeError('VICE failed to start, check ROMs and binary monitor support')
            try:
                sock = socket.create_connection((host, port), timeout=args.timeout)
                break
            except OSError:
                if not process or time.monotonic() - start > args.timeout:
                    raise
                time.sleep(0.1)
        with sock:
            yield Monitor(sock)
    finally:
        if process and process.poll() is None:
            process.terminate()
            process.wait(timeout=5)


class Session:
    def __init__(self, args, monitor, program):
        self.args, self.vice, self.program = args, monitor, program
        self.breakpoints = {}

    def show(self):
        values = self.vice.regs()
        pc = values['PC']
        print(' '.join('%s=$%0*x' % (k, 4 if k == 'PC' else 2, v) for k, v in values.items()))
        print(self.program.source(pc)[1])
        return self.program.source(pc)[0]

    def execute(self, command):
        op, _, arg = command.strip().partition(' ')
        arg = arg.strip()
        if op in ('quit', 'q'):
            return False
        if op == 'reload':
            program = build(self.args)
            pc = program.resolve(arg) if arg else None
            addrs = {k: program.resolve(k) for k in self.breakpoints}
            self.vice.load(program.load, program.body, pc)
            self.program = program
            for name, addr in addrs.items():
                self.vice.delete(self.breakpoints.pop(name))
                self.breakpoints[name] = self.vice.breakpoint(addr)
            print('Loaded %d bytes at $%04x' % (len(program.body), program.load))
            self.show()
        elif op == 'break':
            addr = self.program.resolve(arg)
            if arg not in self.breakpoints:
                self.breakpoints[arg] = self.vice.breakpoint(addr)
            print('Breakpoint %d at $%04x (%s)' % (self.breakpoints[arg], addr, arg))
        elif op == 'delete':
            if arg not in self.breakpoints:
                raise ValueError('no such breakpoint: ' + arg)
            self.vice.delete(self.breakpoints[arg])
            del self.breakpoints[arg]
        elif op == 'regs':
            self.show()
        elif op in ('line', 'step', 'next'):
            first = self.program.source(self.vice.regs()['PC'])[0] if op == 'line' else None
            for _ in range(256):
                self.vice.request(0x71, struct.pack('<BH', op == 'next', 1), wait=True)
                if not first or self.program.source(self.vice.regs()['PC'])[0] != first:
                    break
            else:
                print('Stopped after 256 instructions on the same line.')
            self.show()
        elif op == 'continue':
            self.vice.request(0xaa, wait=True)
            self.show()
        elif op == 'profile':
            rows = self.vice.history(int(arg or '32'))
            if self.args.save_trace:
                self.args.save_trace.write_text(''.join('%d %04x\n' % row for row in rows), encoding='ascii')
            self.program.profile(rows)
        elif op in ('help', '?'):
            print(HELP)
        elif op:
            raise ValueError('unknown command: ' + op)
        return True


def main():
    p = argparse.ArgumentParser(description=__doc__, epilog=HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('source', type=Path, help='assembly source or existing CBM .prg with .lbl and .map')
    p.add_argument('--asm', help='assembler executable')
    p.add_argument('--cpu', default='m65xx', choices=['m65xx', 'm6502'])
    p.add_argument('-a', '--ascii', action='store_true', help='assemble in ASCII/Unicode mode')
    p.add_argument('-I', dest='include', action='append', default=[])
    p.add_argument('-D', dest='define', action='append', default=[])
    p.add_argument('--labels', type=Path, help='--vice-labels file for an existing PRG')
    p.add_argument('--map', type=Path, help='--source-map file for an existing PRG')
    p.add_argument('--launch', metavar='X64SC', help='start a separate headless VICE instance')
    p.add_argument('--dap', action='store_true', help='serve editor debug requests on stdio')
    p.add_argument('--port', type=int, default=6502, help='local binary monitor port (default 6502)')
    p.add_argument('--timeout', type=float, default=10)
    p.add_argument('--trace', type=Path, help='profile a saved clock/PC trace offline')
    p.add_argument('--save-trace', type=Path, help='save samples from the profile command')
    p.add_argument('-c', '--command', action='append', help='repeat to run commands in sequence')
    args = p.parse_args()
    if args.dap and (args.command or args.trace):
        p.error('--dap cannot be combined with -c or --trace')
    if args.asm and os.path.dirname(args.asm):
        args.asm = os.path.abspath(args.asm)
    program = build(args)
    if args.trace:
        rows = [line.split() for line in args.trace.read_text(encoding='ascii').splitlines() if line.strip()]
        program.profile([(int(c), int(pc, 16)) for c, pc in rows])
        return
    with connection(args) as vice:
        if args.dap:
            sys.path.insert(0, str(ROOT / 'tools'))
            from dap65 import Adapter
            Adapter(vice, program, bool(args.launch)).serve()
            return
        session = Session(args, vice, program)
        try:
            if args.command:
                for cmd in args.command:
                    if not session.execute(cmd):
                        break
            else:
                print(HELP)
                while True:
                    try:
                        if not session.execute(input('vice65> ')):
                            break
                    except (ValueError, subprocess.CalledProcessError) as e:
                        print(e, file=sys.stderr)
                    except EOFError:
                        break
        finally:
            if not args.launch:
                for number in session.breakpoints.values():
                    vice.delete(number)


if __name__ == '__main__':
    try:
        main()
    except (OSError, RuntimeError, ValueError, IndexError, KeyError, struct.error, subprocess.SubprocessError) as exc:
        sys.exit('vice65: ' + str(exc))
