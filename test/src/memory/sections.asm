;; flags: --check-c64=33
;; codice e dati in sezioni collocate dopo la definizione
        .section dati
        .byte 1,2
        .send dati
        * = $cfff
        .dsection dati
        * = $d000
        nop
