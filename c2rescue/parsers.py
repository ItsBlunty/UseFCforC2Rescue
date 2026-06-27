"""Parsers for the two Betaflight target data formats.

parse_config_h  -> modern  betaflight/config            (configs/<BOARD>/config.h)
parse_unified   -> legacy  betaflight/unified-targets   (configs/default/*.config)

Both produce a partially-populated Board (without candidates; those are added by
the candidates module).
"""
from __future__ import annotations

import re
from typing import Optional

from .pins import canonical
from .mcu import classify_mcu
from .model import Board, Uart


# --------------------------------------------------------------------------- #
# modern config.h
# --------------------------------------------------------------------------- #

_DEFINE_RE = re.compile(r"^\s*#define\s+(\S+)\s*(.*?)\s*$")
_UART_PIN_RE = re.compile(r"^(LPUART|UART|SOFTSERIAL)(\d+)_(TX|RX)_PIN$")
_MOTOR_RE = re.compile(r"^MOTOR(\d+)_PIN$")
_LED_RE = re.compile(r"^LED(\d+)_PIN$")
_PINIO_RE = re.compile(r"^PINIO(\d+)_PIN$")
_INVERTER_RE = re.compile(r"^INVERTER_PIN_(?:LP)?UART(\d+)$")
_SERIAL_PORT_RE = re.compile(r"SERIAL_PORT_(LP)?(?:US?ART)(\d+)")

# config defines whose value points at a UART -> the role that UART plays
_ROLE_DEFINES = {
    "SERIALRX_UART": "SERIALRX",
    "VTX_SMARTAUDIO_UART": "SMARTAUDIO",
    "VTX_TRAMP_UART": "TRAMP",
    "ESC_SENSOR_UART": "ESC_SENSOR",
    "GPS_UART": "GPS",
    "MSP_UART": "MSP",
}


def _uart_key(kind: str, n: int) -> int:
    return {"UART": 0, "LPUART": 100, "SOFTSERIAL": 200}[kind] + n


def parse_config_h(text: str, source_name: str = "config.h") -> Optional[Board]:
    defines: dict[str, str] = {}
    for line in text.splitlines():
        m = _DEFINE_RE.match(line)
        if not m:
            continue
        key, val = m.group(1), m.group(2)
        # union semantics across #ifdef branches: first definition wins
        defines.setdefault(key, val)

    mcu_raw = defines.get("FC_TARGET_MCU", "").strip()
    board_name = defines.get("BOARD_NAME", "").strip()
    if not board_name:
        return None
    family, can_invert = classify_mcu(mcu_raw)

    board = Board(
        board_name=board_name,
        manufacturer_id=defines.get("MANUFACTURER_ID", "").strip(),
        mcu=mcu_raw,
        family=family,
        source=source_name,
        can_invert_internally=can_invert,
    )

    uarts: dict[int, Uart] = {}

    def get_uart(kind: str, n: int) -> Uart:
        k = _uart_key(kind, n)
        if k not in uarts:
            uarts[k] = Uart(index=k, kind=kind)
        return uarts[k]

    for key, val in defines.items():
        mu = _UART_PIN_RE.match(key)
        if mu:
            kind, n, side = mu.group(1), int(mu.group(2)), mu.group(3)
            u = get_uart(kind, n)
            pin = canonical(val)
            if side == "TX":
                u.tx = pin
            else:
                u.rx = pin
            continue
        mm = _MOTOR_RE.match(key)
        if mm:
            p = canonical(val)
            if p:
                board.motor_pins[int(mm.group(1))] = p
            continue
        ml = _LED_RE.match(key)
        if ml:
            p = canonical(val)
            if p:
                board.led_pins.append(p)
            continue
        mp = _PINIO_RE.match(key)
        if mp:
            p = canonical(val)
            if p:
                board.pinio_pins.append(p)
            continue
        mi = _INVERTER_RE.match(key)
        if mi:
            board.inverter_uart_indices.append(_uart_key("UART", int(mi.group(1))))
            continue
        if key == "BEEPER_PIN":
            board.beeper_pin = canonical(val)
        elif key == "LED_STRIP_PIN":
            board.led_strip_pin = canonical(val)
        elif key in _ROLE_DEFINES:
            ms = _SERIAL_PORT_RE.search(val)
            if ms:
                is_lp = ms.group(1) == "LP"
                n = int(ms.group(2))
                k = _uart_key("LPUART" if is_lp else "UART", n)
                board.uart_functions.setdefault(k, []).append(_ROLE_DEFINES[key])

    board.uarts = [uarts[k] for k in sorted(uarts)]
    board.inverter_uart_indices = sorted(set(board.inverter_uart_indices))
    return board


# --------------------------------------------------------------------------- #
# legacy unified .config
# --------------------------------------------------------------------------- #

_HEADER_MCU_RE = re.compile(r"#\s*Betaflight\s*/\s*(\S+)")
_RES_RE = re.compile(r"^\s*resource\s+(\S+)\s+(\d+)\s+(\S+)", re.IGNORECASE)
_KV_RE = re.compile(r"^\s*(board_name|manufacturer_id)\s+(\S+)", re.IGNORECASE)


def parse_unified(text: str, source_name: str = "unified") -> Optional[Board]:
    mcu_raw = ""
    board_name = ""
    manufacturer_id = ""

    serial_tx: dict[int, str] = {}
    serial_rx: dict[int, str] = {}
    motor_pins: dict[int, str] = {}
    led_pins: list[str] = []
    pinio_pins: list[str] = []
    inverter_idx: list[int] = []
    beeper_pin = None
    led_strip_pin = None

    for line in text.splitlines():
        if not mcu_raw:
            mh = _HEADER_MCU_RE.search(line)
            if mh:
                mcu_raw = mh.group(1)
        mkv = _KV_RE.match(line)
        if mkv:
            if mkv.group(1).lower() == "board_name":
                board_name = mkv.group(2)
            else:
                manufacturer_id = mkv.group(2)
            continue
        mr = _RES_RE.match(line)
        if not mr:
            continue
        res, idx, pin_tok = mr.group(1).upper(), int(mr.group(2)), mr.group(3)
        p = canonical(pin_tok)
        if res == "SERIAL_TX" and p:
            serial_tx[idx] = p
        elif res == "SERIAL_RX" and p:
            serial_rx[idx] = p
        elif res == "MOTOR" and p:
            motor_pins[idx] = p
        elif res == "LED" and p:
            led_pins.append(p)
        elif res == "LED_STRIP" and p:
            led_strip_pin = p
        elif res == "BEEPER" and p:
            beeper_pin = p
        elif res == "PINIO" and p:
            pinio_pins.append(p)
        elif res == "INVERTER":
            inverter_idx.append(_uart_key("UART", idx))

    if not board_name:
        return None
    family, can_invert = classify_mcu(mcu_raw)

    uarts: list[Uart] = []
    for idx in sorted(set(serial_tx) | set(serial_rx)):
        uarts.append(
            Uart(index=_uart_key("UART", idx), kind="UART",
                 tx=serial_tx.get(idx), rx=serial_rx.get(idx))
        )

    return Board(
        board_name=board_name,
        manufacturer_id=manufacturer_id,
        mcu=mcu_raw,
        family=family,
        source=source_name,
        can_invert_internally=can_invert,
        uarts=uarts,
        inverter_uart_indices=sorted(set(inverter_idx)),
        motor_pins=motor_pins,
        led_pins=led_pins,
        beeper_pin=beeper_pin,
        led_strip_pin=led_strip_pin,
        pinio_pins=pinio_pins,
    )
