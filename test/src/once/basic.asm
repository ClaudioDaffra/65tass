;; srcmap: yes
;; Un solo helper anche attraverso percorsi diversi. Riferimento in avanti.
        * = $1000
        jsr helper              ;@ 20 04 10 /3
        rts                     ;@ 60 /1
        .includeonce "inc/helper.inc"
        .includeonce "./inc/helper.inc"
        .includeonce "inc/helper.inc"
