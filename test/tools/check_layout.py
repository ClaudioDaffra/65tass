#!/usr/bin/env python3
"""Verifica --map e la dimensione del binario -b, scrive il .layout su stdout.

Uso: python3 -I tools/check_layout.py <file.bin> <file.mem>
Il runner confronta il risultato con expected/<nome>.layout.
"""
import os
import re
import sys


# rangeprint() in memblocksobj.c scrive la dimensione due volte, in
# decimale e in esadecimale. Per un intervallo vuoto manca l'estremo finale.
ROW = re.compile(r'(Data|Gap|Section):\s+(\d+)\s+\$([0-9a-f]+)'
                 r'(?:-\$([0-9a-f]+))?\s+\$([0-9a-f]+)(?:\s+(.*))?')


def layout(binary, memory_map):
    size = os.path.getsize(binary)
    rows = ['size %d' % size]
    first = last = None
    with open(memory_map, encoding='utf-8') as f:
        lines = enumerate(f, 1)
        for n, line in lines:
            if line.split() == ['Type', 'Size', 'Range', 'Size', 'Name']:
                break
        else:
            raise ValueError('intestazione --map mancante')

        for n, line in lines:
            match = ROW.fullmatch(line.rstrip())
            if not match:
                raise ValueError('riga %d non valida: %s' % (n, line.rstrip()))
            kind, length, start, end, hexlen, name = match.groups()
            start, length = int(start, 16), int(length)
            if (length != int(hexlen, 16) or
                    (end is None) != (length == 0) or
                    (end is not None and int(end, 16) != start + length - 1)):
                raise ValueError('dimensione e intervallo discordi alla riga %d: %s'
                                 % (n, line.rstrip()))

            # Tolti i segni dell'albero, i nomi delle sezioni sono gia'
            # completi (padre.figlia). Si conserva l'ordine della mappa.
            name = (name or '').lstrip('| .-')
            span = '$%04x' % start
            if length:
                span += '-$%04x' % (start + length - 1)
            rows.append(kind.lower() + ' ' + span + (' ' + name if name else ''))
            if kind == 'Data' and length:
                first = start if first is None else min(first, start)
                last = start + length if last is None else max(last, start + length)

    # output_mem_raw() in mem.c: con -b i buchi fra i dati contano,
    # le riserve prima del primo byte e dopo l'ultimo no.
    expected = 0 if first is None else last - first
    if size != expected:
        raise ValueError('dimensione del binario: %d byte, attesi %d da --map'
                         % (size, expected))
    return rows


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    try:
        print('\n'.join(layout(sys.argv[1], sys.argv[2])))
    except (OSError, ValueError) as error:
        sys.exit('%s: %s' % (sys.argv[2], error))
