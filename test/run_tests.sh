#!/bin/bash
# Suite di test di 65tass (Fasi 0-12 della road map).
#
# Uso:  test/run_tests.sh [--update] [--keep] [--asm <assemblatore>] [filtro]
#   --update   riscrive i file attesi in test/expected (solo dopo un controllo!)
#   --keep     non cancella la cartella temporanea con gli output
#   --asm      assemblatore da provare (predefinito: ../65tass, o $ASM)
#   filtro     esegue solo i test il cui nome contiene il testo (es. cpu/4510)
#
# Ogni sorgente test/src/<gruppo>/<nome>.asm puo' avere in testa:
#   ;; cpu: <opzione>       per esempio --m4510 (predefinito --m65xx)
#   ;; flags: <opzioni>     altre opzioni da riga di comando
#   ;; expect: error        il test deve fallire con gli errori attesi
#   ;; json: yes            anche --error-json (Fase 2): il file deve essere
#                           JSON valido e uguale all'atteso (.json)
#   ;; srcmap: yes          anche --source-map e --source-map-vice (Fase 3):
#                           uguali agli attesi (.map, .vice) e controllati
#                           contro il listing (tools/check_srcmap.py)
# Si confrontano: binario (.bin), dimensione e collocazioni (.layout),
# listing senza intestazione (.lst), messaggi (.err e .json) e annotazioni ';@'
# (tools/check_opcodes.py).
# Con l'assemblatore del progetto c'e' anche il test "cicli/riferimenti":
# la tabella dei cicli (cycles.c) contro le fonti indipendenti di test/ref
# (tools/cycles_dump.c, tools/check_cycles.py).
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/.." && pwd)
ASM=${ASM:-$ROOT/65tass}
UPDATE=0
KEEP=0
FILTER=
while [ $# -gt 0 ]; do
    case "$1" in
    --update) UPDATE=1 ;;
    --keep) KEEP=1 ;;
    --asm) [ $# -gt 1 ] || { echo "manca il file dopo --asm" >&2; exit 2; }
           shift; ASM=$1 ;;
    -h|--help) sed -n '2,/^set -u$/ { /^#/p; }' "$0"; exit 0 ;;
    -*) echo "opzione sconosciuta: $1" >&2; exit 2 ;;
    *) FILTER=$1 ;;
    esac
    shift
