;; flags: --check-c64
;; srcmap: yes
        * = $2000
        .logical $d000
        lda #1
        .endlogical
        * = $a000
        .logical $3000
        .byte 0
        .endlogical
