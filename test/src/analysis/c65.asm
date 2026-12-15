;; cpu: --m4510
;; flags: -Wcpu-model
;; json: yes
;; STZ scrive Z. Il primo MAP termina con EOM, il secondo resta aperto.
        * = $2000
        stz $10                 ;@ 64 10 /2
        ldz #0                  ;@ a3 00 /2
        stz $11                 ;@ 64 11 /2
        map                     ;@ 5c /1
        eom                     ;@ ea /1
        map                     ;@ 5c /1
        rts                     ;@ 60 /1
