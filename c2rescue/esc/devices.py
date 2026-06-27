"""EFM8 device catalog: C2 identification + flash geometry.

C2 Device ID values are from Silabs AN127 (Flash Programming via the C2
Interface). The ID is read from C2 register address 0x00 after reset.

  EFM8BB1  (BusyBee1, "BB10")  device_id 0x30   8 KB flash   Bluejay MCU 'L'
  EFM8BB2  (BusyBee2, "BB21")  device_id 0x32  16 KB flash   Bluejay MCU 'H'
  EFM8BB3                       device_id 0x34            (not a Bluejay target)
  EFM8BB51 (BusyBee5.1)        device_id  TODO  16 KB flash   Bluejay MCU 'X'

NOTE: the EFM8BB51 C2 device-id value is not yet confirmed from a primary
source here and must be verified on hardware / from the BB51 datasheet before
relying on auto-detection for BB51. Because the operator selects the Bluejay
target manually (which encodes the MCU letter), identification is a
cross-check, not a hard requirement -- an unknown ID is non-fatal.

All EFM8BB parts use a 512-byte flash page and expose the Flash Programming
Data register (FPDAT) at C2 address 0xB4.
"""
from __future__ import annotations

from dataclasses import dataclass

FPDAT_ADDR = 0xB4          # FPDAT C2 address for EFM8BB family (AN127)
FPCTL_ADDR = 0x02          # FPCTL C2 address
FLASH_PAGE_SIZE = 512      # bytes, EFM8BB
C2_DEVICEID_REG = 0x00     # C2 register address holding the device id
C2_REVID_REG = 0x01        # C2 register address holding the revision id


@dataclass(frozen=True)
class FlashMap:
    """Bluejay/BLHeli_S code-segment addresses (from Bluejay Codespace.asm)."""
    boot_addr: int        # CSEG_BOOT_START - BLHeli bootloader page
    eeprom_addr: int      # CSEG_EEPROM     - settings + FW revision
    layout_tag_addr: int  # CSEG_LAYOUT_TAG - "#<LAYOUT>_<MCU>_<DT>#" ascii
    mcu_tag_addr: int     # CSEG_MCU_TAG
    name_addr: int        # CSEG_NAME       - firmware name ascii


# BB1 & BB21 share one map; BB51 uses another (high bootloader address).
MAP_BB1_BB21 = FlashMap(0x1C00, 0x1A00, 0x1A40, 0x1A50, 0x1A60)
MAP_BB51 = FlashMap(0xF000, 0x3000, 0x3040, 0x3050, 0x3060)


@dataclass(frozen=True)
class Efm8Device:
    name: str
    device_id: int | None     # C2 device id (None = not yet catalogued)
    flash_size: int           # bytes (physical)
    bluejay_mcu: str | None   # 'L' | 'H' | 'X'  (None = not a Bluejay target)
    special_memory_map: bool  # AN127 "-m" devices (BB2 has special pages)
    flash_map: FlashMap | None = None
    note: str = ""

    @property
    def page_size(self) -> int:
        return FLASH_PAGE_SIZE

    @property
    def num_pages(self) -> int:
        return self.flash_size // FLASH_PAGE_SIZE

    @property
    def bootloader_page_addr(self) -> int:
        """Address of the BLHeli bootloader page (NOT necessarily top of flash;
        Bluejay places it at CSEG_BOOT_START)."""
        return self.flash_map.boot_addr if self.flash_map else self.flash_size - FLASH_PAGE_SIZE

    @property
    def used_size(self) -> int:
        """Highest meaningful address + 1 (end of the bootloader page). The
        firmware does not use flash above this even on larger parts."""
        if self.flash_map:
            return min(self.flash_map.boot_addr + FLASH_PAGE_SIZE, self.flash_size)
        return self.flash_size


# Keyed by a short tag. Ordered for stable iteration.
DEVICES: dict[str, Efm8Device] = {
    "BB1": Efm8Device("EFM8BB1 (BB10)", 0x30, 8 * 1024, "L", False, MAP_BB1_BB21,
                      "Deprecated in Bluejay (last release 0.18.1)."),
    "BB2": Efm8Device("EFM8BB2 (BB21)", 0x32, 16 * 1024, "H", True, MAP_BB1_BB21,
                      "~99% of BLHeli_S ESCs."),
    "BB3": Efm8Device("EFM8BB3", 0x34, 16 * 1024, None, False, None,
                      "Identifiable but not a Bluejay ESC target."),
    "BB51": Efm8Device("EFM8BB51", None, 16 * 1024, "X", False, MAP_BB51,
                       "device_id + flash map UNVERIFIED - confirm before trusting."),
}

_BY_ID = {d.device_id: d for d in DEVICES.values() if d.device_id is not None}
_BY_MCU = {d.bluejay_mcu: d for d in DEVICES.values() if d.bluejay_mcu}


def identify_by_device_id(device_id: int) -> Efm8Device | None:
    return _BY_ID.get(device_id)


def device_for_mcu_letter(letter: str) -> Efm8Device | None:
    return _BY_MCU.get(letter.upper())
