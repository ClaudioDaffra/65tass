;; cpu: --m6502
;; flags: -Wregister-use -Wcpu-model -Woptimize -Wimmediate --list-cycles
;; Solo assemblaggio. JAM arresta la CPU NMOS. Non eseguire questo esempio.
        * = $1000
        lax $12                 ;@ a7 12 /2 ~3
        tax                     ;@ aa /1 ~2
        sax $13                 ;@ 87 13 /2 ~3
        dcp $14                 ;@ c7 14 /2 ~5
        slo $15                 ;@ 07 15 /2 ~5
        lax #1                  ;@ ab 01 /2
        jam                     ;@ 02 /1 ~-
