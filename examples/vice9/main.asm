; Start at the symbol start. Set a breakpoint on done.
        * = $1000
start   ldx #3
        .includeonce "loop.inc"
done    nop
idle    jmp idle
