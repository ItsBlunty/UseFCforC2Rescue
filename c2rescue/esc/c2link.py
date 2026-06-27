"""C2 transport layer.

The programmer logic (AN127 flash sequence) is written against the abstract
`C2Link`, which exposes only the five C2 register-level primitives. Two
implementations exist:
  - SerialC2Link  : talks to the FC firmware over USB-serial; the FC does the
                    timing-critical bit-banging on the chosen GPIO pads.
  - SimulatedC2Link (in simulator.py) : a software EFM8 for host-side testing.

Keeping the AN127 logic transport-agnostic means the entire flash sequence can
be unit-tested against the simulator without hardware.

Wire protocol (host -> FC), one opcode byte + payload; FC replies with a
status byte (0x00 = OK) optionally followed by one data byte:
  0x10 PING                       -> 0x00, 'C','2'   (firmware handshake)
  0x20 SET_PINS ck_port ck_pin d_port d_pin -> 0x00
  0x01 RESET                      -> 0x00
  0x02 ADDR_WRITE <b>             -> 0x00
  0x03 ADDR_READ                  -> 0x00 <b>
  0x04 DATA_WRITE <b>             -> 0x00
  0x05 DATA_READ                  -> 0x00 <b>
Ports are 0..n for GPIO banks (A=0,B=1,...); pins are 0..15.
"""
from __future__ import annotations

from abc import ABC, abstractmethod

# opcodes
OP_RESET = 0x01
OP_ADDR_WRITE = 0x02
OP_ADDR_READ = 0x03
OP_DATA_WRITE = 0x04
OP_DATA_READ = 0x05
OP_PING = 0x10
OP_SET_PINS = 0x20
STATUS_OK = 0x00


class C2Error(RuntimeError):
    pass


class C2Link(ABC):
    """Five C2 register-level primitives. Timing lives below this interface."""

    @abstractmethod
    def reset(self) -> None: ...

    @abstractmethod
    def addr_write(self, value: int) -> None: ...

    @abstractmethod
    def addr_read(self) -> int: ...

    @abstractmethod
    def data_write(self, value: int) -> None: ...

    @abstractmethod
    def data_read(self) -> int: ...

    # optional lifecycle
    def set_pins(self, ck_port: int, ck_pin: int, d_port: int, d_pin: int) -> None:
        pass

    def close(self) -> None:
        pass


class SerialC2Link(C2Link):
    """Transport to the FC firmware over a pyserial port."""

    def __init__(self, port: str, baud: int = 921600, timeout: float = 1.0):
        import serial  # imported lazily so the sim path needs no pyserial
        self._ser = serial.Serial(port, baud, timeout=timeout)

    # -- framing helpers --
    def _txn(self, payload: bytes, want_data: bool = False) -> int | None:
        self._ser.write(payload)
        status = self._ser.read(1)
        if not status:
            raise C2Error("timeout waiting for FC response")
        if status[0] != STATUS_OK:
            raise C2Error(f"FC returned error status {status[0]:#04x}")
        if want_data:
            b = self._ser.read(1)
            if not b:
                raise C2Error("timeout waiting for data byte")
            return b[0]
        return None

    def ping(self) -> bool:
        self._ser.write(bytes([OP_PING]))
        resp = self._ser.read(3)
        return len(resp) == 3 and resp[0] == STATUS_OK and resp[1:] == b"C2"

    def set_pins(self, ck_port, ck_pin, d_port, d_pin) -> None:
        self._txn(bytes([OP_SET_PINS, ck_port, ck_pin, d_port, d_pin]))

    def reset(self) -> None:
        self._txn(bytes([OP_RESET]))

    def addr_write(self, value: int) -> None:
        self._txn(bytes([OP_ADDR_WRITE, value & 0xFF]))

    def addr_read(self) -> int:
        return self._txn(bytes([OP_ADDR_READ]), want_data=True)

    def data_write(self, value: int) -> None:
        self._txn(bytes([OP_DATA_WRITE, value & 0xFF]))

    def data_read(self) -> int:
        return self._txn(bytes([OP_DATA_READ]), want_data=True)

    def close(self) -> None:
        self._ser.close()
