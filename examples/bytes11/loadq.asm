; Load Q in order A, X, Y, Z on the 45GS02.
        .cpu "45gs02"
        * = $1000
value   = $44332211
        lda #<value             ; a9 11
        ldx #>value             ; a2 22
        ldy #<<value            ; a0 33
        ldz #>>value            ; a3 44
        stq $20                 ; 42 42 85 20
        rts
data    .dword value            ; 11 22 33 44
