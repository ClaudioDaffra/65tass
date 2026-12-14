#!/usr/bin/env python3
"""Fase 5. Tabelle di riferimento e controlli indipendenti sugli output."""
from pathlib import Path
import subprocess
import tempfile
import unittest


ASM = Path(__file__).resolve().parents[2] / '65tass'


class MemoryTest(unittest.TestCase):
    def assemble(self, source, *options, status=0):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work)
            (path / 'a.asm').write_text(source)
            result = subprocess.run([str(ASM), '-q', *options, '-b', '--map=-',
                                     '-o', 'a.bin', 'a.asm'], cwd=work,
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, status, result.stderr)
            self.assertEqual((path / 'a.bin').exists(), status == 0)
            data = (path / 'a.bin').read_bytes() if status == 0 else None
            return result.stdout, result.stderr, data

    def test_banking(self):
        # C64 senza cartuccia, righe 24-31 della tabella PLA.
        source = '*=$a000\n nop\n*=$d000\n .byte 1\n*=$e000\n rts\n'
        original, warnings, binary = self.assemble(source)
        self.assertNotIn('Physical', original)
        self.assertEqual(warnings, '')
        for port, visible in enumerate(('', 'C', 'CK', 'BCK', '', 'I', 'IK', 'BIK'), 0x30):
            with self.subTest(port=port):
                table, warnings, data = self.assemble(source, '--check-c64=%02x' % port)
                self.assertEqual(binary, data)
                self.assertEqual(warnings.count('[-Wmemory]'), len(visible))
                for key, name in zip('BCIK', ('BASIC ROM', 'character ROM', 'I/O', 'KERNAL ROM')):
                    self.assertEqual(name in warnings, key in visible)
                    self.assertEqual(name in table, key in visible)

    def test_mapper(self):
        # C65 System Specification 2.3.4. Un bit per volta e offset
        # diversi nei due gruppi. Gli 8 bit bassi rimangono invariati.
        addresses = [0x12ab + 0x2000 * i for i in range(8)]
        source = ''.join('*=$%04x\n .byte 7\n' % addr for addr in addresses)
        for i in range(8):
            mask = 0x10 << (i % 4)
            regs = '34,%02x,56,%02x' % (1 + (mask if i < 4 else 0),
                                        15 + (mask if i >= 4 else 0))
            table, _, data = self.assemble(source, '--m4510', '--check-c65=' + regs)
            expected = addresses.copy()
            expected[i] = (addresses[i] + (0x13400 if i < 4 else 0xf5600)) % 0x100000
            rows = [line.split() for line in table.splitlines() if line.startswith('data ')]
            self.assertEqual([int(row[3][1:], 16) for row in rows], expected)
            self.assertEqual([int(row[2][1:], 16) for row in rows], addresses)
            self.assertEqual(data, b'\x07' + (bytes(8191) + b'\x07') * 7)

    def test_only_selected_section(self):
        source = ('*=$2000\n .dsection good\n*=$d000\n .dsection bad\n'
                  ' .section good\n nop\n .send good\n .section bad\n rts\n .send bad\n')
        table, warnings, binary = self.assemble(source, '--check-c64', '--output-section=good')
        self.assertEqual(binary, b'\xea')
        self.assertEqual(warnings, '')
        self.assertNotIn('$d000', table)

    def test_overlap_inside_code(self):
        source = '*=$8000\n .rept 4096\n nop\n .endrept\n*=$8800\n .fill 8,$55\n'
        _, warnings, _ = self.assemble(source, '--check-c64')
        self.assertEqual(warnings.count('[-Wmemory]'), 1)
        self.assertIn('data overlaps code at output $8800-$8807', warnings)
        self.assertIn('a.asm:3:2: note:', warnings)

    def test_logical_alias(self):
        source = '*=$3000\n .byte 1\n*=$4000\n .logical $3000\n nop\n .endlogical\n'
        _, warnings, _ = self.assemble(source, '--check-c64')
        self.assertEqual(warnings.count('[-Wmemory]'), 1)
        self.assertIn('physical $3000 (output $4000 and $3000)', warnings)

    def test_switches(self):
        source = '*=$d000\n nop\n'
        for opt in ('--check-c64=', '--check-c64=100', '--check-c65=01,02,03',
                    '--check-c65=00,00,xx,00', '--check-c65=00,00,00,00,01'):
            _, errors, _ = self.assemble(source, opt, status=1)
            self.assertIn('fatal error', errors)
        _, errors, _ = self.assemble(source, '--check-c64', '-Werror', status=1)
        self.assertIn('[-Wmemory]', errors)
        for opt in ('-w', '-Wno-memory', '--no-check-memory'):
            table, warnings, _ = self.assemble(source, '--check-c64', opt)
            self.assertEqual(warnings, '')
            self.assertEqual('Physical' in table, opt != '--no-check-memory')


if __name__ == '__main__':
    unittest.main()
