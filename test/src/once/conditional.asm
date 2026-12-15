;; Nessun effetto nei rami inattivi. Le chiamate di macro condividono la guardia.
        * = $3000
        .if false
        .includeonce "inc/helper.inc"
        .endif
loadlib .macro
        .includeonce "inc/helper.inc"
        .endm
        #loadlib
        #loadlib
        rts                     ;@ 60 /1
