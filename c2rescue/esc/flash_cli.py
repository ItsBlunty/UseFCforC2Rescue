"""c2rescue ESC recovery CLI.

Ties the FC side (board_db pad resolution) to the ESC side (C2 identify, fetch
Bluejay, flash, verify). The operator picks the ESC layout target manually.

Examples:
  python -m c2rescue.esc.flash_cli list-targets --mcu H
  python -m c2rescue.esc.flash_cli simulate --target A_H_5_24_v0.21.0
  python -m c2rescue.esc.flash_cli flash --port /dev/ttyACM0 \
      --board MATEKF405TE --pins UART3 --target O_H_5_24_v0.21.0
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .catalog import (BluejayTarget, layouts_for_mcu, valid_pwms_for_mcu,
                      DEADTIMES, MCU_LETTERS)
from .devices import device_for_mcu_letter, identify_by_device_id
from .fetch import load_image_for_target, FetchError
from .flash_image import assemble
from .intelhex import parse_hex
from .simulator import SimulatedC2Link
from .programmer import C2Programmer
from .c2link import C2Error


def parse_target(s: str) -> BluejayTarget:
    parts = s.split("_")
    if len(parts) < 5:
        raise ValueError("target must be LAYOUT_MCU_DEADTIME_PWM_VERSION")
    layout, mcu, dt, pwm = parts[0], parts[1], int(parts[2]), int(parts[3])
    version = "_".join(parts[4:])
    return BluejayTarget(layout, mcu, dt, pwm, version)


def _port_index(letter: str) -> int:
    return ord(letter.upper()) - ord("A")


def resolve_pins(board_db: Path, board: str, pad_label: str):
    """Return (ck_port, ck_pin, d_port, d_pin) for a board's chosen UART pad."""
    db = json.loads(board_db.read_text())["boards"]
    if board not in db:
        raise SystemExit(f"board {board!r} not in {board_db}")
    for c in db[board]["candidates"]:
        if c["label"].upper() == pad_label.upper():
            ck, d = c["c2ck_pin"], c["c2d_pin"]  # e.g. 'PB10'
            return (_port_index(ck[1]), int(ck[2:]),
                    _port_index(d[1]), int(d[2:]), c["hazards"])
    raise SystemExit(f"pad {pad_label!r} not found for {board}; "
                     f"available: {[c['label'] for c in db[board]['candidates']]}")


def _progress(stage, i, n):
    bar = f"{stage:>6}: {i}/{n}"
    sys.stderr.write("\r" + bar + " " * 8)
    sys.stderr.flush()
    if i == n:
        sys.stderr.write("\n")


def cmd_list_targets(args):
    mcu = args.mcu.upper()
    if mcu not in MCU_LETTERS:
        raise SystemExit(f"unknown MCU letter {mcu!r} (use L/H/X)")
    print(f"MCU {mcu} = {MCU_LETTERS[mcu]}")
    print(f"  layouts:   {' '.join(layouts_for_mcu(mcu))}")
    print(f"  deadtimes: {' '.join(map(str, DEADTIMES))}")
    print(f"  pwm kHz:   {' '.join(map(str, valid_pwms_for_mcu(mcu)))}")
    print("  filename:  <LAYOUT>_<MCU>_<DEADTIME>_<PWM>_<VERSION>.hex")


