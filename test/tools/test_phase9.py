#!/usr/bin/env python3
"""Phase 9. Real 65tass, a binary monitor fixture and LSP over stdio."""
from contextlib import redirect_stdout
from io import BytesIO, StringIO
import json
from pathlib import Path
import runpy
import shutil
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[2]
VICE = ROOT / 'tools/vice65.py'
LSP = ROOT / 'tools/lsp65.py'
vice = SimpleNamespace(**runpy.run_path(str(VICE)))
dap = SimpleNamespace(**runpy.run_path(str(ROOT / 'tools/dap65.py')))


class Project(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix='65tass phase 9 ')
        self.addCleanup(work.cleanup)
        self.base = Path(work.name)
        shutil.copytree(ROOT / 'examples/vice9', self.base / 'src')
        self.main = self.base / 'src/main.asm'
        self.loop = self.base / 'src/loop.inc'
        self.args = SimpleNamespace(source=self.main, asm=None, cpu='m65xx', ascii=False, include=[], define=[])


class Debugger(Project):
    def test_map_and_prg(self):
        program = vice.build(self.args)
        self.assertEqual(program.load, 0x1000)
        self.assertEqual(program.body, bytes.fromhex('a2 03 ca d0 fd ea 4c 06 10'))
        self.assertEqual(program.resolve('.LOOP'), 0x1002)
        self.assertEqual(program.resolve('$1005'), program.resolve('done'))
        self.assertIn('loop.inc:2  bne loop  <- main.asm:4', program.source(0x1003)[1])
        self.assertIsNone(program.source(0x2000)[0])
        self.assertFalse(list(self.main.parent.glob('.vice65-*')))

    def test_profile(self):
        output = subprocess.check_output([sys.executable, '-I', VICE, self.main,
                                          '--trace', self.main.with_name('loop.trace')], text=True)
        self.assertRegex(output, r'\$1003\s+3\s+8\s+3\s+loop\s+loop.inc:2')
        self.assertRegex(output, r'\$1005\s+1\s+\?\s+0')
        self.assertRegex(output, r'6\s+14\s+6\s+loop\n')
        self.assertIn('8 instructions, 16 measured cycles', output)

    def test_bad_trace_and_prg(self):
        program = vice.build(self.args)
        for records in ([], [(1, 0x10000)], [(2, 0x1000), (1, 0x1001)]):
            with self.assertRaises(ValueError):
                program.profile(records)
        prg = self.base / 'invalid.prg'
        prg.write_bytes(b'\xff\xff\xea\xea')
        with self.assertRaises(ValueError):
            vice.Program(prg, None, None, self.base)

    def test_reload_moves_breakpoints(self):
        monitor = Mock()
        monitor.breakpoint.side_effect = [11, 12]
        monitor.regs.return_value = {'PC': 0x1100}
        session = vice.Session(self.args, monitor, vice.build(self.args))
        with redirect_stdout(StringIO()):
            session.execute('break done')
            self.main.write_text(self.main.read_text().replace('$1000', '$1100'))
            session.execute('reload start')
            monitor.load.assert_called_once_with(0x1100, session.program.body, 0x1100)
            monitor.delete.assert_called_once_with(11)
            monitor.breakpoint.assert_called_with(0x1105)
            self.main.write_text(self.main.read_text().replace('done    nop', 'other   nop'))
            with self.assertRaisesRegex(ValueError, 'done'):
                session.execute('reload start')
            self.assertEqual(session.breakpoints, {'done': 12})
            self.assertEqual(monitor.load.call_count, 1)

    def test_editor_breakpoint_and_registers(self):
        monitor = Mock()
        monitor.breakpoint.return_value = 22
        monitor.regs.return_value = {'PC': 0x1002, 'X': 3}
        adapter = dap.Adapter(monitor, vice.build(self.args), True)
        adapter.handle('initialize', {'linesStartAt1': False})
        adapter.handle('launch', {'entry': 'start'})
        args = {'source': {'path': str(self.main)}, 'breakpoints': [{'line': 0}, {'line': 4}]}
        points = adapter.handle('setBreakpoints', args)['breakpoints']
        self.assertEqual([b['verified'] for b in points], [False, True])
        monitor.breakpoint.assert_called_once_with(0x1005)
        frame = adapter.handle('stackTrace', {})['stackFrames'][0]
        self.assertEqual(frame['source']['path'], str(self.loop))
        self.assertEqual(frame['line'], 0)
        self.assertEqual(adapter.handle('variables', {})['variables'][0]['value'], '$1002')
        adapter.handle('setBreakpoints', dict(args, breakpoints=[]))
        monitor.delete.assert_called_once_with(22)

    def test_binary_monitor(self):
        def packet(kind, rid, data=b''):
            return struct.pack('<BBIBBI', 2, 2, len(data), kind, 0, rid) + data

        reg = struct.pack('<HBBH', 1, 3, 5, 0x1002)
        row = reg + struct.pack('<Q', 12345678901) + b'\x01\xca'
        events = (packet(0x62, 0xffffffff, b'\0\0') +
                  packet(0x83, 1, b'\x01\x00\x05\x05\x10\x02PC') +
                  packet(0x31, 2, reg) + packet(0x71, 3) +
                  packet(0x63, 0xffffffff) + packet(0x62, 0xffffffff, b'\x02\x10') +
                  packet(0x86, 4, struct.pack('<IB', 1, len(row)) + row) +
                  packet(0x61, 0xffffffff, b'\x03\x10'))
        sock = Mock()
        stream = BytesIO(events)
        sock.recv.side_effect = lambda n: stream.read(min(n, 3))
        monitor = vice.Monitor(sock)
        self.assertEqual(monitor.regs()['PC'], 0x1002)
        monitor.request(0x71, b'\0\1\0', wait=True)
        self.assertEqual(monitor.history(1), [(12345678901, 0x1002)])
        with self.assertRaisesRegex(RuntimeError, 'JAM'):
            monitor.regs()


