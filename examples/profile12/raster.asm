; Single raster IRQ, direct hardware vector, CPU model only.
; 65tass --profile --profile-frames=3 examples/profile12/raster.asm
        * = $1000
start   sei
        lda #$35
        sta $01
        lda #<raster
        sta $fffe
        lda #>raster
        sta $ffff
        lda #0
        sta $d011
        lda #100
        sta $d012
        lda #1
        sta $d019
        sta $d01a
        cli
idle    jmp idle

raster  asl $d019
        inc $d020
        rti
