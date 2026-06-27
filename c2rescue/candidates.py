"""Candidate C2 pad extraction.

C2 needs two GPIO lines: C2CK (clock) and C2D (bidirectional data). A UART's
TX+RX pads are the natural pair -- they are adjacent, silkscreen-labeled
(Tn/Rn), and broken out. So each UART with both pins becomes one candidate
pad-pair. Hazard flags and a score let the host present the safest options
first. C2CK/C2D assignment to TX/RX is arbitrary (both are reconfigured as
plain GPIO by the firmware) and may be swapped if a handshake fails.
"""
from __future__ import annotations

from .model import Board, CandidatePad

BASE_SCORE = 100
PENALTY_EXTERNAL_INVERTER = 80   # explicit inverter chip on this UART -> avoid
PENALTY_SBUS_INVERT_RISK = 30    # F4 SERIALRX UART: may have an inverter
PENALTY_ASSIGNED_ROLE = 12       # per default role (likely wired/occupied)
PENALTY_LPUART = 5               # LPUART pads sometimes less conveniently exposed


def build_candidates(board: Board) -> None:
    """Populate board.candidates in-place, best-first."""
    cands: list[CandidatePad] = []
    inverter_set = set(board.inverter_uart_indices)

    for u in board.uarts:
        if not u.complete:
            continue  # need both pads for a pair
        hazards: list[str] = []
        score = BASE_SCORE

        if u.index in inverter_set:
            hazards.append("external_inverter")
            score -= PENALTY_EXTERNAL_INVERTER

        roles = board.uart_functions.get(u.index, [])
        if roles:
            hazards.append("assigned:" + ",".join(roles))
            score -= PENALTY_ASSIGNED_ROLE * len(roles)

        # F4 (no internal inversion) + this UART is the serial-RX port:
        # an external SBUS inverter may sit on it even without an explicit
        # INVERTER define, so flag a lower-confidence risk.
        if (not board.can_invert_internally
                and "external_inverter" not in hazards
                and "SERIALRX" in roles):
            hazards.append("possible_sbus_inverter")
            score -= PENALTY_SBUS_INVERT_RISK

        if u.kind == "LPUART":
            score -= PENALTY_LPUART

        note = "TX->C2CK, RX->C2D (swappable). "
        if not hazards:
            note += "No known hazards; clean pad pair."
        else:
            note += "Review hazards before use."

        cands.append(CandidatePad(
            label=u.label,
            kind="uart_pair",
            c2ck_pin=u.tx,
            c2d_pin=u.rx,
            uart_index=u.index,
            hazards=hazards,
            score=score,
            notes=note,
        ))

    cands.sort(key=lambda c: (-c.score, c.label))
    board.candidates = cands


def spare_gpio_pool(board: Board) -> list[str]:
    """Single GPIO pads (not auto-paired) the host could offer for manual
    pairing if no UART pair is usable: LEDs, beeper, LED strip, PINIO, and any
    motor outputs beyond the first four (often broken out on AIO boards)."""
    pool: list[str] = []
    pool.extend(board.led_pins)
    if board.beeper_pin:
        pool.append(board.beeper_pin)
    if board.led_strip_pin:
        pool.append(board.led_strip_pin)
    pool.extend(board.pinio_pins)
    for n, p in sorted(board.motor_pins.items()):
        if n > 4:
            pool.append(p)
    # dedupe, preserve order
    seen, out = set(), []
    for p in pool:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out