def frame(obj):
    data = json.dumps(dict(obj, jsonrpc='2.0'), ensure_ascii=False).encode()
    return b'Content-Length: %d\r\n\r\n' % len(data) + data


def opened(path, text=None):
    return dict(method='textDocument/didOpen', params={'textDocument': {
        'uri': path.as_uri(), 'languageId': '65tass', 'version': 1,
        'text': path.read_text() if text is None else text}})


class LanguageServer(Project):
    def conversation(self, *messages, flags=()):
        requests = [dict(method='initialize', id=0, params={'rootUri': self.base.as_uri()}),
                    dict(method='initialized', params={}), *messages,
                    dict(method='shutdown', id=99), dict(method='exit')]
        process = subprocess.run([sys.executable, '-I', LSP, '--main', self.main, *flags],
                                 input=b''.join(map(frame, requests)), capture_output=True,
                                 timeout=25, check=True)
        self.assertEqual(process.stderr, b'')
        stream = BytesIO(process.stdout)
        responses, diagnostics = {}, []
        while True:
            header = stream.readline()
            if not header:
                break
            self.assertEqual(stream.readline(), b'\r\n')
            message = json.loads(stream.read(int(header.split(b':')[1])))
            self.assertEqual(message['jsonrpc'], '2.0')
            if 'id' in message:
                responses[message['id']] = message['result']
            else:
                self.assertEqual(message['method'], 'textDocument/publishDiagnostics')
                diagnostics.append(message['params'])
        self.assertIn('definitionProvider', responses[0]['capabilities'])
        self.assertIsNone(responses[99])
        return responses, diagnostics

    def test_navigation(self):
        self.main.write_text(self.main.read_text() + '        jmp loop ; loop\n        .text "loop"\n')
        params = dict(textDocument={'uri': self.main.as_uri()}, position={'line': 6, 'character': 13})
        results, diagnostics = self.conversation(opened(self.main),
            dict(method='textDocument/definition', id=1, params=params),
            dict(method='textDocument/references', id=2, params=dict(params, context={'includeDeclaration': False})),
            dict(method='textDocument/completion', id=3, params=params),
            dict(method='textDocument/documentSymbol', id=4, params=params),
            dict(method='workspace/symbol', id=5, params={'query': 'loo'}))
        self.assertEqual(diagnostics, [])
        self.assertEqual(results[1][0]['uri'], self.loop.as_uri())
        self.assertEqual(results[1][0]['range']['start'], {'line': 0, 'character': 0})
        self.assertEqual(len(results[2]), 2)
        self.assertTrue({'loop', 'lda', '.includeonce'} <= {s['label'] for s in results[3]})
        self.assertEqual({s['name'] for s in results[4]}, {'start', 'done', 'idle'})
        self.assertEqual([s['name'] for s in results[5]], ['loop'])

    def test_edit_include_and_clear(self):
        old = self.loop.read_text()
        doc = {'uri': self.loop.as_uri(), 'version': 2}
        _, events = self.conversation(opened(self.main), opened(self.loop),
            dict(method='textDocument/didChange', params={'textDocument': doc,
                 'contentChanges': [{'text': old.replace('bne loop', 'bne missing')}]}),
            dict(method='textDocument/didClose', params={'textDocument': doc}))
        self.assertEqual(self.loop.read_text(), old)
        self.assertEqual(len(events), 2)
        self.assertEqual(events[0]['uri'], self.loop.as_uri())
        diag = events[0]['diagnostics'][0]
        self.assertIn('missing', diag['message'])
        self.assertEqual(diag['range']['start'], {'line': 1, 'character': 12})
        self.assertEqual(diag['relatedInformation'][0]['location']['uri'], self.main.as_uri())
        self.assertEqual(events[1], {'uri': self.loop.as_uri(), 'diagnostics': []})

    def test_utf16_and_save(self):
        source = '        .warn "😀", missing'
        _, events = self.conversation(opened(self.main, source),
            dict(method='textDocument/didSave', params={'textDocument': {'uri': self.main.as_uri()},
                 'text': self.main.read_text()}))
        error = next(d for d in events[0]['diagnostics'] if 'missing' in d['message'] and d['severity'] == 1)
        self.assertEqual(error['range']['start']['character'], source.index('missing') + 1)
        self.assertEqual(events[-1]['diagnostics'], [])

    def test_warning(self):
        _, events = self.conversation(opened(self.main, '        .warn "warning test"'))
        self.assertEqual(events[0]['diagnostics'][0]['severity'], 2)

    def test_raw_columns(self):
        source = '        .warn "😀", missing'
        _, events = self.conversation(opened(self.main, source), flags=['--raw'])
        self.assertEqual(events[0]['diagnostics'][0]['range']['start']['character'], source.index('missing') + 1)

    def test_assembler_failure(self):
        _, events = self.conversation(opened(self.main), flags=['--asm', str(self.base / 'missing')])
        self.assertEqual(events[0]['diagnostics'][0]['source'], 'lsp65')


if __name__ == '__main__':
    unittest.main()
