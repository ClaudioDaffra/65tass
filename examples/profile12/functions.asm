; 65tass --profile examples/profile12/functions.asm
        * = $1000
start   ldx #100
loop    jsr update
        dex
        bne loop
done    brk

update  inc $02
        jsr draw
        rts

draw    lda $02
        sta $0400,x
        rts