def cmd_simulate(args):
    target = parse_target(args.target)
    errs = target.validate()
    if errs:
        raise SystemExit("invalid target: " + "; ".join(errs))
    device = device_for_mcu_letter(target.mcu)
    print(f"target:  {target.describe()}")
    print(f"device:  {device.name}  ({device.flash_size//1024} KB)")

    # synthesize a complete image (app + populated bootloader top page)
    bl = device.bootloader_page_addr

    def rec(addr, data, width=16):
        out = []
        for off in range(0, len(data), width):
            ch = data[off:off + width]
            a = addr + off
            body = [len(ch), (a >> 8) & 0xFF, a & 0xFF, 0, *ch]
            out.append(":" + bytes([*body, (-sum(body)) & 0xFF]).hex().upper())
        return out

    lines = rec(0, [i & 0xFF for i in range(512)]) + rec(bl, [0xA5] * 32)
    lines.append(":00000001FF")
    img = assemble(parse_hex("\n".join(lines)), device)
    print(f"image:   {len(img.image)} bytes, "
          f"{len(img.blocks())} write blocks, warnings: {img.warnings or 'none'}")

    sim = SimulatedC2Link(device_id=device.device_id or 0x32,
                          flash_size=device.flash_size)
    prog = C2Programmer(sim, progress=_progress)
    info = prog.identify()
    detected = identify_by_device_id(info.device_id)
    print(f"C2 id:   device_id={info.device_id:#04x} -> "
          f"{detected.name if detected else 'UNKNOWN'}")
    prog.enter_programming()
    prog.flash_image(img, verify=True)
    ok = bytes(sim.flash) == bytes(img.image)
    print(f"result:  flash matches image: {ok}")
    return 0 if ok else 1


def cmd_flash(args):
    from .c2link import SerialC2Link  # lazy: needs pyserial + hardware
    target = parse_target(args.target)
    if target.validate():
        raise SystemExit("invalid target: " + "; ".join(target.validate()))

    # resolve FC pads
    ck_port = ck_pin = d_port = d_pin = None
    if args.board and args.pins:
        ck_port, ck_pin, d_port, d_pin, hazards = resolve_pins(
            Path(args.board_db), args.board, args.pins)
        print(f"FC pads: {args.pins} on {args.board} -> "
              f"C2CK=P{chr(65+ck_port)}{ck_pin} C2D=P{chr(65+d_port)}{d_pin}"
              f"  hazards: {hazards or 'none'}")
        if hazards:
            print("  WARNING: chosen pad has hazards; if identify fails, "
                  "pick a different UART.")

    # load complete image
    try:
        img = load_image_for_target(target, local_path=args.hex)
    except FetchError as e:
        raise SystemExit(str(e))
    if img.warnings:
        print("ABORT: " + " ".join(img.warnings))
        raise SystemExit(2)
    print(f"image:   {target.describe()} -> {len(img.blocks())} write blocks")

    link = SerialC2Link(args.port)
    if not link.ping():
        raise SystemExit("FC firmware did not answer C2 PING on " + args.port)
    if ck_port is not None:
        link.set_pins(ck_port, ck_pin, d_port, d_pin)

    prog = C2Programmer(link, progress=_progress)
    info = prog.identify()
    detected = identify_by_device_id(info.device_id)
    expected = device_for_mcu_letter(target.mcu)
    print(f"C2 id:   device_id={info.device_id:#04x} -> "
          f"{detected.name if detected else 'UNKNOWN (proceeding on operator choice)'}")
    if detected and expected and detected is not expected:
        raise SystemExit(
            f"MCU mismatch: chip is {detected.name} but target is for "
            f"{expected.name}. Pick the matching layout/MCU.")
    try:
        prog.enter_programming()
        prog.flash_image(img, verify=True)
    except C2Error as e:
        raise SystemExit(f"FLASH FAILED: {e}")
    finally:
        link.close()
    print("DONE: ESC reflashed. Bootloader restored -> passthrough should work. "
          "Reconnect the signal line and flash your preferred firmware in the "
          "Configurator.")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="c2rescue-flash", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("list-targets", help="show valid layouts/deadtimes/pwm")
    p.add_argument("--mcu", default="H")
    p.set_defaults(func=cmd_list_targets)

    p = sub.add_parser("simulate", help="run the full flash against the simulator")
    p.add_argument("--target", required=True)
    p.set_defaults(func=cmd_simulate)

    p = sub.add_parser("flash", help="flash a real ESC via an FC over USB-serial")
    p.add_argument("--port", required=True)
    p.add_argument("--target", required=True)
    p.add_argument("--board", help="FC board_name for pad resolution")
    p.add_argument("--pins", help="UART label to use, e.g. UART3")
    p.add_argument("--board-db", default="board_db.json", dest="board_db")
    p.add_argument("--hex", help="use a local complete hex instead of fetching")
    p.set_defaults(func=cmd_flash)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
