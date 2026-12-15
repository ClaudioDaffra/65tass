;; flags: -Wregister-use -Wsuspicious-address
;; json: yes
;; A e Y letti prima di una scrittura. Puntatore a fine pagina e salto interno.
        * = $1000
        sta $0400               ;@ 8d 00 04 /3
        lda ($ff),y             ;@ b1 ff /2
        jmp *+1                 ;@ 4c 06 10 /3
