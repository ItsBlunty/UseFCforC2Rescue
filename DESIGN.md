# c2rescue — design (v1)

Recover a bricked BLHeli_S / Bluejay ESC by turning a flight controller into an
EFM8 **C2** programmer. No external programmer, no purchased tool: the FC
self-flashes custom firmware over USB DFU, then bit-bangs C2 on two spare pads
to reflash the dead ESC.

## Why C2

A "bricked" BLHeli_S ESC has a corrupted bootloader, so the normal one-wire
passthrough the Configurator uses can't reach it. The EFM8's **C2 debug
interface** (C2CK + C2D) is a hardware-level path that works on a wiped chip —
the same thing a dedicated programmer uses. An FC's 3.3 V GPIO can drive it.

## v1 scope (decided)

- **Speak C2 directly.** A self-contained EFM8 C2 host flasher (AN127), not an
  emulation of BLHeliSuite's 4-way interface.
- **Flash a complete Bluejay image** for the chosen target. This restores the
  bootloader, so passthrough works again; the operator then picks final firmware
  in the Configurator the normal way. (Integrating firmware choice is v2/v3.)
- **Operator picks the ESC layout manually.** The layout (PCB FET pin mapping)
  cannot be read off a wiped chip. The MCU letter is implied by the chosen
  target and cross-checked against the C2 device id.

## The two-axis target problem

A Bluejay/BLHeli_S target encodes two independent things:

```
   O_H_5_24_v0.21.0.hex
   │ │ │  │   └ version
   │ │ │  └ PWM kHz (24/48/96)
   │ │ └ deadtime
   │ └ MCU letter:  L=BB10(BB1)  H=BB21(BB2)  X=BB51   ← auto-detectable over C2
   └ layout letter (PCB FET mapping)                   ← NOT readable from chip
```

- **MCU** ← read the C2 **device id** (`0x30` BB1, `0x32` BB21, `0x34` BB3;
  BB51 TBD). Auto-detected, used as a safety cross-check.
- **Layout** ← operator selects. Wrong layout still flashes a valid *bootloader*
  (the bootloader is layout-independent), so passthrough is restored regardless;
  only motor drive depends on layout, and the operator reflashes the correct
  firmware via the Configurator afterwards anyway. This makes v1 robust to an
  imperfect layout guess.

## Flash map and the bootloader (corrected finding)

Bluejay/BLHeli_S place the BLHeli **bootloader at `CSEG_BOOT_START`**, which is
`0x1C00` for BB1/BB21 (and `0xF000` for BB51) — *not* the top of physical flash.
The firmware only uses `0x0000`–`0x1E00` even on the 16 KB BB21; the upper half
is unused. Identity lives just below the bootloader:

```
0x0000  app/vectors
0x1A00  CSEG_EEPROM       settings + FW main/sub revision  (version)
0x1A40  CSEG_LAYOUT_TAG   ascii "#<LAYOUT>_<MCU>_<DT>#"     (target)
0x1A60  CSEG_NAME         firmware name
0x1C00  CSEG_BOOT_START   BLHeli bootloader (one 512 B page)
0x1E00  (end of used region)
```

Two consequences:

1. **The written image must populate the bootloader page** or passthrough won't
   come back. Checked at the correct address, **all 583 committed BLHeli_S hexes
   *do* contain the bootloader** (an earlier survey that read the top-of-16 KB
   page was wrong). `assemble()` now checks `CSEG_BOOT_START`, and still refuses
   a genuinely app-only image.
2. **The layout tag is readable off the chip** at `0x1A40` (e.g. `#O_H_5#`), and
   the version at `0x1A00`. So unless the chip is fully wiped, the tool reads the
   exact target and **auto-fills the layout** — largely dissolving the
   manual-layout problem. The operator only chooses manually for a wiped chip.

## FC-prep flow (Betaflight side)

Getting the c2rescue firmware onto the FC is a non-destructive, scripted use of
the Betaflight CLI, then a DFU flash:

