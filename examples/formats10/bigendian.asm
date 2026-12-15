; Big-endian fields can be mixed with native 65xx words.
        * = $1000
header  .bigword $1234, $abcd
        .biglong $123456
        .bigdword $12345678
        .bigsint -2
        .biglint -3
        .bigdint -4
        .word header[0]         ; same value in little-endian order
