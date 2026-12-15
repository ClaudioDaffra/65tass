"""Debug Adapter Protocol for the 65tass VICE session (vice65.py --dap)."""
# GPL v2 or later. https://microsoft.github.io/debug-adapter-protocol/specification
import json
from pathlib import Path
import select
import struct
import sys
import threading


class Adapter:
    def __init__(self, vice, program, launched):
        self.vice, self.program, self.launched = vice, program, launched
        self.breakpoints = {}
        self.seq = 0
        self.lock = threading.Lock()
        self.cancel = threading.Event()
        self.worker = None
        self.running = False
        self.first_line = self.first_column = 1
        self.stop_on_entry = True

    def send(self, **fields):
        with self.lock:
            self.seq += 1
            data = json.dumps(dict(fields, seq=self.seq)).encode('utf-8')
            sys.stdout.buffer.write(b'Content-Length: %d\r\n\r\n' % len(data) + data)
            sys.stdout.buffer.flush()

    def stopped(self, reason):
        self.running = False
        self.send(type='event', event='stopped',
                  body=dict(reason=reason, threadId=1, allThreadsStopped=True))

    def watch(self):
        # While running, this is the only socket reader. Stop it before
        # issuing a register request to interrupt a running machine.
        try:
            while not self.cancel.is_set():
                if select.select([self.vice.sock], [], [], 0.05)[0]:
                    if self.vice.response()[0] == 0x62:
                        self.stopped('breakpoint')
                        return
        except (OSError, RuntimeError, ValueError, struct.error) as error:
            self.send(type='event', event='output', body=dict(category='stderr', output=str(error) + '\n'))
            self.stopped('exception')

    def interrupt(self):
        if self.worker:
            self.cancel.set()
            self.worker.join()
            self.worker = None
        if self.running:
            self.vice.regs()
            self.running = False

    def resume(self):
        self.interrupt()
        self.vice.request(0xaa)
        self.running = True
        self.cancel.clear()
        self.worker = threading.Thread(target=self.watch)
        self.worker.start()

    def set_breakpoints(self, args):
        path = Path(args['source']['path']).resolve()
        for number in self.breakpoints.pop(path, []):
            self.vice.delete(number)
        owned = self.breakpoints[path] = []
        results = []
        for item in args.get('breakpoints', []):
            line = item['line'] + 1 - self.first_line
            addresses = [pc for pc, point in self.program.positions.items() if point == (path, line)]
            if not addresses:
                results.append(dict(verified=False, message='No emitted code on this line'))
                continue
            for pc in addresses:
                owned.append(self.vice.breakpoint(pc))
            results.append(dict(verified=True, line=item['line'], id=owned[-1]))
        return dict(breakpoints=results)

    def handle(self, command, args):
        if command == 'initialize':
            self.first_line = int(args.get('linesStartAt1', True))
            self.first_column = int(args.get('columnsStartAt1', True))
            return dict(supportsConfigurationDoneRequest=True)
        if command in ('launch', 'attach'):
            if self.launched != (command == 'launch'):
                raise ValueError('use launch with --launch, attach with --port')
            if self.launched:
                p = self.program
                self.vice.load(p.load, p.body, p.resolve(args.get('entry', 'start')))
            self.stop_on_entry = args.get('stopOnEntry', True)
            return {}
        if command == 'threads':
            return dict(threads=[dict(id=1, name='C64 CPU')])
        if command in ('pause', 'disconnect'):
            self.interrupt()
            return {}
        if self.running:
            raise ValueError('pause the CPU first')
        if command == 'setBreakpoints':
            return self.set_breakpoints(args)
        if command in ('configurationDone', 'setExceptionBreakpoints'):
            return {}
        if command == 'stackTrace':
            pc = self.vice.regs()['PC']
            frame = dict(id=1, name=self.program.names.get(pc, '$%04x' % pc),
                         line=0, column=0, instructionPointerReference='0x%04x' % pc)
            if pc in self.program.positions:
                path, number = self.program.positions[pc]
                frame.update(source=dict(name=path.name, path=str(path)),
                             line=number - 1 + self.first_line, column=self.first_column)
            return dict(stackFrames=[frame], totalFrames=1)
        if command == 'scopes':
            return dict(scopes=[dict(name='Registers', variablesReference=1, expensive=False)])
        if command == 'variables':
            return dict(variables=[dict(name=k, value='$%0*x' % (4 if k == 'PC' else 2, v),
                                        variablesReference=0) for k, v in self.vice.regs().items()])
        if command in ('stepIn', 'next'):
            self.vice.request(0x71, struct.pack('<BH', command == 'next', 1), wait=True)
            return {}
        if command == 'continue':
            return dict(allThreadsContinued=True)
        raise ValueError('unsupported request: ' + command)

    def serve(self):
        try:
            while True:
                size = 0
                for header in sys.stdin.buffer:
                    if not header.strip():
                        break
                    name, _, value = header.partition(b':')
                    if name.lower() == b'content-length':
                        size = int(value)
                if not 0 < size <= 16 * 1024 * 1024:
                    return
                req = json.loads(sys.stdin.buffer.read(size))
                command = req['command']
                reply = dict(type='response', request_seq=req['seq'], command=command)
                try:
                    body = self.handle(command, req.get('arguments') or {})
                except (KeyError, ValueError, RuntimeError, OSError) as exc:
                    self.send(**reply, success=False, message=str(exc))
                    continue
                self.send(**reply, success=True, body=body)
                if command in ('launch', 'attach'):
                    self.send(type='event', event='initialized')
                elif command == 'configurationDone' and self.stop_on_entry:
                    self.stopped('entry')
                elif command in ('continue', 'configurationDone'):
                    self.resume()
                elif command in ('stepIn', 'next', 'pause'):
                    self.stopped('pause' if command == 'pause' else 'step')
                elif command == 'disconnect':
                    self.send(type='event', event='terminated')
                    return
        finally:
            self.interrupt()
            if not self.launched:
                for numbers in self.breakpoints.values():
                    for number in numbers:
                        self.vice.delete(number)
