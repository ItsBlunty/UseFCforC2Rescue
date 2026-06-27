"""Assemble a writable flash image from a parsed Intel HEX.

Produces a padded byte image sized to the device flash, split into write blocks
the C2 programmer can stream, and runs sanity checks (image fits, bootloader
top-page populated).
"""
from __future__ import annotations

from dataclasses import dataclass

from .devices import Efm8Device
from .intelhex import SparseMemory


@dataclass
class WriteBlock:
    addr: int
    data: bytes


@dataclass
class FlashImage:
    device: Efm8Device
    image: bytearray          # full flash, 0xFF-padded
    used_min: int
    used_max: int
    warnings: list[str]

    def blocks(self, block_size: int = 128, skip_blank: bool = True) -> list[WriteBlock]:
        """Split into <=block_size chunks aligned so a block never crosses a
        flash page boundary. Optionally skip all-0xFF (blank) blocks since a
        device-erased chip is already 0xFF there."""
        page = self.device.page_size
        out: list[WriteBlock] = []
        addr = 0
        n = len(self.image)
        while addr < n:
            page_end = ((addr // page) + 1) * page
            end = min(addr + block_size, page_end, n)
            chunk = bytes(self.image[addr:end])
            if not (skip_blank and all(b == 0xFF for b in chunk)):
                out.append(WriteBlock(addr, chunk))
            addr = end
        return out


def assemble(mem: SparseMemory, device: Efm8Device) -> FlashImage:
    warnings: list[str] = []
    if len(mem) == 0:
        raise ValueError("hex contains no data")

    lo, hi = mem.min_addr, mem.max_addr
    if hi >= device.flash_size:
        raise ValueError(
            f"hex extends to {hi:#06x} but {device.name} flash is "
            f"{device.flash_size} bytes ({device.flash_size - 1:#06x} max). "
            f"Wrong MCU target?")

    image = mem.to_padded(0, device.flash_size, fill=0xFF)

    # The BLHeli bootloader occupies the top flash page; a complete Bluejay
    # image must populate it. If that page is blank, passthrough won't be
    # restored -- flag it loudly.
    bl = device.bootloader_page_addr
    top_page = image[bl:bl + device.page_size]
    if all(b == 0xFF for b in top_page):
        warnings.append(
            f"top flash page ({bl:#06x}) is blank: this image has no "
            f"bootloader, so passthrough will NOT be restored. Use a complete "
            f"Bluejay release hex, not an app-only build.")

    return FlashImage(device=device, image=image, used_min=lo, used_max=hi,
                      warnings=warnings)
