;; cpu: --m6502
;; flags: -Werror=cpu-model
;; expect: error
;; json: yes
;; L'assemblaggio si deve fermare prima di scrivere il binario.
        * = $1000
        jam
