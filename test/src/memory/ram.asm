;; flags: --check-c64=34
;; RAM visibile anche a $d000. Le riserve e .virtual non emettono byte.
        * = $0002
        .fill 256
        .virtual $0100
        .byte 12
        .endvirtual
        * = $a000
        nop
        * = $d000
        .byte 1
        * = $e000
        rts
