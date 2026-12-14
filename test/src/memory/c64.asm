;; flags: --check-c64
;; json: yes
;; Attraversamento di due confini e ROM visibili con $01=$37.
        * = $0001
        .byte 1, 2
        * = $00ff
        lda #0
        * = $9fff
        .word $1234
        * = $d020
        .byte 6
        * = $e000
        rts
