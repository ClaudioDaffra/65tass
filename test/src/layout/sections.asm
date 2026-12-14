;; cpu: --m4510
;; Fase 4: la macro scrive nella sezione dati, collocata dopo il codice.
coppia  .macro
        .byte \1, \1+1
        .endmacro
        .section dati
tabella #coppia $10
        .fill 2                 ; due byte riservati, non inizializzati
        #coppia $20
        .send dati

        * = $2000
        .dsection codice
        .dsection dati
        .section codice
        ldz #0                  ;@ a3 00 /2
        lda tabella             ;@ ad 06 20 /3
        rts                     ;@ 60 /1
        .send codice
        .cerror tabella != $2006, "posizione della tabella errata"
