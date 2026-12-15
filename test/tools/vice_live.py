#!/usr/bin/env python3
"""Optional live test. Run from the project root with x64sc on PATH."""
from pathlib import Path
import json
import subprocess
import sys
import threading


def check(vice):
    main = Path('examples/vice9/main.asm').resolve()
    cmd = [sys.executable, '-I', 'tools/vice65.py', str(main), '--dap', '--timeout', '35', '--launch', vice]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        serial = 0

        def receive():
            header = proc.stdout.readline()
            assert header.startswith(b'Content-Length: '), header
            assert proc.stdout.readline() == b'\r\n'
            return json.loads(proc.stdout.read(int(header.split(b':')[1])))

        def request(command, **args):
            nonlocal serial
            serial += 1
            data = json.dumps(dict(type='request', seq=serial, command=command, arguments=args)).encode()
            proc.stdin.write(b'Content-Length: %d\r\n\r\n' % len(data) + data)
            proc.stdin.flush()
            reply = receive()
            assert reply.get('success') and reply['request_seq'] == serial, reply
            return reply['body']

        def event(name, reason=None):
            data = receive()
            assert data.get('event') == name, data
            if reason:
                assert data['body']['reason'] == reason, data
            print(name, reason or '', flush=True)

        timer = threading.Timer(90, proc.stdin.close)
        timer.start()
        try:
            request('initialize', adapterID='vice65')
            request('launch', entry='start')
            event('initialized')
            points = request('setBreakpoints', source={'path': str(main)}, breakpoints=[{'line': 1}, {'line': 5}])
            assert [b['verified'] for b in points['breakpoints']] == [False, True]
            request('configurationDone')
            event('stopped', 'entry')
            request('threads')
            request('stepIn', threadId=1)
            event('stopped', 'step')
            frame = request('stackTrace', threadId=1)['stackFrames'][0]
            assert frame['source']['name'] == 'loop.inc' and frame['line'] == 1, frame
            request('continue', threadId=1)
            event('stopped', 'breakpoint')
            request('scopes', frameId=1)
            regs = request('variables', variablesReference=1)['variables']
            values = {r['name']: r['value'] for r in regs}
            assert values['PC'] == '$1005' and values['X'] == '$00', values
            request('next', threadId=1)
            event('stopped', 'step')
            request('continue', threadId=1)
            request('pause', threadId=1)
            event('stopped', 'pause')
            request('disconnect')
            event('terminated')
            assert proc.wait(timeout=10) == 0
        finally:
            timer.cancel()


if __name__ == '__main__':
    check(sys.argv[1] if len(sys.argv) > 1 else 'x64sc')
