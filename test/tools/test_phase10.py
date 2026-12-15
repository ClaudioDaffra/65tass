#!/usr/bin/env python3
"""Phase 10. Run natively or set ASM to the Windows executable."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
ASM = Path(os.environ.get('ASM', ROOT / ('65tass.exe' if os.name == 'nt' else '65tass'))).resolve()
CPUS = '65xx 6502 65c02 r65c02 w65c02 65ce02 65el02 65dtv02 65816 4510 45gs02 none'.split()
MIRROR = ' .dbmirror $00,$7e,$1000,$1fff\n'


class Formats(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix='tass formats ')
        self.addCleanup(work.cleanup)
        self.base = Path(work.name)

    def assemble(self, source, *opts, success=True):
        (self.base / 'main.asm').write_text(source, encoding='ascii')
        result = subprocess.run([ASM, '-q', '-b', '--error-json=diag.json', '-o', 'data.bin',
                                 *opts, 'main.asm'], cwd=self.base, capture_output=True, timeout=20)
        self.assertEqual(result.returncode == 0, success, result.stderr)
        self.diag = json.loads((self.base / 'diag.json').read_bytes())
        self.assertEqual(self.diag['errors'] == 0, success)
        return (self.base / 'data.bin').read_bytes() if success else result.stderr

    def test_examples(self):
        for name, expected in [('bigendian', '1234 abcd 123456 12345678 fffe fffffd fffffffc 3412'),
                               ('mirror', 'af34127e ad3412 af34127e af00207e af34127e')]:
            source = (ROOT / 'examples/formats10' / (name + '.asm')).read_text()
            self.assertEqual(self.assemble(source), bytes.fromhex(expected))

    def test_all_cpus(self):
        for cpu in CPUS:
            with self.subTest(cpu=cpu):
                data = self.assemble(' .bigword $1234\n .word $1234\n .biglong $123456\n'
                                     ' .bigdword $12345678\n .bigsint -2\n .biglint -3\n .bigdint -4\n',
                                     '--m' + cpu)
                self.assertEqual(data, bytes.fromhex('1234 3412 123456 12345678 fffe fffffd fffffffc'))

    def test_boundaries_and_indexing(self):
        for name, width in [('word', 2), ('long', 3), ('dword', 4),
                            ('sint', 2), ('lint', 3), ('dint', 4)]:
            signed = name.endswith('int')
            limit = 1 << (8 * width - int(signed))
            values = [-limit if signed else 0, -2 if signed else 258, limit - 1]
            with self.subTest(name=name):
                source = ('table .big%s [%d, (%d, %d)]\n' % (name, *values)
                          + ' .cerror len(table) != 3\n .cerror size(table) != %d\n' % (3 * width)
                          + ' .%s table[0], table[1], table[-1]\n' % name
                          + ' .big%s table[::-1]\n' % name)
                expected = b''.join(v.to_bytes(width, order, signed=signed)
                                    for order, seq in [('big', values), ('little', values), ('big', values[::-1])]
                                    for v in seq)
                self.assertEqual(self.assemble(source), expected)

    def test_overflows(self):
        for name, value in [('bigword', 65536), ('biglong', 16777216), ('bigdword', 4294967296),
                            ('bigsint', -32769), ('biglint', 8388608), ('bigdint', -2147483649)]:
            with self.subTest(name=name):
                self.assemble(' .%s %d\n' % (name, value), success=False)
                self.assertEqual(self.diag['diagnostics'][0]['line'], 1)
        self.assertIn(b'.bigsint', self.assemble(' .bigword -1\n', success=False))

    def test_forward_gap_eor_and_map(self):
        data = self.assemble('*=$1000\n .bigword target, ?, $abcd\ntarget .byte 1\n'
                             ' .eor $55\n .biglong $102030\n', '--source-map=data.map')
        self.assertEqual(data, bytes.fromhex('1006 0000 abcd 01 457565'))
        self.assertIn('1006 1006 1 1:3', (self.base / 'data.map').read_text())

    def test_large_table(self):
        values = list(range(3000))
        self.assertEqual(self.assemble(' .bigdword range(3000)\n'),
                         b''.join(v.to_bytes(4, 'big') for v in values))

    def test_mirror_scope_and_symmetry(self):
        data = self.assemble(' lda $7e1000\n' + MIRROR + ' lda $7e1000\n lda $7e1fff\n'
                             ' lda $7e0fff\n lda $7e2000\n lda $7f1000\n'
                             ' .databank $7e\n lda $1000\n .databank ?\n lda $1000\n'
                             ' .databank $00\n .dbmirror ?\n lda $7e1000\n', '--m65816')
        self.assertEqual(data, bytes.fromhex('af00107e ad0010 adff1f afff0f7e af00207e af00107f'
                                             ' ad0010 af001000 af00107e'))

    def test_mirror_address_modes(self):
        data = self.assemble(MIRROR + ' lda @w $7e1234\n lda @l $7e1234\n lda $7e1234,x\n'
                             ' .long $7e1234\n .al\n lda $7e1fff\n lda $7e1ffe\n'
                             ' .xs\n ldx $7e1fff\n .cpu "65816"\n lda $7e1234\n', '--m65816')
        self.assertEqual(data, bytes.fromhex('ad3412 af34127e bf34127e 34127e afff1f7e adfe1f aeff1f af34127e'))
        self.assemble(MIRROR + ' .xl\n ldx $7e1fff\n', '--m65816', success=False)
        self.assemble(MIRROR + ' jsr $7e1234\n', '--m65816', success=False)

    def test_invalid_mirror(self):
        for args in ('1,1,0,10', '1,2,20,10', '1,2', '$100,2,0,1', '1,2,0,$10000', '-1,2,0,1'):
            self.assemble(' .dbmirror ' + args + '\n', '--m65816', success=False)
        self.assertIn(b'65816', self.assemble(MIRROR, success=False))

    def test_diagnostic_color(self):
        for options, color in [(('--color-diag',), True), (('--color-diag', '--no-color-diag'), False),
                               (('--color-diag', '--auto-color-diag'), False)]:
            err = self.assemble(' .error "message"\n', *options, success=False)
            self.assertEqual(b'\x1b[' in err, color)
            self.assertNotIn('\x1b', self.diag['diagnostics'][0]['message'])


if __name__ == '__main__':
    unittest.main()
