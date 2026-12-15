;; srcmap: yes
;; Il primo scope conserva i simboli. La seconda inclusione non li esporta.
        * = $2000
lib     .block
        .include "inc/sub/left.inc"
        .bend
        .include "inc/nested.inc"
        jsr lib.helper          ;@ 20 00 20 /3
        rts                     ;@ 60 /1
