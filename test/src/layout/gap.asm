;; Fase 4: 3 byte di dati, 6 di intervallo. Con -b il file e' di 9 byte.
        * = $1000
        lda #$2a                ;@ a9 2a /2
        * = $1008
        .byte $ff               ;@ ff /1
