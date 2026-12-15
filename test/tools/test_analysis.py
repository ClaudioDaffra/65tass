#!/usr/bin/env python3
"""Fase 7. Confronti binari e prove del report. Nessun byte 65xx viene eseguito."""
from pathlib import Path
import json
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
ASM = ROOT / '65tass'
EXAMPLES = ROOT / 'test/src/analysis'


class AnalysisTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix='65tass analysis ')
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)

    def assemble(self, source, *args, status=0):
        (self.root / 'a.asm').write_text(source)
        binary = self.root / 'a.bin'
        if binary.exists():
            binary.unlink()
        r = subprocess.run([str(ASM), '-q', '-b', '-o', 'a.bin', *args, 'a.asm'],
                           cwd=self.root, capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, status, r.stderr)
        self.assertEqual(binary.exists(), status == 0)
        return r.stdout, r.stderr, binary.read_bytes() if binary.exists() else None

    def test_savings(self):
        src = (EXAMPLES / 'savings.asm').read_text()
        report, err, data = self.assemble(src, '--opt-report=-')
        self.assertEqual(err, '')
        self.assertEqual(data, bytes.fromhex('18 18 a9 2a a2 2a a5 0c 20 34 12 60'))
        self.assertIn('a.asm:5  $1001  18  clc', report)
        self.assertIn("consider 'tax' instead | 1 | 0", report)
        self.assertIn('JSR and this RTS with JMP if stack use permits | 1 | 9', report)
        self.assertIn('Estimated savings: 3 bytes, 11 cycles', report)
        self.assertEqual(report.count('| optimize |'), 3)
        self.assertEqual(report.count('| immediate |'), 1)

    def test_immediate_is_conditional(self):
        report, err, _ = self.assemble(' lda 12\n lda #12\n lda address(12)\n',
                                       '--opt-report=-', '-Wimmediate')
        self.assertEqual(err.count('[-Wimmediate]'), 1)
        self.assertEqual(report.count('| immediate |'), 1)
        self.assertIn('changes the memory read) | 0 | 1', report)
        self.assertIn('Estimated savings: 0 bytes, 0 cycles', report)

    def test_convergence_and_output(self):
        (self.root / 'lib.inc').write_text(' clc\n clc\n')
        src = '*=$1000\n jsr later\n .includeonce "lib.inc"\nlater rts\n'
        a = self.assemble(src)[2]
        report, _, b = self.assemble(src, '--opt-report=-')
        out, _, c = self.assemble(src, '--opt-report=report.txt', '-L', 'a.lst',
                                  '--source-map=src.map', '-M', 'deps')
        self.assertEqual(a, b)
        self.assertEqual(b, c)
        self.assertEqual(out, '')
        self.assertEqual(report, (self.root / 'report.txt').read_text())
        self.assertIn('report.txt', (self.root / 'deps').read_text())
        self.assertEqual(report.count('lib.inc:2'), 1)

    def test_virtual_and_cancel(self):
        src = ' .virtual $1000\n clc\n clc\n sta $20\n .endvirtual\n nop\n'
        out, err, _ = self.assemble(src, '--opt-report=-', '-Wregister-use')
        self.assertEqual(err, '')
        self.assertNotIn('| optimize |', out)
        self.assemble(src, '--opt-report=off.txt', '--no-opt-report')
        self.assertFalse((self.root / 'off.txt').exists())

    def test_registers(self):
        for read, write, reg in [(' sta $20', ' lda #0', 'A'), (' lda $1234,x', ' ldx #0', 'X'),
                                 (' ldx $1234,y', ' ldy #0', 'Y'), (' tza', ' ldz #0', 'Z')]:
            with self.subTest(read=read):
                args = ['--m4510', '-Wregister-use']
                self.assertIn('register ' + reg, self.assemble(read + '\n', *args)[1])
                self.assertEqual(self.assemble(write + '\n' + read + '\n', *args)[1], '')

    def test_addresses(self):
        for bad, good in [(' lda ($ff),y', ' lda ($fe),y'), (' jsr *+2', ' jsr *+3')]:
            self.assertIn('[-Wsuspicious-address]', self.assemble(bad + '\n', '-Wsuspicious-address')[1])
            self.assertEqual('', self.assemble(good + '\n', '-Wsuspicious-address')[1])

    def test_models(self):
        for cpu in ('--m4510', '--m45gs02'):
            self.assertIn('MAP without', self.assemble(' map\n', cpu, '-Wcpu-model')[1])
            self.assertEqual(self.assemble(' map\n eom\n', cpu, '-Wcpu-model')[1], '')
            self.assertIn('register Z', self.assemble(' stz $10\n', cpu, '-Wcpu-model')[1])
            self.assertEqual(self.assemble(' ldz #0\n stz $10\n', cpu, '-Wcpu-model')[1], '')
        self.assertEqual(self.assemble(' stz $10\n', '--m65c02', '-Wcpu-model', '-Wregister-use')[1], '')
        self.assertEqual(self.assemble(' cop #1\n', '--m65816', '-Wcpu-model')[1], '')

    def test_nmos(self):
        args = ['--m6502', '-Wregister-use', '-Wimmediate', '-Wcpu-model', '--opt-report=-']
        report, err, _ = self.assemble(' lax $12\n tax\n sax $14\n jam\n', *args)
        self.assertIn('NMOS JAM (KIL)', err)
        self.assertNotIn('[-Wregister-use]', err)
        self.assertNotIn('[-Wimmediate]', err)
        self.assertIn('Estimated savings: 1 byte, 2 cycles', report)
        self.assertIn('jam | cpu-model |', report)
        self.assertNotIn('jam | optimize |', report)
        for op in ('slo', 'sre', 'rla', 'rra', 'dcp', 'isb', 'sax'):
            with self.subTest(op=op):
                self.assertIn('register A', self.assemble(' ' + op + ' $12\n', *args)[1])
                self.assertEqual(self.assemble(' lax $13\n ' + op + ' $12\n', *args)[1], '')

    def test_uncertain_nmos(self):
        src = (' ane #1\n lxa #1\n sha ($12),y\n tas $1000,y\n shy $1000,x\n'
               ' shx $1000,y\n sha $1000,y\n las $1000,y\n arr #1\n')
        report, err, _ = self.assemble(src, '--m6502', '--opt-report=-', '-Wcpu-model')
        self.assertEqual(err.count('[-Wcpu-model]'), 9)
        self.assertEqual(report.count('| ? | ?'), 9)
        self.assertNotIn('| optimize |', report)
        self.assertIn('Estimated savings: 0 bytes, 0 cycles', report)

    def test_memory_effects(self):
        src = ' lda #$ff\n rla $20\n lda #0\n slo $20\n lda #0\n sre $20\n'
        report, err, _ = self.assemble(src, '--m6502', '--opt-report=-', '-Woptimize')
        self.assertNotIn('LDA can produce', report)
        self.assertNotIn("changeable to 'lda'", err)
        report = self.assemble(' clc\n rol $1234\n', '--opt-report=-')[0]
        self.assertIn("consider 'asl' instead with the same operand | 0 | 0", report)

    def test_diagnostics(self):
        for flag, src in [('register-use', ' sta $20\n'), ('suspicious-address', ' jmp *+2\n'),
                          ('cpu-model', ' jam\n')]:
            with self.subTest(flag=flag):
                self.assemble(src, '--m6502', '-Werror=' + flag, '--error-json=a.json', status=1)
                result = json.loads((self.root / 'a.json').read_text())
                self.assertEqual(result['errors'], 1)
                self.assertEqual(result['diagnostics'][0]['name'], '-W' + flag)
                self.assertEqual(self.assemble(src, '--m6502', '-W' + flag, '-Wno-' + flag)[1], '')

    def test_independent_cycle_accounting(self):
        source = '*=$1000\n .cycles 1\n clc\n clc\n .endcycles\n'
        self.assemble(source, '--list-cycles', '-L', 'old.lst')
        self.assemble(source, '--list-cycles', '-L', 'new.lst', '--opt-report=out.txt')
        old, new = [(self.root / name).read_text().split(';Offset', 1)[1]
                    for name in ('old.lst', 'new.lst')]
        self.assertEqual(old, new)
        self.assertIn('Estimated savings: 1 byte, 2 cycles', (self.root / 'out.txt').read_text())

    def test_prefix_is_not_eom(self):
        source = ' map\n lda [$12],z\n rts\n'
        report, err, _ = self.assemble(source, '--m45gs02', '--opt-report=-', '-Wcpu-model')
        self.assertIn('MAP without', err)
        self.assertNotIn('| optimize |', report)

    def test_write_failure(self):
        _, err, _ = self.assemble(' nop\n', '--opt-report=missing/report.txt', status=1)
        self.assertIn("can't write optimization report", err)


if __name__ == '__main__':
    unittest.main()
