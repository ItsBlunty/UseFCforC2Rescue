"""SimulatedC2Link: a software EFM8 that speaks the C2 register primitives and
the AN127 Flash Programming Interface, so the whole programmer can be tested
without hardware.

It is deliberately faithful to the FPDAT handshake the programmer drives:
device-id read, FPCTL programming-mode entry, and the FPDAT command state
machine for DEVICE_ERASE / BLOCK_WRITE / BLOCK_READ / PAGE_ERASE.
"""
from __future__ import annotations

from .c2link import C2Link
from .devices import FPCTL_ADDR, FPDAT_ADDR, C2_DEVICEID_REG, C2_REVID_REG

# FPI status bits in the C2 address register (AN127 / common C2 implementations)
INBUSY = 0x02
OUTREADY = 0x01

# FPI commands (written to FPDAT)
CMD_GET_VERSION = 0x01
CMD_GET_DERIVATIVE = 0x02
CMD_DEVICE_ERASE = 0x03
CMD_BLOCK_READ = 0x06
CMD_BLOCK_WRITE = 0x07
CMD_PAGE_ERASE = 0x08
RESP_OK = 0x0D
ERASE_KEY = (0xDE, 0xAD, 0xA5)


class SimulatedC2Link(C2Link):
    def __init__(self, device_id: int = 0x32, flash_size: int = 16 * 1024,
                 revid: int = 0x01, page_size: int = 512):
        self.device_id = device_id
        self.revid = revid
        self.page_size = page_size
        self.flash = bytearray([0xFF]) * flash_size
        self._addr = 0
        self._prog = False
        self._out: list[int] = []
        self._fpctl: list[int] = []
        self._reset_fpi()
        # bookkeeping for tests
        self.erased = False
        self.bytes_written = 0

    # ---- C2 primitives -------------------------------------------------- #
    def reset(self) -> None:
        self._addr = 0
        self._prog = False
        self._out.clear()
        self._fpctl.clear()
        self._reset_fpi()

    def addr_write(self, value: int) -> None:
        self._addr = value & 0xFF

    def addr_read(self) -> int:
        if self._prog:
            return OUTREADY if self._out else 0  # INBUSY never set in sim
        return 0

    def data_write(self, value: int) -> None:
        value &= 0xFF
        if self._addr == FPCTL_ADDR:
            self._fpctl.append(value)
            if value == 0x01:           # final byte of 0x02,0x04,0x01 entry
                self._prog = True
        elif self._addr == FPDAT_ADDR:
            self._fpi_feed(value)

    def data_read(self) -> int:
        if self._addr == C2_DEVICEID_REG and not self._prog:
            return self.device_id
        if self._addr == C2_REVID_REG and not self._prog:
            return self.revid
        if self._addr == FPDAT_ADDR and self._out:
            return self._out.pop(0)
        return 0xFF

    # ---- FPI state machine --------------------------------------------- #
    def _reset_fpi(self) -> None:
        self._cmd = None
        self._phase = None
        self._buf: list[int] = []
        self._need = 0
        self._taddr = 0
        self._tlen = 0

    def _emit(self, b: int) -> None:
        self._out.append(b & 0xFF)

    def _erase_device(self) -> None:
        for i in range(len(self.flash)):
            self.flash[i] = 0xFF
        self.erased = True

    def _erase_page(self, addr: int) -> None:
        start = (addr // self.page_size) * self.page_size
        for i in range(start, min(start + self.page_size, len(self.flash))):
            self.flash[i] = 0xFF

    def _fpi_feed(self, b: int) -> None:
        if self._cmd is None:
            self._cmd = b
            if b in (CMD_BLOCK_WRITE, CMD_BLOCK_READ):
                self._phase, self._buf, self._need = "params", [], 3
                self._emit(RESP_OK)
            elif b == CMD_PAGE_ERASE:
                self._phase, self._buf, self._need = "params", [], 2
                self._emit(RESP_OK)
            elif b == CMD_DEVICE_ERASE:
                self._phase, self._buf, self._need = "erasekey", [], 3
                self._emit(RESP_OK)
            elif b == CMD_GET_VERSION:
                self._emit(RESP_OK); self._emit(0x06); self._reset_fpi()
            elif b == CMD_GET_DERIVATIVE:
                self._emit(RESP_OK); self._emit(self.revid); self._reset_fpi()
            else:
                self._emit(RESP_OK); self._reset_fpi()
            return

        self._buf.append(b)
        self._need -= 1
        if self._need > 0:
            return

        if self._phase == "erasekey":
            # key validated loosely; real silicon requires 0xDE 0xAD 0xA5
            self._erase_device(); self._emit(RESP_OK); self._reset_fpi()
        elif self._phase == "params":
            if self._cmd == CMD_PAGE_ERASE:
                ah, al = self._buf
                self._erase_page((ah << 8) | al)
                self._emit(RESP_OK); self._reset_fpi()
            else:
                ah, al, ln = self._buf
                self._taddr = (ah << 8) | al
                self._tlen = ln or 256
                self._emit(RESP_OK)
                if self._cmd == CMD_BLOCK_READ:
                    for i in range(self._tlen):
                        self._emit(self.flash[self._taddr + i])
                    self._reset_fpi()
                else:
                    self._phase, self._buf, self._need = "data", [], self._tlen
        elif self._phase == "data":
            for i, v in enumerate(self._buf):
                self.flash[self._taddr + i] = v
            self.bytes_written += len(self._buf)
            self._emit(RESP_OK); self._reset_fpi()