1. Connect, enter CLI (`#`).
2. `version` → pull target + firmware version (board, MCU).
3. `diff all` + `dump all` → save the operator's config backup.
4. `bl` → reboot into the STM32 ROM DFU bootloader.
5. DFU-flash the c2rescue firmware (`dfu-util` or Configurator "Load Firmware
   [Local]"). *(The flashable binary is the remaining hardware-side build.)*

After recovery, the operator DFU-flashes Betaflight back and pastes the saved
`diff all` into the CLI to restore their setup.

## Web app

`webapp/c2rescue.html` is a standalone, simulator-first bench tool with the full
two-phase flow:

- **Phase 1 — prep the FC.** Connect over Web Serial, run `version` / `diff all`
  / `dump all` (config backup), `bl` into DFU, then **flash the c2rescue firmware
  over WebUSB DFU** (DfuSe — the same path Configurator uses). A compiled
  `c2rescue_f405.hex` is embedded, so it's one click on an F405 board in DFU.
- **Phase 2 — recover the ESC.** Identify, read on-chip identity, back up, diff,
  erase, write, verify, with a live flash-map view.

Simulator mode runs the whole thing with no hardware (validated headless:
identify, identity read, backup, byte-exact erase/write/verify; plus the
embedded firmware parses and segments for DFU). Hardware mode needs Chrome/Edge.

## Firmware (now builds to a real binary)

`firmware/f405/` builds `c2_core.c` + `protocol.c` + `port_stm32f4.c` against
TinyUSB (USB CDC) and STM32F4 CMSIS into a DFU-flashable `.hex` (~13 KB, builds
clean with `arm-none-eabi-gcc`). It is **not yet hardware-verified**: USB
enumeration and C2 bit timing need a real board + scope, and the clock tree
assumes an 8 MHz HSE crystal. This is the remaining bring-up work; everything
that can be validated without the board is.

## Architecture

```
            ┌──────────────────────── host (Python) ────────────────────────┐
  board_db  │  catalog ─ devices ─ intelhex ─ flash_image ─ fetch            │
  (Stage 1) │            │                         │                          │
            │       C2Programmer (AN127 sequence) ─┴─ FlashImage              │
            │            │                                                     │
            │        C2Link (abstract)                                         │
            │         ├── SimulatedC2Link  (software EFM8, for tests)          │
            │         └── SerialC2Link ────── USB CDC ──┐                      │
            └───────────────────────────────────────────┼──────────────────────┘
                                                         │
            ┌───────────────────── FC firmware (C) ──────┼───────────────────┐
            │   protocol.c (wire dispatch) ── c2_core.c (C2 bit-bang)         │
            │                                   └ c2_gpio.h ─ port_<mcu>.c    │
            └─────────────────────────────────── C2CK / C2D ──┐               │
                                                              ESC EFM8 (C2)
```

The AN127 flash logic lives in **host Python** (testable, easy to revise); only
the timing-critical C2 line toggling lives on the FC. The boundary is the five
C2 register primitives.

## Wire protocol (host ↔ FC)

One opcode byte + args; reply is a status byte (`0x00` OK) + optional data.

| Opcode | Name | Args | Reply |
|--------|------|------|-------|
| `0x10` | PING | — | `00 'C' '2'` |
| `0x20` | SET_PINS | ck_port, ck_pin, d_port, d_pin | `00` |
| `0x01` | RESET | — | `00` |
| `0x02` | ADDR_WRITE | byte | `00` |
| `0x03` | ADDR_READ | — | `00` byte |
| `0x04` | DATA_WRITE | byte | `00` |
| `0x05` | DATA_READ | — | `00` byte |

Ports are 0-based GPIO banks (A=0…); pins 0–15.

## AN127 flash sequence (host side)

1. **Identify** — reset; read C2 register `0x00` (device id), `0x01` (rev).
2. **Enter programming** — `addr=FPCTL(0x02)`; write `0x02,0x04,0x01`; wait >20 ms.
3. **Device erase** — FPDAT cmd `0x03`, expect `0x0D`; key `0xDE,0xAD,0xA5`;
   expect `0x0D`.
4. **Block write** (≤256 B, page-aligned) — cmd `0x07`; `0x0D`; addr hi/lo, len;
   `0x0D`; data bytes; `0x0D`.
5. **Block read / verify** — cmd `0x06`; `0x0D`; addr hi/lo, len; `0x0D`; read
   data. Host verifies every written block.

FPDAT register at C2 `0xB4`; status bits `INBUSY=0x02`, `OUTREADY=0x01`;
`RESP_OK=0x0D`; flash page 512 B. Constants centralised in `programmer.py` /
`devices.py`; flagged for scope verification at bring-up.

## What's tested in software vs. needs hardware

**Validated here (no hardware):**
- Intel HEX parser on all 583 real BLHeli_S hexes (0 errors).
- Image assembly: padding, page-aligned block split, oversize reject,
  bootloader-presence guard (caught a real app-only hex).
- Full AN127 flash **end-to-end against a software EFM8** (identify → erase →
  write → verify), byte-exact, for BB21 (16 K) and BB1 (8 K).
- FC firmware `protocol.c` dispatcher: native test vs. a register-level EFM8
  mock, full sequence, 10/10.

**Needs hardware bring-up** (see `firmware/README.md` checklist):
- C2 bit timing/framing on a scope.
- EFM8BB51 C2 device id (fill into `devices.py`).
- FPDAT handshake constants / erase key against real silicon.
- A verify-passing run on a *spare* ESC before trusting a bricked one.

## Roadmap

- **v1** — restore via complete Bluejay image; manual layout; manual reflash
  afterwards in the Configurator.
- **v2/v3** — integrate firmware/layout choice; auto-suggest layout from ESC
  model database; optional bootloader-only "safe restore" (leave app erased so a
  wrong layout can't drive motors); per-family FC backends beyond F4.