done
case "$ASM" in /*) ;; *) ASM=$(cd "$(dirname "$ASM")" && pwd)/$(basename "$ASM") ;; esac
if [ ! -f "$ASM" ] || [ ! -x "$ASM" ]; then
    echo "assemblatore non trovato: $ASM (compilare con make -f makefileLinuxGCC)" >&2
    exit 2
fi
# Il makefile imposta LANG=C. I messaggi di json/errors contengono
# caratteri UTF-8, che con la locale C verrebbero stampati come <U+...>.
if ! locale charmap | grep -Eiq '^utf-?8$'; then
    utf8=$(locale -a | grep -Ei '^(C|en_US)\.utf-?8$' | head -n 1)
    if [ -n "$utf8" ]; then export LC_ALL="$utf8"; fi
fi
OUT=$(mktemp -d "${TMPDIR:-/tmp}/65tass-test.XXXXXX") || exit 2
OUT=$(cd "$OUT" && pwd) || exit 2
[ $KEEP -eq 1 ] || trap 'rm -rf "$OUT"' EXIT

pass=0
fail=0
failed=
cd "$HERE" || exit 2
echo "assemblatore: $ASM ($("$ASM" --version | head -1))"
for src in src/*/*.asm; do
    [ -f "$src" ] || continue
    name=${src#src/}
    name=${name%.asm}
    case "$name" in *"$FILTER"*) ;; *) continue ;; esac
    cpu= flags= expect= json= srcmap=
    while read -r marker key value; do
        [ "$marker" = ';;' ] || continue
        case "$key" in
            cpu:)    cpu=$value ;;
            flags:)  flags=$value ;;
            expect:) expect=$value ;;
            json:)   json=$value ;;
            srcmap:) srcmap=$value ;;
        esac
    done < "$src"
    mkdir -p "$OUT/${name%/*}" || exit 2
    o=$OUT/$name
    # --map si riferisce al successivo -o. .mem e' la mappa di memoria,
    # .map resta la source map della Fase 3. I percorsi possono avere spazi.
    read -r -a args <<< "${cpu:---m65xx} $flags"
    args+=(-q -b)
    [ "$expect" = error ] || args+=("--map=$o.mem")
    args+=(-o "$o.bin" -L "$o.lst" -E "$o.err")
    [ "$json" = yes ] && args+=("--error-json=$o.json")
    [ "$srcmap" = yes ] && args+=("--source-map=$o.map" "--source-map-vice=$o.vice")
    "$ASM" "${args[@]}" "$src"
    rc=$?
    [ -f "$o.lst" ] && sed -n '/^;Offset/,$p' "$o.lst" > "$o.lstn"
    problems=
    if [ "$expect" = error ]; then
        [ $rc -eq 1 ] || problems="$problems [atteso errore rc=1, ottenuto rc=$rc]"
        files="err"
    else
        [ $rc -eq 0 ] || problems="$problems [errore rc=$rc: $(head -3 "$o.err" | tr '\n' ' ')]"
        files="bin err"
        # un altro assemblatore (64tass) ha solo il formato classico del
        # listing: si confrontano binario, mappa di memoria e messaggi
        [ "$ASM" != "$ROOT/65tass" ] || files="$files lst"
        if [ $rc -eq 0 ]; then
            if python3 -I tools/check_layout.py "$o.bin" "$o.mem" > "$o.layout"; then
                files="$files layout"
            else
                problems="$problems [dimensione o mappa di memoria non valida]"
            fi
        fi
    fi
    if [ "$json" = yes ]; then
        files="$files json"
        # la versione cambia: nel confronto diventa "*"
        [ -f "$o.json" ] && sed 's/^\({"program":"65tass","version":\)"[^"]*"/\1"*"/' "$o.json" > "$o.jsonn"
        if ! python3 -I -c 'import json,sys; json.load(open(sys.argv[1], encoding="utf-8"))' "$o.json" 2> "$o.jsonchk"; then
            problems="$problems [JSON non valido]"
            tail -1 "$o.jsonchk" | sed 's/^/      /'
        fi
    fi
    if [ "$srcmap" = yes ]; then
        files="$files map vice"
        if [ -f "$o.map" ] && [ -f "$o.lst" ] &&
           ! python3 -I tools/check_srcmap.py "$o.map" "$o.lst" > "$o.smchk"; then
            problems="$problems [source map diversa dal listing]"
            sed 's/^/      /' "$o.smchk" | head -20
        fi
    fi
    if [ -z "$expect" ] && [ -f "$o.lst" ] && grep -q ';@' "$src"; then
        if ! python3 -I tools/check_opcodes.py "$src" "$o.lst" > "$o.chk"; then
            problems="$problems [opcode diversi dalle annotazioni]"
            sed 's/^/      /' "$o.chk" | head -20
        fi
    fi
    # Conservare i file originali con --keep, confrontare/copiare solo
    # le versioni normalizzate del listing e del JSON.
    outputs=()
    for ext in $files; do
        got=$o.$ext
        [ "$ext" = lst ] && got=$o.lstn
        [ "$ext" = json ] && got=$o.jsonn
        want=expected/$name.$ext
        if [ ! -f "$got" ]; then
            problems="$problems [manca output $ext]"
        elif [ $UPDATE -eq 1 ]; then
            outputs+=("$got")
        elif [ ! -f "$want" ]; then
            problems="$problems [manca $want]"
        elif ! cmp -s "$got" "$want"; then
            problems="$problems [$ext diverso]"
            if [ "$ext" = bin ]; then
                cmp "$want" "$got" 2>&1 | sed 's/^/      /'
            else
                diff -u "$want" "$got" | head -20 | sed 's/^/      /'
            fi
        fi
    done
    # Mai aggiornare gli attesi di un test con output mancanti o non validi.
    if [ $UPDATE -eq 1 ] && [ -z "$problems" ]; then
        mkdir -p "expected/${name%/*}" || exit 2
        i=0
        for ext in $files; do
            cp "${outputs[i]}" "expected/$name.$ext" || exit 2
            i=$((i + 1))
        done
    fi
    if [ -z "$problems" ]; then
        pass=$((pass + 1))
        printf '  ok    %s\n' "$name"
    else
        fail=$((fail + 1))
        failed="$failed $name"
        printf '  FALLITO %s%s\n' "$name" "$problems"
    fi
done
name=cicli/riferimenti
case "$name" in *"$FILTER"*) dorefs=1 ;; *) dorefs=0 ;; esac
if [ $dorefs -eq 1 ] && [ "$ASM" = "$ROOT/65tass" ]; then
    read -r -a compiler <<< "${CC:-gcc}"
    # -I nasconderebbe <stdbool.h> e <inttypes.h> con gli omonimi locali.
    if [ -f "$ROOT/cycles.o" ] && [ -f "$ROOT/opcodes.o" ] &&
       "${compiler[@]}" -iquote "$ROOT" -o "$OUT/cycles_dump" tools/cycles_dump.c "$ROOT/cycles.o" "$ROOT/opcodes.o" &&
       python3 -I tools/check_cycles.py "$OUT/cycles_dump" "$HERE" > "$OUT/cycles.chk"; then
        pass=$((pass + 1))
        printf '  ok    %s (%s)\n' "$name" "$(grep -Ec ': [0-9]* (opcode|righe)' "$OUT/cycles.chk") fonti"
    else
        fail=$((fail + 1))
        failed="$failed $name"
        printf '  FALLITO %s\n' "$name"
        [ -f "$OUT/cycles.chk" ] && sed 's/^/      /' "$OUT/cycles.chk" | head -30
    fi
fi
if [ $((pass + fail)) -eq 0 ]; then
    echo "nessun test trovato per il filtro '$FILTER'" >&2
    exit 2
fi
[ $UPDATE -eq 1 ] && echo "attesi dei test riusciti aggiornati in $HERE/expected"
[ $KEEP -eq 1 ] && echo "output in $OUT"
echo "risultato: $pass passati, $fail falliti${failed:+ (}${failed# }${failed:+)}"
[ $fail -eq 0 ]
