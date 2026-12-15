# Run "make -C examples/incremental" twice from the project root.
# Each invocation has its own output and dependency file. Always let
# 65tass check the options, including changes to FLAGS on the command line.
TASS ?= ../../65tass
FLAGS ?= --m65xx

.PHONY: all screen sound
all: screen sound

screen sound: | build
	$(TASS) $(FLAGS) --incremental -M build/$@.d -o build/$@.prg $@.asm

build:
	mkdir -p build
