;; Il sorgente principale e il file in corso sono gia' stati incontrati.
        * = $4000
        .byte $11               ;@ 11 /1
        .includeonce "inc/cycle.inc"
        .byte $44
