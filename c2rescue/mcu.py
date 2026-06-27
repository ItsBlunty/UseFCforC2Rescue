"""MCU family classification.

Maps a Betaflight FC_TARGET_MCU string (e.g. "STM32F405", "STM32F7X2",
"STM32H743", "STM32G47X", "AT32F435") to:
  - a coarse family used to select a firmware hardware backend, and
  - whether that MCU can invert UART signals internally.

Why internal inversion matters for C2:
  The C2 data line (C2D) is bidirectional. An external inverter chip sitting
  inline on a UART pad is unidirectional and would break the C2 handshake.
  MCUs whose USART peripheral supports RX/TX inversion in silicon (F3, F7, H7,
  G4, AT32) do NOT need external inverter chips, so their broken-out UART pads
  are very unlikely to sit behind one. F4 USARTs lack inversion, so F4 boards
  that support inverted SBUS may have an external inverter on a specific pad --
  that pad is a hazard for C2 use.
"""
from __future__ import annotations

# Ordered longest/most-specific prefix first where it matters.
_FAMILY_RULES = [
    ("AT32F435", "AT32", True),
    ("AT32F437", "AT32", True),
    ("STM32F405", "F4", False),
    ("STM32F411", "F4", False),
    ("STM32F40", "F4", False),
    ("STM32F7X2", "F7", True),
    ("STM32F722", "F7", True),
    ("STM32F745", "F7", True),
    ("STM32F7X5", "F7", True),
    ("STM32F765", "F7", True),
    ("STM32F7", "F7", True),
    ("STM32H743", "H7", True),
    ("STM32H750", "H7", True),
    ("STM32H723", "H7", True),
    ("STM32H730", "H7", True),
    ("STM32H7", "H7", True),
    ("STM32G47", "G4", True),
    ("STM32G4", "G4", True),
    ("STM32F303", "F3", True),
    ("STM32F3", "F3", True),
    ("STM32F4", "F4", False),
]


def classify_mcu(mcu_raw: str) -> tuple[str, bool]:
    """Return (family, can_invert_internally) for a raw MCU string.

    Unknown MCUs return ("UNKNOWN", True) -- we default to assuming internal
    inversion is available so we don't over-warn; the C2 handshake validator is
    the real safety net regardless.
    """
    if not mcu_raw:
        return ("UNKNOWN", True)
    key = mcu_raw.strip().upper().replace(" ", "")
    for prefix, family, can_invert in _FAMILY_RULES:
        if key.startswith(prefix):
            return (family, can_invert)
    return ("UNKNOWN", True)
