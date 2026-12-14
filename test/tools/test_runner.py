#!/usr/bin/env python3
"""Prove del runner su una copia temporanea, con il vero assemblatore."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


TEST = Path(__file__).resolve().parents[1]


class RunnerTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix='65tass runner ')
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.src = self.root / 'src/layout/gap.asm'
        self.expected = self.root / 'expected/layout'
        self.src.parent.mkdir(parents=True)
        self.expected.mkdir(parents=True)
        shutil.copy(TEST / 'run_tests.sh', self.root)
        shutil.copytree(TEST / 'tools', self.root / 'tools')
        shutil.copy(TEST / 'src/layout/gap.asm', self.src)
        for ref in (TEST / 'expected/layout').glob('gap.*'):
            shutil.copy(ref, self.expected)

    def assemble(self, status, *options):
        # Con --asm il listing non si confronta: un cambio di indirizzo
        # a parita' di byte deve essere rilevato dalla sola mappa.
        cmd = ['bash', 'run_tests.sh', '--asm', str(TEST.parent / '65tass'),
               *options, 'layout/gap']
        result = subprocess.run(cmd, cwd=self.root, env=dict(os.environ, TMPDIR=str(self.root)),
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.assertEqual(result.returncode, status, result.stdout)
        return result.stdout

    def test_bytes(self):
        self.assemble(0)
        binary = self.expected / 'gap.bin'
        binary.write_bytes(binary.read_bytes()[:-1] + b'\x00')
        self.assertIn('[bin diverso]', self.assemble(1))

    def test_size(self):
        layout = self.expected / 'gap.layout'
        layout.write_text(layout.read_text().replace('size 9', 'size 8'))
        self.assertIn('+size 9', self.assemble(1))

    def test_address(self):
        self.src.write_text(self.src.read_text().replace('$100', '$200'))
        output = self.assemble(1)
        self.assertIn('+data $2000-$2001', output)
        self.assertNotIn('[bin diverso]', output)

    def test_update(self):
        # Una codifica in contrasto con ;@ non deve diventare l'atteso.
        binary = self.expected / 'gap.bin'
        before = binary.read_bytes()
        self.src.write_text(self.src.read_text().replace('#$2a', '#$2b'))
        self.assertIn('[opcode diversi dalle annotazioni]', self.assemble(1, '--update'))
        self.assertEqual(binary.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
