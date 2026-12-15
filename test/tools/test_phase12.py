#!/usr/bin/env python3
"""Exercise the integrated profiler through the Linux or Windows CLI."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
ASM = Path(os.environ.get('ASM', ROOT / ('65tass.exe' if os.name == 'nt' else '65tass'))).resolve()
EX = ROOT / 'examples' / 'profile12'
VICE = ROOT / 'examples' / 'vice9'


class Profile(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='tass profile ')
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)

    def invoke(self, *args, error=None):
        p = subprocess.run([ASM, *args], cwd=self.d, capture_output=True, timeout=20)
        if error is not None:
            self.assertEqual(p.returncode, 1, (p.stdout, p.stderr))
            self.assertIn(error.encode(), p.stderr)
        else:
            self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout.decode('utf-8', 'replace').replace('\r\n', '\n')

    def src(self, code, *args, **kw):
        (self.d / 'main.asm').write_text('* = $1000\n' + code + '\n', encoding='ascii')
        return self.invoke('--profile', *args, 'main.asm', **kw)

    def raw(self, data, *args, **kw):
        (self.d / 'test.prg').write_bytes(bytes.fromhex(data))
        return self.invoke('--profile-prg', *args, 'test.prg', **kw)

    def test_trace(self):
        trace = [(int(t), int(pc, 16)) for t, pc in
                 (line.split() for line in (VICE / 'loop.trace').read_text().splitlines())]
        out = self.invoke('--profile', '--profile-start=start', '--profile-stop=done', VICE / 'main.asm')
        self.assertIn('Instructions=7  Cycles=16 ', out)
        for pc in set(addr for _, addr in trace[:-1]):
            costs = [trace[i+1][0] - t for i, (t, addr) in enumerate(trace[:-1]) if addr == pc]
            self.assertRegex(out, rf'(?m)^\s*{len(costs)}\s+{sum(costs)}\s+\S+%  \${pc:04x} ')
        self.assertIn('loop.inc:2', out)
        self.assertFalse((self.d / 'a.out').exists())

    def test_costs_and_prg(self):
        asm = EX / 'functions.asm'
        self.invoke('-q', '-o', 'normal.prg', asm)
        direct = self.invoke('--profile', '--source-map=p.map', '--vice-labels', '-l', 'p.lbl',
                             '-o', 'p.prg', asm)
        self.assertEqual((self.d / 'p.prg').read_bytes(), (self.d / 'normal.prg').read_bytes())
        self.assertIn('Cycles=4201 ', direct)
        self.assertRegex(direct, r'JSR\s+\$1009\s+100\s+1700\s+40.47%\s+3100\s+73.79%\s+31.0\s+31\s+0\s+update')
        self.assertRegex(direct, r'JSR\s+\$100f\s+100\s+1400\s+33.33%\s+1400\s+33.33%')
        self.assertEqual(self.invoke('--profile-prg', '--profile-start=START', '--profile-labels=p.lbl',
                                    '--profile-map=p.map', 'p.prg'), direct)

    def test_top_and_report(self):
        args = ['--profile', '--profile-report=output file.txt', '--profile-top=1', '--incremental',
                EX / 'functions.asm']
        for _ in range(2):
            self.assertEqual(self.invoke(*args), '')
            report = self.d / 'output file.txt'
            text = report.read_text(encoding='utf-8')
            self.assertIn('Cycles=4201 ', text)
            self.assertNotIn('\nJSR ', text)
            self.assertEqual(len(text.split('Source lines\n')[1].splitlines()), 2)
            report.unlink()

    def test_budgets_and_entry(self):
        self.assertIn('Cycles=9  Budget=10', self.src('loop jmp loop', '--profile-cycles=10'))
        self.assertIn('Cycles=0 ', self.src('stop nop', '--profile-stop=stop'))
        self.assertIn('Cycles=6 ', self.src(' nop\n rts', '--profile-start=$1001'))
        self.assertIn('Cycles=2 ', self.src(' nop\n rts', '--profile-stop=0x1001'))
        self.assertIn('Cycles=6 ', self.src(' rti'))
        self.assertIn('Start=$080d', self.raw('01 08 0b 08 0a 00 9e 32 30 36 31 00 00 00 60'))
        out = self.src(' jsr work\n brk\nwork jmp work', '--profile-cycles=12')
        self.assertRegex(out, r'JSR\s+\$1004\s+1\s+6\s+50.00%.*\s1\s+work')

    def test_recursion_and_scope(self):
        out = self.src(' ldx #3\n jsr sub\n brk\nsub .proc\n dex\n beq done\n jsr sub\ndone rts\n .pend')
        self.assertIn('Cycles=51 ', out)
        self.assertRegex(out, r'JSR\s+\$1006\s+3\s+43\s+84.31%\s+43\s+84.31%')
        self.assertIn('sub.done', out)

    def test_aggregate_line(self):
        out = self.src(' .byte $ea,$ea,$ea\n rts')
        self.assertRegex(out, r'(?m)^\s*3\s+6\s+50.00%\s+main.asm:2$')

    def test_crossings(self):
        out = self.src(' ldx #1\n lda $10ff,x\n sta $10ff,x\n rts')
        self.assertIn('Cycles=18 ', out)
        self.assertIn('$1002 page crossings cost 1 cycles', out)
        self.assertNotIn('$1005 page crossings', out)
        out = self.src('*=$10fd\n bne next\n nop\nnext rts')
        self.assertIn('Cycles=10 ', out)
        self.assertIn('$10fd page crossings cost 1 cycles', out)

    def test_cpu(self):
        out = self.src(' sed\n clc\n lda #$79\n adc #$21\n sbc #$01\n cld\n rts')
        self.assertIn('A=$99', out)
        out = self.src(' lda #$34\n sta $ff\n lda #$12\n sta $00\n ldy #1\n lda #$42\n sta ($ff),y\n lda $1235\n rts')
        self.assertIn('A=$42', out)
        out = self.src(' lda #$ff\n pha\n lda #0\n pla\n asl a\n ror a\n rts')
        self.assertIn('A=$ff', out)
        out = self.src(' jmp ($11ff)\nend rts\n*=$1100\n .byte >end\n*=$11ff\n .byte <end,0')
        self.assertIn('Cycles=11 ', out)

    def test_undocumented(self):
        for byte in '02 12 22 32 42 52 62 72 92 b2 d2 f2'.split():
            out = self.raw('00 10 ea ' + byte, error='JAM/KIL')
            self.assertIn('Cycles=2 ', out)
        for byte in '6b 8b 93 9b 9c 9e 9f ab bb'.split():
            self.raw('00 10 ' + byte, error='unsupported opcode')
        self.assertIn('A=$03 X=$03', self.raw('00 10 a9 03 85 10 a7 10 60'))
        self.assertIn('Cycles=13 ', self.raw('00 10 44 00 3c 00 00 60'))

    def test_bad_input(self):
        for data, error in [('', 'load address'), ('00 10', 'empty'), ('ff ff ea 60', 'oversized'),
                            ('00 10 4c', 'truncated'), ('00 10 20 d2 ff', 'outside image'),
                            ('00 10 20 04 10 00 48 60', 'unbalanced RTS')]:
            self.raw(data, error=error)
        for option in ['--profile-top=0', '--profile-start=abc', '--profile-stop=65536',
                       '--profile-raster=other', '--profile-vector=0', '--profile-frames=-1',
                       '--profile-cycles=0', '--profile-cycles=18446744073709551616']:
            self.src(' rts', option, error='profile')
        self.src(' nop', '--m65816', error='NMOS')
        self.src(' .cpu "65c02"\n nop', error='NMOS')
        self.invoke('--profile-start=0', 'main.asm', error='specify')
        self.invoke('--profile', '--profile-prg', 'main.asm', error='choose')
        self.raw('00 10 60', '--profile-map=test.prg', error='invalid')
        self.raw('00 10 60', '--profile-labels=missing', error='cannot open')

    def test_output_conflicts(self):
        self.src(' rts', '--profile-report=./main.asm', error='conflicts')
        self.src(' rts', '--profile-report=main.asm', error='conflicts')
        self.assertIn('rts', (self.d / 'main.asm').read_text())
        self.src(' rts', '-o', '-', error='conflicts')
        self.src(' rts', '--source-map=p.map', '--profile-report=p.map', error='conflicts')
        self.raw('00 10 60', '--profile-report=test.prg', error='conflicts')
        self.assertEqual((self.d / 'test.prg').read_bytes(), bytes.fromhex('00 10 60'))
        self.src(' rts', '--profile-report=absent/output.txt', error='cannot open')

    def test_weighted_hints(self):
        report = self.invoke('--profile', '--opt-report=opt.txt', EX / 'functions.asm')
        self.assertIn('estimate: 9 x 100 = 900 cycles', report)
        self.assertNotIn('constant was intended', report)
        code = (EX / 'functions.asm').read_text().replace('jsr draw\n        rts', 'jmp draw')
        self.assertIn('Cycles=3301 ', self.src(code))

    def test_raster(self):
        for model, frame in [('pal', 19656), ('ntsc', 17095)]:
            out = self.invoke('--profile', '--profile-raster='+model, '--profile-frames=3', EX / 'raster.asm')
            self.assertIn('Budget='+str(3*frame), out)
            self.assertIn('IRQs=3 nested=0 doubles=0 cycles=75', out)
            self.assertRegex(out, r'IRQ\s+\$\w+\s+3\s+75\s+.*25.0\s+25\s+0\s+raster')
            self.assertIn('entry_cycles=21', out)
            self.assertIn('SP=$ff', out)
        code = (EX / 'raster.asm').read_text().replace('$fffe', '$0314').replace('$ffff', '$0315')
        self.src(code, '--profile-frames=1', error='missing IRQ vector')
        out = self.src(code, '--profile-frames=1', '--profile-vector=$0314')
        self.assertIn('IRQs=1 nested=0 doubles=0 cycles=25', out)

    def test_double_irq(self):
        out = self.invoke('--profile', '--profile-frames=2', EX / 'double_irq.asm')
        self.assertIn('IRQs=4 nested=2 doubles=2 cycles=262 (0.67%)', out)
        self.assertIn('Double raster 50+51: pairs=2 cycles=262 (0.67%) avg=131.0 peak=131', out)
        self.assertRegex(out, r'IRQ\s+\$\w+\s+2\s+110\s+0.28%\s+134\s+0.34%.*second')
        self.assertRegex(out, r'IRQ\s+\$\w+\s+2\s+128\s+0.33%\s+128\s+0.33%.*first')
        self.assertIn('SP=$ff', out)
        self.assertEqual(out.count('stack-restore'), 2)
        main = re.search(r'MAIN\s+\$\w+\s+1\s+(\d+)', out)
        self.assertEqual(int(main[1])+262, int(re.search(r'Cycles=(\d+)', out)[1]))

    def test_irq_reenters_active_function(self):
        code = (EX / 'raster.asm').read_text()
        code = code.replace('idle    jmp idle', 'idle    jsr worker\n        jmp idle')
        code = code.replace('inc $d020', 'jsr worker')
        code += '\nworker  lda $d012\n        cmp #100\n        bne worker\n        rts\n'
        out = self.src(code, '--profile-frames=1')
        worker = next(row.split() for row in out.splitlines() if row.endswith('  worker') and row.startswith('JSR'))
        self.assertEqual(worker[3], worker[5])  # self = inclusive, including calls inside IRQs
        # 7 entry + 6 ASL + 6 JSR + (4 LDA + 2 CMP + 2 BNE + 6 RTS) + 6 RTI.
        self.assertIn('IRQs=1 nested=0 doubles=0 cycles=39', out)

    def test_raster_high_bit_and_partial_irq(self):
        code = (EX / 'raster.asm').read_text().replace('lda #0', 'lda #$80').replace('lda #100', 'lda #44')
        out = self.src(code, '--profile-frames=1')
        self.assertRegex(out, r'(?m)^\s*300\s+1\s+0\s+25\s+')
        out = self.src(code, '--profile-raster=pal', '--profile-cycles=18910')
        self.assertIn('IRQs=1 nested=0 doubles=0 cycles=7', out)
        self.assertRegex(out, r'partial\s+raster')

    def test_long_raster(self):
        out = self.invoke('--profile', '--profile-frames=200', '--profile-top=3', EX / 'double_irq.asm')
        # With the three-cycle wait loop, two 131-cycle pairs and one
        # 128-cycle pair repeat. All events count beyond the timeline cap.
        cycles = 66 * (131 + 131 + 128) + 2 * 131
        self.assertIn(f'IRQs=400 nested=200 doubles=200 cycles={cycles}', out)
        self.assertIn(f'pairs=200 cycles={cycles}', out)
        self.assertEqual(out.count('stack-restore'), 64)
        out = self.invoke('--profile', '--profile-frames=200', '--profile-cycles=100', EX / 'double_irq.asm')
        self.assertIn('Budget=100', out)
        self.assertIn('IRQs=0', out)


if __name__ == '__main__':
    unittest.main()
