;; flags: --check-c64 -Werror=memory
;; expect: error
;; json: yes
        * = $1000
        lda #1
        * = $1001
        .byte 23
