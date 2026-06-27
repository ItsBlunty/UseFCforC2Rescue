# Native (host) test for the FC firmware protocol dispatcher.
# Compiles the real protocol.c against a register-level EFM8 mock.
#
#   make            # build and run the test
#   make build      # compile only the portable firmware sources (syntax check)
#
# The C2 bit-bang core (c2_core.c) and the STM32 backend (port_stm32f4.c) are
# not unit-tested here: c2_core's bit timing needs scope verification on real
# hardware, and port_stm32f4.c needs CMSIS headers. `make build` still
# compiles c2_core.c against a stub backend to catch syntax/portability errors.

CC      ?= gcc
CFLAGS  ?= -std=c99 -Wall -Wextra -O2

.PHONY: test build clean

test: test_protocol
	./test_protocol

test_protocol: ../protocol.c test_protocol.c
	$(CC) $(CFLAGS) -o $@ $^

# Compile the portable C2 core against a stub GPIO backend (build check only).
build:
	$(CC) $(CFLAGS) -DC2_HOST_TEST -c ../c2_core.c -o /dev/null
	@echo "c2_core.c compiles clean"

clean:
	rm -f test_protocol
