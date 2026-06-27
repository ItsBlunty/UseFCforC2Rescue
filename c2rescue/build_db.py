"""Build the normalized board database from cloned Betaflight repos.

Usage:
  python -m c2rescue.build_db --config-repo ./bf_config --unified-repo ./bf_unified \
      --out board_db.json
  python -m c2rescue.build_db --out board_db.json --board MATEKF405TE   # inspect one
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .parsers import parse_config_h, parse_unified
from .candidates import build_candidates, spare_gpio_pool
from .model import Board


def _iter_config_h(root: Path):
    for p in sorted(root.glob("configs/*/config.h")):
        yield p


def _iter_unified(root: Path):
    for p in sorted(root.glob("configs/default/*.config")):
        yield p


def load_all(config_repo: Path | None, unified_repo: Path | None) -> dict[str, Board]:
    """Return {board_name: Board}. Modern config.h wins over legacy on conflict."""
    boards: dict[str, Board] = {}
    legacy_only = 0
    modern = 0

    if config_repo:
        for p in _iter_config_h(config_repo):
            try:
                b = parse_config_h(p.read_text(errors="replace"), "config.h")
            except Exception as e:  # keep going; report at end
                print(f"  ! config.h parse error {p.name}: {e}", file=sys.stderr)
                continue
            if b:
                build_candidates(b)
                boards[b.board_name] = b
                modern += 1

    if unified_repo:
        for p in _iter_unified(unified_repo):
            try:
                b = parse_unified(p.read_text(errors="replace"), "unified")
            except Exception as e:
                print(f"  ! unified parse error {p.name}: {e}", file=sys.stderr)
                continue
            if not b:
                continue
            if b.board_name in boards:
                continue  # modern config.h already covers it
            build_candidates(b)
            boards[b.board_name] = b
            legacy_only += 1

    print(f"  parsed {modern} modern + {legacy_only} legacy-only "
          f"= {len(boards)} unique boards", file=sys.stderr)
    return boards


def serialize(boards: dict[str, Board]) -> dict:
    out = {"boards": {}}
    for name, b in boards.items():
        d = b.to_dict()
        d["spare_gpio"] = spare_gpio_pool(b)
        out["boards"][name] = d
    return out


def print_board(b: Board) -> None:
    print(f"\n{b.board_name}  [{b.mcu} / family {b.family}]  via {b.source}")
    print(f"  manufacturer: {b.manufacturer_id}   "
          f"internal UART inversion: {b.can_invert_internally}")
    print(f"  UARTs: {len(b.uarts)}   candidate pad-pairs: {len(b.candidates)}")
    print("  --- C2 pad candidates (best first) ---")
    for c in b.candidates:
        haz = ", ".join(c.hazards) if c.hazards else "none"
        print(f"   [{c.score:4d}] {c.label:>11}  "
              f"C2CK={c.c2ck_pin:>4}  C2D={c.c2d_pin:>4}   hazards: {haz}")
    pool = spare_gpio_pool(b)
    if pool:
        print(f"  spare single GPIO (manual pairing): {', '.join(pool)}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Build c2rescue board database.")
    ap.add_argument("--config-repo", type=Path, default=Path("bf_config"))
    ap.add_argument("--unified-repo", type=Path, default=Path("bf_unified"))
    ap.add_argument("--out", type=Path, default=Path("board_db.json"))
    ap.add_argument("--board", type=str, default=None,
                    help="print one board's candidates instead of writing DB")
    args = ap.parse_args(argv)

    cfg = args.config_repo if args.config_repo.exists() else None
    uni = args.unified_repo if args.unified_repo.exists() else None
    if not cfg and not uni:
        print("No repos found. Clone betaflight/config and "
              "betaflight/unified-targets first.", file=sys.stderr)
        return 2

    boards = load_all(cfg, uni)

    if args.board:
        b = boards.get(args.board)
        if not b:
            print(f"Board '{args.board}' not found.", file=sys.stderr)
            return 1
        print_board(b)
        return 0

    payload = serialize(boards)
    args.out.write_text(json.dumps(payload, indent=2))
    print(f"  wrote {args.out} ({args.out.stat().st_size // 1024} KB)",
          file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
