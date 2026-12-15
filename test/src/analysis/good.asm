;; flags: -Wregister-use -Wsuspicious-address -Wcpu-model
;; A e Y hanno un valore locale. Il puntatore occupa $fe e $ff.
        * = $1000
        ldy #0                  ;@ a0 00 /2
        lda ($fe),y             ;@ b1 fe /2
        sta $0400               ;@ 8d 00 04 /3
        rts                     ;@ 60 /1
