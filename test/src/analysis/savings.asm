;; flags: -Woptimize -Wimmediate
;; Fase 7. Tre suggerimenti di ottimizzazione e un possibile # mancante.
        * = $1000
        clc                     ;@ 18 /1
        clc                     ;@ 18 /1
        lda #42                 ;@ a9 2a /2
        ldx #42                 ;@ a2 2a /2
        lda 12                  ;@ a5 0c /2
        jsr $1234               ;@ 20 34 12 /3
        rts                     ;@ 60 /1
