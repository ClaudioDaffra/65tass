; Example memory map. Use only if both banks really share these bytes.
        .cpu "65816"
        * = $8000
        .databank $00
value   = $7e1234
        lda value               ; af 34 12 7e
        .dbmirror $00, $7e, $0000, $1fff
        lda value               ; ad 34 12
        lda @l value            ; af 34 12 7e
        lda $7e2000             ; af 00 20 7e
        .dbmirror ?
        lda value               ; af 34 12 7e
