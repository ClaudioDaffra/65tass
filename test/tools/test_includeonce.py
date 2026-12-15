#!/usr/bin/env python3
"""Fase 6. Identita' dei file, scope e compatibilita' con le altre direttive."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ASM = Path(__file__).resolve().parents[2] / '65tass'


class IncludeOnceTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix='65tass once ')
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)

    def source(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        return path

    def assemble(self, text, *args, error=None, warning=None, sources=None):
        self.source('main.asm', '*=$1000\n' + text)
        result = subprocess.run([str(ASM), '-b', '-o', 'out.bin',
                                 'main.asm', *args], cwd=self.root,
                                capture_output=True, text=True, timeout=10)
        output = self.root / 'out.bin'
        if error is not None:
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn(error, result.stderr)
            self.assertFalse(output.exists())
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        if sources is not None:
            self.assertEqual(result.stdout.count('Assembling file:'), sources, result.stdout)
        if warning is None:
            self.assertEqual(result.stderr, '')
        else:
            self.assertIn(warning, result.stderr)
            self.assertEqual(result.stderr.count('warning:'), 1)
        return output.read_bytes()

    def test_aliases(self):
        path = self.source('lib/a.inc', ' .byte $42\n')
        (self.root / 'link.inc').symlink_to(path)
        os.link(path, self.root / 'hard.inc')
        data = self.assemble(' .includeonce "lib/a.inc"\n'
                             ' .includeonce "lib/../lib/a.inc"\n'
                             ' .includeonce "link.inc"\n'
                             ' .includeonce "hard.inc"\n'
                             f' .includeonce "{path}"\n', warning='[-Wportable]', sources=2)
        self.assertEqual(data, b'\x42')

    def test_search_and_dependencies(self):
        self.source('lib/a.inc', ' .byte 1\n')
        self.source('local/a.inc', ' .byte 2\n')
        self.source('local/child.inc', ' .includeonce "a.inc"\n')
        data = self.assemble(' .includeonce "a.inc"\n .includeonce "lib/a.inc"\n'
                             ' .include "local/child.inc"\n', '-I', 'lib', '-M', 'deps')
        self.assertEqual(data, b'\x01\x02')
        deps = (self.root / 'deps').read_text().split()
        for name in ('lib/a.inc', 'local/a.inc', 'local/child.inc'):
            self.assertEqual(deps.count(name), 1)

    def test_ordinary_includes(self):
        self.source('a.inc', ' .byte 1\n')
        self.source('b.inc', ' .byte 2\n')
        data = self.assemble(' .include "a.inc"\n .includeonce "./a.inc"\n'
                             ' .include "a.inc"\n .binclude "b.inc"\n'
                             ' .includeonce "b.inc"\n .binclude "b.inc"\n'
                             ' .include "b.inc"\n')
        self.assertEqual(data, bytes([1, 1, 2, 2, 2]))

    def test_binary_is_not_source(self):
        self.source('a.inc', ' .byte 7\n')
        data = self.assemble(' .binary "a.inc", 0, 1\n .includeonce "a.inc"\n'
                             ' .includeonce "./a.inc"\n .binary "a.inc", 1, 1\n')
        self.assertEqual(data, b' \x07.')

    def test_explicit_copy_after_skipped_alias(self):
        self.source('a.inc', ' .byte $23\n')
        data = self.assemble(' .includeonce "a.inc"\n .includeonce "./a.inc"\n'
                             ' .include "./a.inc"\n .includeonce "./a.inc"\n')
        self.assertEqual(data, b'##')

    def test_multiple_inputs(self):
        self.source('a.inc', ' .byte 1\n')
        self.source('next.asm', ' .includeonce "a.inc"\n .byte 2\n')
        data = self.assemble(' .includeonce "a.inc"\n', 'next.asm')
        self.assertEqual(data, b'\x01\x02')

    def test_labels_and_passes(self):
        self.source('a.inc', ' .word endaddr\n')
        data = self.assemble(' .if false\n .includeonce "missing.inc"\n .endif\n'
                             'first .INCLUDEONCE "a.inc"\n'
                             'again .includeonce "a.inc"\n'
                             'endaddr .byte size(first), size(again)\n')
        self.assertEqual(data, bytes([2, 16, 2, 0]))

    def test_scope_is_not_recreated(self):
        self.source('a.inc', 'value = 42\n')
        self.assemble('lib .block\n .includeonce "a.inc"\n .bend\n'
                      ' .includeonce "a.inc"\n .byte value\n', error='not defined')

    def test_plain_recursion_is_an_error(self):
        self.source('a.inc', ' .include "a.inc"\n')
        self.assemble(' .includeonce "a.inc"\n', error='file recursion')


if __name__ == '__main__':
    unittest.main()
