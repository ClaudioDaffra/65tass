        .includeonce "common.inc"
        .include "screen.inc"
        * = base
        lda #border
        sta $d020
        rts
