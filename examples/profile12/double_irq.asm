; CPU model, direct hardware vector. No KERNAL or CIA setup.
; 65tass --profile --profile-frames=2 examples/profile12/double_irq.asm
        * = $1000
start   sei
        lda #$35
        sta $01
        lda #<first
        sta $fffe
        lda #>first
        sta $ffff
        lda #0
        sta $d011
        lda #50
        sta $d012
        lda #1
        sta $d019
        sta $d01a
        cli
idle    jmp idle

; First IRQ saves the registers and arms the following line.
first   pha
        txa
        pha
        lda #<second
        sta $fffe
        lda #>second
        sta $ffff
        inc $d012
        asl $d019
        tsx
        cli
waitirq jmp waitirq

; Drop the nested hardware frame. RTI returns directly to idle.
second  txs
        asl $d019
        jsr paint
        lda #<first
        sta $fffe
        lda #>first
        sta $ffff
        lda #50
        sta $d012
        pla
        tax
        pla
        rti

paint   inc $d020
        rts
