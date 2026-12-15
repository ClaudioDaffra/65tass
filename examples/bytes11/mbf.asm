; Select bytes in the order used by C64 BASIC.
        * = $1000
short   = 1.24pf32
full    = 1.24pf40
        .byte <short, >short, <<short, >>short          ; 81 1e b8 51
        .byte <full, >full, <<full, >>full, full[4]     ; 81 1e b8 51 eb
        .text full                                     ; 81 1e b8 51 eb
