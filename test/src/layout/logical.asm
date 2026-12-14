;; srcmap: yes
;; Fase 4: 5 byte a $2000, codice da eseguire a $0400.
        * = $2000
        .logical $0400
copia   lda #1                  ;@ a9 01 /2
        rts                     ;@ 60 /1
        .endlogical
        .word copia             ;@ 00 04 /2
        .cerror copia != $0400, "indirizzo CPU errato"
