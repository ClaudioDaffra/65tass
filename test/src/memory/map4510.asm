;; cpu: --m4510
;; flags: --check-c65=20,20,a0,80
;; Blocco 1 a $04000 e blocco 7 a $18000. Alias a $04000.
        * = $1fff
        .byte 1,2,3
        * = $4000
        ldz #0
        * = $e000
        rts
