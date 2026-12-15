#!/usr/bin/env python3
"""Fase 8. Prove reali con 65tass, file temporanei e GNU Make su Linux."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
ASM = ROOT / '65tass'


class IncrementalTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix='65tass incremental ')
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.write('main.asm', '*=$1000\n .byte 1\n')
        self.bin = self.root / 'demo.bin'
        self.dep = self.root / 'demo.d'

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        return path

    def invoke(self, *args, status=0, stdin=None, exe=ASM):
        result = subprocess.run([str(exe), *args], cwd=self.root, input=stdin,
                                capture_output=True, timeout=15)
        self.assertEqual(result.returncode, status, result.stderr)
        return result.stdout

    def build(self, *flags, hit=False, status=0, exe=ASM):
        out = self.invoke('--incremental', '-b', '-M', 'demo.d', '-o', 'demo.bin',
                          *flags, 'main.asm', status=status, exe=exe)
        self.assertEqual(b'Up to date:' in out, hit, out)
        if status == 0:
            self.assertEqual(b'Passes:' in out, not hit, out)
            return self.bin.read_bytes()

    def test_default_and_quiet(self):
        args = ['--incremental', '-q', '-o', 'demo.bin', 'main.asm']
        self.assertEqual(self.invoke(*args), b'')
        dep = self.root / 'demo.bin.d'
        self.assertIn('demo.bin: main.asm', dep.read_text())
        self.assertEqual(self.bin.read_bytes(), b'\x00\x10\x01')
        # A rewrite, even of identical content, would change ctime.
        before = [p.stat().st_ctime_ns for p in (dep, self.bin)]
        self.assertEqual(self.invoke(*args), b'')
        self.assertEqual(before, [p.stat().st_ctime_ns for p in (dep, self.bin)])

    def test_nested_and_binary(self):
        self.write('main.asm', '*=$1000\n .includeonce "lib/a.inc"\n .includeonce "./lib/a.inc"\n')
        self.write('lib/a.inc', ' .include "b.inc"\n .binary "data.bin"\n')
        inc = self.write('lib/b.inc', ' .byte 2\n')
        data = self.write('lib/data.bin', 'AB')
        self.assertEqual(self.build(), b'\x02AB')
        self.write('unused.inc', ' .byte 0\n')
        self.build(hit=True)
        original = inc.stat()
        inc.write_text(' .byte 3\n')
        os.utime(inc, ns=(original.st_atime_ns, original.st_mtime_ns))
        self.assertEqual(self.build(), b'\x03AB')
        data.write_bytes(b'CD')
        self.assertEqual(self.build(), b'\x03CD')
        self.build(hit=True)
        data.unlink()
        self.build(status=1)
        self.build(status=1)
        data.write_bytes(b'EF')
        self.assertEqual(self.build(), b'\x03EF')

    def test_search_priority(self):
        self.write('main.asm', '*=$1000\n .include "x.inc"\n')
        self.write('lib/x.inc', ' .byte 1\n')
        flags = ['-I', 'first', '-I', 'lib']
        self.assertEqual(self.build(*flags), b'\x01')
        self.build(*flags, hit=True)
        self.write('first/x.inc', ' .byte 2\n')
        self.assertEqual(self.build(*flags), b'\x02')
        near = self.write('x.inc', ' .byte 3\n')
        self.assertEqual(self.build(*flags), b'\x03')
        near.unlink()
        self.assertEqual(self.build(*flags), b'\x02')

    def test_flags_response_and_executable(self):
        self.write('main.asm', '*=$1000\n .byte level\n')
        self.assertEqual(self.build('-Dlevel=1'), b'\x01')
        self.build('-Dlevel=1', hit=True)
        self.assertEqual(self.build('-Dlevel=2'), b'\x02')
        self.build('--m4510', '-Dlevel=2')
        self.write('flags.rsp', '-Dlevel=3\n')
        self.assertEqual(self.build('@flags.rsp'), b'\x03')
        self.build('@flags.rsp', hit=True)
        self.write('flags.rsp', '-Dlevel=4\n')
        self.assertEqual(self.build('@flags.rsp'), b'\x04')
        other = self.root / '65tass'
        shutil.copy(ASM, other)
        self.build('@flags.rsp', exe=other)
        self.build('@flags.rsp', hit=True, exe=other)

    def test_all_artifacts(self):
        args = ['-L', 'demo.lst', '-l', 'demo.lbl', '--map=demo.map',
                '--source-map=lines.map', '--source-map-vice=lines.vice',
                '--opt-report=report.txt', '--error-json=errors.json', '-E', 'errors.txt']
        self.build(*args)
        self.build(*args, hit=True)
        for name in ('demo.bin', 'demo.lst', 'demo.lbl', 'demo.map', 'lines.map',
                     'lines.vice', 'report.txt', 'errors.json', 'errors.txt'):
            with self.subTest(name=name):
                path = self.root / name
                path.unlink()
                self.build(*args)
                self.assertTrue(path.is_file())
                self.build(*args, hit=True)
        self.bin.write_bytes(b'\xff')
        self.assertEqual(self.build(*args), b'\x01')

    def test_corrupt_or_missing_rule(self):
        self.build()
        for text in ('', 'demo.bin: main.asm\n', self.dep.read_text()[:-5],
                     self.dep.read_text().replace('demo.bin:', 'other.bin:'),
                     self.dep.read_text() + '# extra\n'):
            self.dep.write_text(text)
            self.build()
            self.build(hit=True)
        self.dep.unlink()
        self.build()

    def test_failed_assembly(self):
        self.build()
        self.write('main.asm', ' .error "not ready"\n')
        self.build(status=1)
        self.build(status=1)
        self.write('main.asm', '*=$1000\n .byte 7\n')
        self.assertEqual(self.build(), b'\x07')
        self.build(hit=True)
        self.bin.unlink()
        self.bin.mkdir()
        self.build(status=1)
        self.assertNotIn('# complete ', self.dep.read_text())
        self.bin.rmdir()
        self.assertEqual(self.build(), b'\x07')

    def test_non_reusable_streams(self):
        for byte in (1, 2):
            self.invoke('--incremental', '-b', '-o', 'demo.bin', '-',
                        stdin=('*=$1000\n .byte %d\n' % byte).encode())
            self.assertEqual(self.bin.read_bytes(), bytes([byte]))
            out = self.invoke('--incremental', '-b', '-o', '-', 'main.asm')
            self.assertEqual(out, b'\x01')
            self.invoke('--incremental', '-b', '--output-append=log.bin', 'main.asm')
        self.assertEqual((self.root / 'log.bin').read_bytes(), b'\x01\x01')
        self.assertFalse((self.root / 'demo.bin.d').exists())

    def test_multiple_inputs_and_outputs(self):
        self.write('second.asm', '*=$1001\n .byte 2\n')
        args = ['--incremental', '-b', '-o', 'demo.bin', '-o', 'copy.bin', 'main.asm', 'second.asm']
        self.invoke(*args)
        self.assertIn(b'Up to date:', self.invoke(*args))
        self.write('second.asm', '*=$1001\n .byte 3\n')
        self.assertIn(b'Passes:', self.invoke(*args))
        self.assertEqual(self.bin.read_bytes(), b'\x01\x03')
        copy = self.root / 'copy.bin'
        copy.unlink()
        self.assertIn(b'Passes:', self.invoke(*args))
        self.assertEqual(copy.read_bytes(), self.bin.read_bytes())

    def test_make_escaping_and_phony(self):
        name = 'lib with space/long #file$ for wrapping the dependency line.inc'
        other = 'lib with space/another long file to force a continuation line.inc'
        self.write(name, ' .byte $23\n')
        self.write(other, '; second dependency\n')
        self.write('main.asm', f'*=$1000\n .include "{name}"\n .include "{other}"\n')
        self.assertEqual(self.build('--make-phony'), b'#')
        self.build('--make-phony', hit=True)
        rule = self.dep.read_text()
        self.assertIn('\\\n', rule)
        self.assertIn(r'\#file$$', rule)
        subprocess.run(['make', '-f', 'demo.d', '-q', 'demo.bin'], cwd=self.root, check=True)

    def test_normal_mode_and_automatic_name_collision(self):
        self.build('--no-incremental')
        self.assertEqual(self.dep.read_text(), 'demo.bin: main.asm\n')
        self.build('--no-incremental')
        other = self.write('demo.bin.d', 'unrelated\n')
        self.invoke('--incremental', '-o', 'demo.bin', 'main.asm')
        self.assertEqual(other.read_text(), 'unrelated\n')

    def test_independent_programs(self):
        project = self.root / 'example'
        shutil.copytree(ROOT / 'examples/incremental', project,
                        ignore=shutil.ignore_patterns('build'))

        def make():
            return subprocess.run(['make', 'TASS=' + str(ASM)], cwd=project, check=True,
                                  capture_output=True, text=True, timeout=15).stdout

        self.assertEqual(make().count('Output file:'), 2)
        self.assertEqual(make().count('Up to date:'), 2)
        (project / 'screen.inc').write_text('border = 2\n')
        log = make()
        self.assertIn('Up to date:        build/sound.prg', log)
        self.assertIn('Output file:       build/screen.prg', log)
        self.assertEqual((project / 'build/screen.prg').read_bytes()[3], 2)
        (project / 'common.inc').write_text('base = $2000\n')
        self.assertEqual(make().count('Output file:'), 2)
        for name in ('screen', 'sound'):
            self.assertEqual((project / 'build' / (name + '.prg')).read_bytes()[:2], b'\x00\x20')

    def test_help(self):
        help_text = self.invoke('--help')
        for alias in ('-h', '-?'):
            self.assertEqual(self.invoke(alias), help_text)
        for phase in range(13):
            self.assertIn(('\n  %d  ' % phase).encode(), help_text)
        for word in (b'.cycles', b'.endcycles', b'--error-json', b'--source-map',
                     b'make -f makefileLinuxGCC test', b'--check-c64', b'--check-c65',
                     b'.includeonce', b'--opt-report', b'--incremental', b'--no-incremental',
                     b'tools/vice65.py', b'tools/lsp65.py', b'.bigword', b'.dbmirror', b'--auto-color-diag',
                     b'<<v >>v', b'pf40', b'--profile-prg', b'--profile-frames'):
            self.assertIn(word, help_text)
        self.assertIn(b'--incremental', self.invoke('--usage'))


if __name__ == '__main__':
    unittest.main()
