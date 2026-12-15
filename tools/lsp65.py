#!/usr/bin/env python3
"""65tass language server for local Linux/WSL projects (LSP over stdio)."""
# GPL v2 or later
import argparse
from collections import defaultdict
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[1]
OPS = set("""adc and asl bcc bcs beq bit bmi bne bpl brk bvc bvs clc cld cli clv
cmp cpx cpy dec dex dey eor inc inx iny jmp jsr lda ldx ldy lsr nop ora pha php
pla plp rol ror rti rts sbc sec sed sei sta stx sty tax tay tsx txa txs tya""".split())
DIRECTIVES = """.align .binary .block .byte .cpu .cycles .dsection .endblock
.endcycles .endif .endmacro .endproc .endsection .error .fill .for .if .include
.includeonce .logical .macro .proc .section .text .warn .word
.bigword .biglong .bigdword .bigsint .biglint .bigdint .dbmirror""".split()
TOKEN = re.compile(r'''(?:"(?:[^"]|"")*"|'(?:[^']|'')*'|;.*|\$[\da-fA-F]+|\d\w*|\.\w+)|([^\W\d]\w*)''')
INCLUDE = re.compile(r'''\.(?:b?include|includeonce)\s+(["'])(.*?)\1''', re.I)


def file_path(uri):
    parts = urlsplit(uri)
    if parts.scheme != 'file' or parts.netloc not in ('', 'localhost'):
        raise ValueError('expected a local file URI')
    path = unquote(parts.path)
    if not os.path.isabs(path):
        raise ValueError('expected an absolute path')
    return Path(os.path.normpath(path))


def units(text):
    return len(text.encode('utf-16-le')) // 2


def location(path, line, text, start=0, end=0):
    return {'uri': path.as_uri(), 'range': {
        'start': {'line': line, 'character': units(text[:start])},
        'end': {'line': line, 'character': units(text[:end])}}}


def send(**msg):
    data = json.dumps(dict(msg, jsonrpc='2.0'), ensure_ascii=False).encode('utf-8')
    sys.stdout.buffer.write(b'Content-Length: %d\r\n\r\n' % len(data) + data)
    sys.stdout.buffer.flush()


def receive():
    size = None
    for header in sys.stdin.buffer:
        if not header.strip():
            if size is None or not 0 < size <= 64 * 1024 * 1024:
                raise ValueError('invalid Content-Length')
            data = sys.stdin.buffer.read(size)
            if len(data) != size:
                raise EOFError
            return json.loads(data)
        name, _, value = header.partition(b':')
        if name.lower() == b'content-length':
            size = int(value)
    raise EOFError


def overlay(root, mirror, buffers):
    """Only materialize directories leading to open buffers. Link the rest."""
    directories = {root}
    for path in buffers:
        if root in path.parents:
            for parent in path.parents:
                if parent == root:
                    break
                directories.add(parent)
    for parent in directories:
        target = mirror / parent.relative_to(root)
        target.mkdir(parents=True, exist_ok=True)
        if parent.is_dir():
            for child in parent.iterdir():
                if child not in directories and child not in buffers and child != mirror.parent:
                    (target / child.name).symlink_to(child)
    for path, text in buffers.items():
        if root in path.parents:
            (mirror / path.relative_to(root)).write_text(text, encoding='utf-8')


