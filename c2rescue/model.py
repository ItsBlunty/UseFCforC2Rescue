"""Normalized data model shared across parsers and candidate extraction."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Optional


@dataclass
class Uart:
    index: int                # 1..8 (LPUART encoded as 100+n, softserial as 200+n)
    kind: str                 # "UART" | "LPUART" | "SOFTSERIAL"
    tx: Optional[str] = None  # canonical pin "PA9" or None
    rx: Optional[str] = None

    @property
    def label(self) -> str:
        if self.kind == "LPUART":
            return f"LPUART{self.index - 100}"
        if self.kind == "SOFTSERIAL":
            return f"SOFTSERIAL{self.index - 200}"
        return f"UART{self.index}"

    @property
    def complete(self) -> bool:
        return bool(self.tx and self.rx)


@dataclass
class CandidatePad:
    label: str                      # e.g. "UART3"
    kind: str                       # "uart_pair"
    c2ck_pin: str                   # suggested clock pin (swappable)
    c2d_pin: str                    # suggested bidirectional data pin
    uart_index: Optional[int] = None
    hazards: list[str] = field(default_factory=list)
    score: int = 0                  # higher = more likely to be a safe/clean choice
    notes: str = ""


@dataclass
class Board:
    board_name: str
    manufacturer_id: str
    mcu: str                        # raw, e.g. "STM32F405"
    family: str                     # "F4" | "F7" | "H7" | "G4" | "AT32" | ...
    source: str                     # "config.h" | "unified"
    can_invert_internally: bool

    uarts: list[Uart] = field(default_factory=list)
    inverter_uart_indices: list[int] = field(default_factory=list)
    uart_functions: dict = field(default_factory=dict)  # {uart_index: [roles]}

    motor_pins: dict = field(default_factory=dict)       # {n: "PA9"}
    led_pins: list[str] = field(default_factory=list)
    beeper_pin: Optional[str] = None
    led_strip_pin: Optional[str] = None
    pinio_pins: list[str] = field(default_factory=list)

    candidates: list[CandidatePad] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = asdict(self)
        return d
