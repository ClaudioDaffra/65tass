;; Fase 4: la memoria virtuale e le riserve non producono dati.
        * = $1000
        .fill 16
        .virtual $c000
buffer  .fill 256, $ff
        .endvirtual
        .cerror size(buffer) != 256, "dimensione del buffer errata"
