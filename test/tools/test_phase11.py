#!/usr/bin/env python3
"""Assemble phase 11 examples and check bytes, precedence and diagnostics."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
ASM = Path(os.environ.get('ASM', ROOT / ('65tass.exe' if os.name == 'nt' else '65tass'))).resolve()
CPUS = '65xx 6502 65c02 r65c02 w65c02 65ce02 65el02 65dtv02 65816 4510 45gs02 none'.split()


class ByteSelectors(unittest.TestCase):
    def assemble(self, source, *options, success=True, no_output=False):
        with tempfile.TemporaryDirectory(prefix='tass byte selectors ') as tmp:
            path = Path(tmp)
            (path / 'test.asm').write_text(source, encoding='ascii')
            output = ['--no-output'] if no_output else ['-b', '-o', 'test.bin']
            result = subprocess.run([ASM, '-q', '--error-json=diag.json', *options,
                                     *output, 'test.asm'], cwd=tmp, capture_output=True, timeout=15)
            self.assertEqual(result.returncode == 0, success, result.stderr)
            self.diag = json.loads((path / 'diag.json').read_bytes())
            self.assertEqual(self.diag['errors'] == 0, success, result.stderr)
            if not no_output and success:
                return (path / 'test.bin').read_bytes()

    def test_examples(self):
        for name, expected in [('loadq', 'a911 a222 a033 a344 42428520 60 11223344'),
                               ('mbf', '811eb851 811eb851eb 811eb851eb')]:
            text = (ROOT / 'examples/bytes11' / (name + '.asm')).read_text()
            self.assertEqual(self.assemble(text), bytes.fromhex(expected))
            self.assertEqual(self.diag['warnings'], 0)

    def test_cpu_modes(self):
        for cpu in CPUS:
            with self.subTest(cpu=cpu):
                source = 'value=$44332211\n .byte <value, >value, <<value, >>value, `value\n'
                self.assertEqual(self.assemble(source, '--m' + cpu), bytes.fromhex('1122334433'))
                self.assertEqual(self.diag['warnings'], 0)

    def test_signed_and_wide_integers(self):
        values = (0, 1, -1, 65536, -65537, 16777216, -16777217, 2147483648,
                  -2147483648, 4294967295, 4294967296, (1 << 80) + 0x87654321)
        source = ''.join(' .byte <%d, >%d, <<%d, >>%d\n' % ((v,) * 4) for v in values)
        self.assertEqual(self.assemble(source), b''.join((v & 0xffffffff).to_bytes(4, 'little') for v in values))

    def test_bits_bytes_and_strings(self):
        data = self.assemble(' .byte >>$abcdef0123, >>~$12345678, <<~$12345678\n'
                             ' .byte >>x"0102030405", <<x"0102030405", >>x"010203", >>x""\n'
                             ' .byte >>~x"01020304", >>~x"010203", >>"ABCD", << "ABCD"\n'
                             ' .byte >>true, >>false, >>?, <<?, $ff\n')
        self.assertEqual(data, bytes.fromhex('cd ed cb 04 03 00 00 fb ff 44 43 00 00 00 00 ff'))

    def test_float_and_mbf(self):
        data = self.assemble(' .byte >>16777216.0, >>-1.0, <<65536.0\n'
                             'val = -1.5pf32\n .byte <val, >val, <<val, >>val\n'
                             ' .text -1.5pf40, 0.0pf40\n .byte >>1.24PF40, <<1.24PF32\n')
        self.assertEqual(data, bytes.fromhex('01 ff 01 81c00000 81c0000000 0000000000 51 b8'))
        self.assemble(' .text 1.0pf40bad\n', success=False)

    def test_shift_and_assignment(self):
        data = self.assemble('v=$44332211\n .dword v >> 8, 1 << 24\n'
                             'n := 2\nn <<= 20\nn >>= 8\n .word n\n'
                             ' .byte >>v << 4, (>>v) >> 2, <<v >> 8, 1 << >>$02000000\n')
        # Byte 3 of $44332211 << 4 ($443322110) is $43.
        self.assertEqual(data, bytes.fromhex('22334400 00000001 0020 43 11 44 04'))
        self.assertEqual(self.diag['warnings'], 0)

    def test_word_operators_and_parentheses(self):
        data = self.assemble('v=$44332211\n .word <>v, >`v, ><v\n'
                             ' .byte <(<v), >(>v), >(>`v), >>(`v), <<v, >>v\n')
        self.assertEqual(data, bytes.fromhex('1122 2233 2211 11 00 33 00 33 44'))
        self.assertEqual(self.diag['warnings'], 0)

    def test_compatibility_warning(self):
        source = 'v=$44332211\n lda #>>`v\n'
        self.assertEqual(self.assemble(source), b'\xa9\x00')
        self.assertEqual(self.diag['warnings'], 1)
        diag = self.diag['diagnostics'][0]
        self.assertEqual((diag['name'], diag['line'], diag['column']), ('-Wpriority', 2, 7))
        self.assertIn('<<', diag['message'])
        self.assemble(source, '-Werror=priority', success=False)
        self.assertEqual(self.diag['diagnostics'][0]['severity'], 'error')
        self.assertEqual(self.assemble(source, '-Wno-priority'), b'\xa9\x00')
        self.assertEqual(self.diag['warnings'], 0)
        self.assemble(' .byte <<>$44332211, >><$44332211\n')
        self.assertEqual(self.diag['warnings'], 2)

    def test_labels_and_physical_offsets(self):
        for cpu in ('4510', '45gs02'):
            self.assemble('*=$8001000\nhere nop\n .cerror (<here) != 0 || (>here) != $10\n'
                          ' .cerror (<<here) != 0 || (>>here) != 0\n'
                          ' .cerror (>>$8123456) != 8\n', '--m' + cpu, '--flat', no_output=True)
        data = self.assemble('*=$001000\n .byte <<later, >>later\n .logical $ab1234\n'
                             'later nop\n .here\n', '--m65816')
        self.assertEqual(data, bytes.fromhex('ab 00 ea'))

    def test_immediates(self):
        self.assertEqual(self.assemble('imm = #$44332211\n lda >>imm\n lda <<imm\n'),
                         bytes.fromhex('a944 a933'))
        data = self.assemble(' lda #>>$ff123456\n ldx #<<$12345678\n lda #>>-1\n')
        self.assertEqual(data, bytes.fromhex('a9ff a234 a9ff'))
        self.assemble(' lda #(>>$ff123456)+1\n', success=False)
        self.assertIn('8 bit', self.diag['diagnostics'][0]['message'])

    def test_sequences_and_carry(self):
        data = self.assemble(' .byte <<[$12345678,$abcdef00], >>[$12345678,$abcdef00]\n'
                             ' .byte >>$ffffff+1, <<$ffff+1, >>$100000000\n'
                             ' .bigdword $44332211\n .byte >>$44332211\n')
        self.assertEqual(data, bytes.fromhex('34 cd 12 ab 01 01 00 44332211 44'))


if __name__ == '__main__':
    unittest.main()