class Server:
    def __init__(self, args):
        self.args = args
        self.root = None
        self.buffers = {}
        self.published = set()
        self.symbols = []
        self.uses = defaultdict(list)
        self.shutdown = False

    def publish(self, diagnostics):
        for uri in self.published | diagnostics.keys():
            send(method='textDocument/publishDiagnostics',
                 params={'uri': uri, 'diagnostics': diagnostics.get(uri, [])})
        self.published = set(diagnostics)

    def index(self, paths, tags):
        self.symbols.clear()
        self.uses.clear()
        seen = set()
        while paths:
            path = paths.pop()
            if path in seen:
                continue
            seen.add(path)
            try:
                text = self.buffers[path] if path in self.buffers else path.read_text(encoding='utf-8-sig')
            except (OSError, UnicodeError):
                continue
            for line, source in enumerate(text.splitlines()):
                for token in TOKEN.finditer(source):
                    if token[0].lower() in ('.include', '.includeonce', '.binclude'):
                        include = INCLUDE.match(source, token.start())
                        if include:
                            for folder in [path.parent] + self.args.include:
                                child = Path(os.path.abspath(folder / include[2]))
                                if child in self.buffers or child.is_file():
                                    paths.append(child)
                                    break
                    if not token[1]:
                        continue
                    name = token[1]
                    key = name.casefold()
                    before = source[:token.start()].strip()
                    after = source[token.end():].lstrip()
                    if not before and key in OPS and not after.startswith((':', '=')):
                        continue
                    loc = location(path, line, source, token.start(), token.end())
                    # Prefer the assembler's active labels. On a syntax error
                    # there may be no tags, so keep incomplete code navigable.
                    decl = not before and (tags is None or (path, key) in tags)
                    if decl:
                        self.symbols.append({'name': name, 'location': loc, 'kind':
                                             14 if after.startswith('=') else 12 if after.startswith(('.proc', '.macro')) else 13})
                    self.uses[key].append((loc, decl))

    def check(self, active):
        entry = self.args.main or active
        root = self.root if self.root in entry.parents else entry.parent
        diagnostics = defaultdict(list)
        paths = list(self.buffers) + [entry]
        tags = None
        try:
            with tempfile.TemporaryDirectory(prefix='lsp65-') as tmp:
                mirror = Path(tmp) / 'src'
                overlay(root, mirror, self.buffers)
                cwd = mirror / entry.parent.relative_to(root)

                def original(filename):
                    path = Path(os.path.abspath(cwd / filename))
                    return root / path.relative_to(mirror) if mirror in path.parents else path

                def position(item):
                    name = item.get('file')
                    path = original(name) if name and not name.startswith('<') else entry
                    line = max(0, (item.get('line') or 1) - 1)
                    col = max(0, (item.get('column') or 1) - 1)
                    source = item.get('source') or ''
                    if self.args.raw and source:
                        # In raw mode columns count bytes in the internal
                        # UTF-8 representation of the input's individual bytes.
                        prefix = source.encode('utf-8')[:col].decode('utf-8', 'ignore')
                        col = len(prefix.encode('latin1', 'replace').decode('utf-8', 'replace'))
                        source = source.encode('latin1', 'replace').decode('utf-8', 'replace')
                    if not source:
                        lines = self.buffers.get(path, '').splitlines()
                        source = lines[line] if line < len(lines) else ' ' * col
                    return location(path, line, source, col, col + 1)

                report, ctags = Path(tmp) / 'errors.json', Path(tmp) / 'tags'
                cmd = [self.args.asm, '-q', '--no-output', '--error-json=' + str(report),
                       '--ctags-labels', '-l', str(ctags), '--' + self.args.cpu]
                if not self.args.raw:
                    cmd.append('-a')
                for folder in self.args.include:
                    cmd += ['-I', str(mirror / folder.relative_to(root) if folder == root or root in folder.parents else folder)]
                cmd += ['-D' + val for val in self.args.define] + ['-W' + val for val in self.args.warning]
                result = subprocess.run(cmd + ['--', './' + entry.name], cwd=cwd,
                                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.PIPE, timeout=15)
                if not report.exists():
                    raise ValueError(result.stderr.decode(errors='replace').strip() or 'missing 65tass diagnostics')
                for item in json.loads(report.read_bytes())['diagnostics']:
                    loc = position(item)
                    diag = {'range': loc['range'], 'message': item['message'], 'source': '65tass',
                            'severity': {'warning': 2, 'note': 3}.get(item['severity'], 1)}
                    if item.get('name'):
                        diag['code'] = item['name']
                    related = [{'location': position(note), 'message': note.get('message') or 'included from'}
                               for note in item.get('notes', []) + item.get('included_from', [])]
                    if related:
                        diag['relatedInformation'] = related
                    diagnostics[loc['uri']].append(diag)
                if result.returncode == 0 and ctags.exists():
                    tags = set()
                    for row in ctags.read_text(encoding='utf-8').splitlines():
                        if row and not row.startswith('!'):
                            name, filename, _ = row.split('\t', 2)
                            path = original(filename)
                            tags.add((path, name.casefold()))
                            paths.append(path)
        except (OSError, subprocess.SubprocessError, ValueError, KeyError) as error:
            diagnostics[entry.as_uri()].append({'source': 'lsp65', 'severity': 1,
                'range': location(entry, 0, '')['range'], 'message': str(error)})
        self.index(paths, tags)
        self.publish(diagnostics)

    def handle(self, method, params):
        if method == 'initialize':
            if params.get('rootUri'):
                self.root = file_path(params['rootUri'])
            return {'capabilities': {'textDocumentSync': {'openClose': True, 'change': 1,
                    'save': {'includeText': True}}, 'definitionProvider': True,
                    'referencesProvider': True, 'completionProvider': {},
                    'documentSymbolProvider': True, 'workspaceSymbolProvider': True}}
        if method == 'shutdown':
            self.shutdown = True
            return
        if method in ('initialized', '$/cancelRequest', '$/setTrace'):
            return
        if method == 'workspace/symbol':
            return [s for s in self.symbols if params.get('query', '').casefold() in s['name'].casefold()]
        if not method.startswith('textDocument/'):
            raise NotImplementedError
        doc = params['textDocument']
        path = file_path(doc['uri'])
        if method == 'textDocument/didClose':
            self.buffers.pop(path, None)
            if self.buffers:
                self.check(list(self.buffers)[-1])
            else:
                self.publish({})
                self.index([], None)
        elif method in ('textDocument/didOpen', 'textDocument/didSave', 'textDocument/didChange'):
            if method == 'textDocument/didChange':
                self.buffers[path] = params['contentChanges'][-1]['text']
            elif 'text' in doc or 'text' in params:
                self.buffers[path] = doc.get('text', params.get('text'))
            self.check(path)
        elif method == 'textDocument/documentSymbol':
            return [s for s in self.symbols if s['location']['uri'] == path.as_uri()]
        elif method == 'textDocument/completion':
            labels = {s['name'] for s in self.symbols}
            return [{'label': label, 'kind': kind} for group, kind in
                    ((labels, 6), (OPS, 14), (DIRECTIVES, 14)) for label in sorted(group)]
        elif method in ('textDocument/definition', 'textDocument/references'):
            pos = params['position']
            for key, uses in self.uses.items():
                for loc, _ in uses:
                    start, end = loc['range']['start'], loc['range']['end']
                    if (loc['uri'] == path.as_uri() and pos['line'] == start['line']
                            and start['character'] <= pos['character'] <= end['character']):
                        if method == 'textDocument/definition':
                            return [place for place, decl in uses if decl]
                        return [place for place, decl in uses if not decl or params['context']['includeDeclaration']]
            return []
        else:
            raise NotImplementedError


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--main', type=Path, help='assemble this entry point for all open files')
    parser.add_argument('--asm', default=str(ROOT / '65tass'), help='65tass executable')
    parser.add_argument('--cpu', default='m65xx', help='CPU option without -- (default m65xx)')
    parser.add_argument('--raw', action='store_true', help='omit -a for projects using raw bytes')
    parser.add_argument('-I', dest='include', type=Path, action='append', default=[])
    parser.add_argument('-D', dest='define', action='append', default=[])
    parser.add_argument('-W', dest='warning', action='append', default=[])
    args = parser.parse_args()
    if not re.fullmatch(r'm\w+', args.cpu):
        parser.error('expected CPU name such as m6502')
    if args.main:
        args.main = Path(os.path.abspath(args.main))
    if '/' in args.asm:
        args.asm = os.path.abspath(args.asm)
    args.include = [Path(os.path.abspath(folder)) for folder in args.include]
    server = Server(args)
    while True:
        try:
            msg = receive()
        except EOFError:
            return 0 if server.shutdown else 1
        except (ValueError, UnicodeError):
            send(id=None, error={'code': -32700, 'message': 'Invalid message'})
            continue
        method = msg.get('method')
        if method == 'exit':
            return 0 if server.shutdown else 1
        try:
            result = server.handle(method, msg.get('params') or {})
            if 'id' in msg:
                send(id=msg['id'], result=result)
        except NotImplementedError:
            if 'id' in msg:
                send(id=msg['id'], error={'code': -32601, 'message': 'Method not found'})
        except (KeyError, IndexError, ValueError, TypeError, OSError) as exc:
            if 'id' in msg:
                send(id=msg['id'], error={'code': -32602, 'message': str(exc)})
            else:
                print('lsp65:', exc, file=sys.stderr)


if __name__ == '__main__':
    sys.exit(main())
