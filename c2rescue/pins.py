"""Pin notation handling.

Betaflight uses two pin notations across its two config formats:
  - modern config.h : "PA9"  (P + port letter + unpadded number)
  - legacy .config  : "A09"  (port letter + zero-padded number, no leading P)

Both are normalized here to a single canonical form: "PA9".
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# Accepts PA9 / A09 / pa9 / a9 etc.
_PIN_RE = re.compile(r"^P?([A-Ka-k])\s*0*([0-9]{1,2})$")


@dataclass(frozen=True)
class Pin:
    port: str  # single upper letter A..K
    num: int   # 0..15

    @property
    def canonical(self) -> str:
        return f"P{self.port}{self.num}"

    def __str__(self) -> str:  # pragma: no cover - convenience
        return self.canonical


def parse_pin(token: str) -> Pin | None:
    """Parse a pin token in either Betaflight notation. Returns None if not a pin.

    'NONE' / 'None' / empty are treated as "no pin" -> None.
    """
    if token is None:
        return None
    t = token.strip()
    if not t or t.upper() == "NONE":
        return None
    m = _PIN_RE.match(t)
    if not m:
        return None
    port = m.group(1).upper()
    num = int(m.group(2))
    if num > 15:  # STM32 ports have pins 0..15
        return None
    return Pin(port=port, num=num)


def canonical(token: str) -> str | None:
    """Convenience: token -> canonical string ('PA9') or None."""
    p = parse_pin(token)
    return p.canonical if p else None
