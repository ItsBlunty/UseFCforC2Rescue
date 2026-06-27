"""EFM8 C2 flash programmer (AN127 Flash Programming Interface).

Drives a C2Link (real FC transport or the simulator) to identify the target,
enter programming mode, erase, stream a FlashImage, and verify.

The FPDAT handshake constants and command sequences follow Silabs AN127 and the
widely-used open C2 implementations (efm8-arduino-programmer, efm8load). They
are centralized here and must be validated during hardware bring-up.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from .c2link import C2Link, C2Error
from .devices import (FPCTL_ADDR, FPDAT_ADDR, C2_DEVICEID_REG, C2_REVID_REG,
                      identify_by_device_id, Efm8Device)
from .flash_image import FlashImage

INBUSY = 0x02
OUTREADY = 0x01

CMD_DEVICE_ERASE = 0x03
CMD_BLOCK_READ = 0x06
CMD_BLOCK_WRITE = 0x07
CMD_PAGE_ERASE = 0x08
RESP_OK = 0x0D
ERASE_KEY = (0xDE, 0xAD, 0xA5)

POLL_LIMIT = 100000  # guard against a stuck line


@dataclass
class TargetInfo:
    device_id: int
    revid: int
    device: Efm8Device | None  # None if device_id not catalogued


@dataclass
class EscIdentity:
    layout_tag: str        # e.g. "V_L_0" read from CSEG_LAYOUT_TAG
    name: str              # firmware name string, if any
    fw_main: int | None    # EEPROM firmware main revision
    fw_sub: int | None     # EEPROM firmware sub revision
    layout_rev: int | None # EEPROM layout revision
    eeprom: bytes          # raw first 16 EEPROM bytes (settings backup)

    @property
    def present(self) -> bool:
        return bool(self.layout_tag) or self.fw_sub is not None

    def suggest_version(self) -> str | None:
        if self.fw_main is None or self.fw_sub is None:
            return None
        return f"v{self.fw_main}.{self.fw_sub}"


def diff_images(before: bytes, after: bytes, page_size: int = 512) -> list[tuple[int, int]]:
    """Return (start, length) spans of 512-byte pages that differ."""
    spans: list[tuple[int, int]] = []
    n = max(len(before), len(after))
    before = before.ljust(n, b"\xff")
    after = after.ljust(n, b"\xff")
    for p in range(0, n, page_size):
        if before[p:p + page_size] != after[p:p + page_size]:
            if spans and spans[-1][0] + spans[-1][1] == p:
                spans[-1] = (spans[-1][0], spans[-1][1] + page_size)
            else:
                spans.append((p, page_size))
    return spans


class C2Programmer:
    def __init__(self, link: C2Link, progress=None):
        self.link = link
        self._progress = progress or (lambda *_: None)

    # ---- identification ------------------------------------------------ #
    def identify(self) -> TargetInfo:
        self.link.reset()
        self.link.addr_write(C2_DEVICEID_REG)
        dev_id = self.link.data_read()
        self.link.addr_write(C2_REVID_REG)
        rev = self.link.data_read()
        return TargetInfo(dev_id, rev, identify_by_device_id(dev_id))

    # ---- programming-mode entry --------------------------------------- #
    def enter_programming(self) -> None:
        self.link.reset()
        self.link.addr_write(FPCTL_ADDR)
        self.link.data_write(0x02)
        self.link.data_write(0x04)
        self.link.data_write(0x01)
        time.sleep(0.05)  # >20 ms for flash controller init (AN127)

    # ---- low-level FPDAT helpers -------------------------------------- #
    def _poll_inbusy(self) -> None:
        for _ in range(POLL_LIMIT):
            if not (self.link.addr_read() & INBUSY):
                return
        raise C2Error("timeout waiting for InBusy to clear")

    def _poll_outready(self) -> None:
        for _ in range(POLL_LIMIT):
            if self.link.addr_read() & OUTREADY:
                return
        raise C2Error("timeout waiting for OutReady")

    def _fpi_write(self, b: int) -> None:
        self.link.data_write(b)
        self._poll_inbusy()

    def _fpi_read(self) -> int:
        self._poll_outready()
        return self.link.data_read()

    def _expect_ok(self, where: str) -> None:
        r = self._fpi_read()
        if r != RESP_OK:
            raise C2Error(f"{where}: expected {RESP_OK:#04x}, got {r:#04x}")

    def _command(self, cmd: int) -> None:
        self.link.addr_write(FPDAT_ADDR)
        self._fpi_write(cmd)

    # ---- operations ---------------------------------------------------- #
    def device_erase(self) -> None:
        self._command(CMD_DEVICE_ERASE)
        self._expect_ok("device_erase cmd")
        for b in ERASE_KEY:
            self._fpi_write(b)
        self._expect_ok("device_erase complete")

    def write_block(self, addr: int, data: bytes) -> None:
        if not (1 <= len(data) <= 256):
            raise ValueError("block length must be 1..256")
        self._command(CMD_BLOCK_WRITE)
        self._expect_ok("block_write cmd")
        self._fpi_write((addr >> 8) & 0xFF)
        self._fpi_write(addr & 0xFF)
        self._fpi_write(len(data) & 0xFF)  # 0 == 256
        self._expect_ok("block_write header")
        for b in data:
            self._fpi_write(b)
        self._expect_ok("block_write data")

    def read_block(self, addr: int, length: int) -> bytes:
        if not (1 <= length <= 256):
            raise ValueError("block length must be 1..256")
        self._command(CMD_BLOCK_READ)
        self._expect_ok("block_read cmd")
        self._fpi_write((addr >> 8) & 0xFF)
        self._fpi_write(addr & 0xFF)
        self._fpi_write(length & 0xFF)
        self._expect_ok("block_read header")
        return bytes(self._fpi_read() for _ in range(length))

    # ---- read identity / backup / diff -------------------------------- #
    def read_identity(self, device: "Efm8Device") -> "EscIdentity":
        """Read the layout tag, name, and EEPROM revision off the chip. Works
        whenever the firmware/EEPROM survived (most 'bricks' keep them); returns
        blanks for a fully erased chip."""
        m = device.flash_map
        if m is None:
            return EscIdentity("", "", None, None, None, b"")
        self._command_none()  # ensure we are mid-FPI (caller has entered prog)
        tag = self.read_block(m.layout_tag_addr, 16)
        name = self.read_block(m.name_addr, 16)
        eep = self.read_block(m.eeprom_addr, 16)

        def _ascii(b: bytes) -> str:
            return "".join(chr(c) for c in b if 32 <= c < 127).strip().strip("#")

        layout_tag = _ascii(tag)
        fw_main = eep[0] if eep[0] != 0xFF else None
        fw_sub = eep[1] if eep[1] != 0xFF else None
        layout_rev = eep[2] if eep[2] != 0xFF else None
        return EscIdentity(layout_tag, _ascii(name), fw_main, fw_sub, layout_rev, bytes(eep))

    def _command_none(self) -> None:
        # no-op hook; identity reads assume enter_programming() already ran
        pass

    def dump_flash(self, device: "Efm8Device", full: bool = False,
                   block_size: int = 128) -> bytes:
        """Read flash back as a backup image. Defaults to the used region
        (through the bootloader page); `full=True` dumps the whole device."""
        end = device.flash_size if full else device.used_size
        out = bytearray()
        addr = 0
        total = (end + block_size - 1) // block_size
        i = 0
        while addr < end:
            n = min(block_size, end - addr)
            out += self.read_block(addr, n)
            addr += n
            i += 1
            self._progress("backup", i, total)
        return bytes(out)
    def flash_image(self, img: FlashImage, block_size: int = 128,
                    verify: bool = True) -> None:
        blocks = img.blocks(block_size=block_size, skip_blank=True)
        self._progress("erase", 0, 1)
        self.device_erase()
        total = len(blocks)
        for i, blk in enumerate(blocks, 1):
            self.write_block(blk.addr, blk.data)
            self._progress("write", i, total)
        if verify:
            for i, blk in enumerate(blocks, 1):
                back = self.read_block(blk.addr, len(blk.data))
                if back != blk.data:
                    raise C2Error(
                        f"verify failed at {blk.addr:#06x}: "
                        f"wrote {blk.data[:8].hex()}..., read {back[:8].hex()}...")
                self._progress("verify", i, total)
