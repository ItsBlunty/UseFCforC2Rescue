"""Bluejay target taxonomy and release-asset resolution.

A Bluejay build is identified by (layout, mcu, deadtime, pwm, version) and the
release hex file is named:

    <LAYOUT>_<MCU>_<DEADTIME>_<PWM>_<VERSION>.hex      e.g.  O_H_5_24_v0.21.hex

Taxonomy is taken verbatim from the Bluejay Makefile:
    LAYOUTS   (MCU H / BB21) = A B C D E F G H I J K L M N O P Q R S T U V W Z
    LAYOUTS_X (MCU X / BB51) = A B C D E
    MCUS = H        MCUS_X = X        (L/BB10 deprecated)
    DEADTIMES = 0 5 10 15 20 25 30 40 50 70 90 120
    PWM_FREQS = 24 48 96      (96 not built for L/BB10)

The operator selects the layout manually (the ESC's pin/FET mapping cannot be
read off a wiped chip). The MCU letter is implied by the chosen target and is
cross-checked against the C2-detected device id.
"""
from __future__ import annotations

from dataclasses import dataclass

LAYOUTS_H = list("ABCDEFGHIJKLMNOPQRSTUVWZ")
LAYOUTS_X = list("ABCDE")
LAYOUTS_L = list("ABCDEFGHIJKLMNOPQRSTUVWZ")  # legacy, manual builds only
DEADTIMES = [0, 5, 10, 15, 20, 25, 30, 40, 50, 70, 90, 120]
PWM_FREQS = [24, 48, 96]

MCU_LETTERS = {"L": "EFM8BB1 (BB10)", "H": "EFM8BB2 (BB21)", "X": "EFM8BB51"}

# Default release repo for fetching prebuilt hex files.
DEFAULT_REPO = "bird-sanctuary/bluejay"


def layouts_for_mcu(mcu: str) -> list[str]:
    mcu = mcu.upper()
    if mcu == "X":
        return LAYOUTS_X
    if mcu == "L":
        return LAYOUTS_L
    return LAYOUTS_H


def valid_pwms_for_mcu(mcu: str) -> list[int]:
    # 96 kHz is not built for BB10 (L)
    return [p for p in PWM_FREQS if not (mcu.upper() == "L" and p == 96)]


@dataclass(frozen=True)
class BluejayTarget:
    layout: str
    mcu: str          # 'L' | 'H' | 'X'
    deadtime: int
    pwm: int
    version: str      # e.g. "v0.21"

    def validate(self) -> list[str]:
        errs = []
        if self.layout.upper() not in layouts_for_mcu(self.mcu):
            errs.append(f"layout {self.layout!r} invalid for MCU {self.mcu!r}")
        if self.deadtime not in DEADTIMES:
            errs.append(f"deadtime {self.deadtime} not in {DEADTIMES}")
        if self.pwm not in valid_pwms_for_mcu(self.mcu):
            errs.append(f"pwm {self.pwm} invalid for MCU {self.mcu!r}")
        if self.mcu.upper() not in MCU_LETTERS:
            errs.append(f"unknown MCU letter {self.mcu!r}")
        return errs

    @property
    def filename(self) -> str:
        return (f"{self.layout.upper()}_{self.mcu.upper()}_{self.deadtime}"
                f"_{self.pwm}_{self.version}.hex")

    def release_url(self, repo: str = DEFAULT_REPO) -> str:
        return (f"https://github.com/{repo}/releases/download/"
                f"{self.version}/{self.filename}")

    def describe(self) -> str:
        return (f"{self.filename}  "
                f"[layout {self.layout.upper()}, {MCU_LETTERS.get(self.mcu.upper(),'?')}, "
                f"deadtime {self.deadtime}, {self.pwm}kHz]")
