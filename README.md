# C2Rescue

**Turn a drone flight controller into an EFM8 C2 programmer to rescue a bricked
BLHeli_S / Bluejay ESC — no dedicated programmer to buy.**

A "bricked" ESC has a corrupted bootloader, so the normal one-wire passthrough in
Betaflight Configurator can't reach it. **C2** (C2CK clock + C2D data, 3.3 V) is the
EFM8's hardware debug interface and works even on wiped flash — the same path a
dedicated programmer uses. C2Rescue flashes small custom firmware onto an FC over USB
DFU, and that firmware bit-bangs C2 on two spare UART pads. The recovery tool is
"free": you already own the flight controller.

## Status

Hardware-confirmed on a **LUX F4 OSD (STM32F405)** reading a real **EFM8BB21** ESC
over C2 (device id `0x32`). The Python flash pipeline is byte-exact in simulation
(13/13 tests, parses all 583 committed BLHeli_S hexes); full on-hardware
erase/write/verify is the current bring-up step. Treat it as **beta — test on a
spare ESC before a bricked one.**

## Quick start (web app)

1. Open **`c2rescue.html`** in **Chrome or Edge** (Web Serial / WebUSB; Firefox and
   Safari can't do it). It runs standalone — no install, no server.
2. **Phase 1 — prep the FC:** back up your Betaflight config (`diff all`), reboot to
   DFU, and flash the embedded C2Rescue firmware (or `c2rescue_f405.hex` via
   `dfu-util` / Configurator → Load Firmware [Local]). On Windows the STM32 DFU
   device needs the WinUSB driver (Zadig) for in-browser flashing.
3. **Phase 2 — recover the ESC:** pick the FC's C2 UART pads (TX = C2CK, RX = C2D),
   wire **C2CK, C2D, and GND** to the ESC (ESC powered from its own battery/PSU),
   then Identify → back up → erase → write Bluejay → verify.
4. **Phase 3 — restore:** flash Betaflight back and paste your saved `diff all`.

There's also a **Simulator** mode that runs the whole Phase 2 flow with no hardware.

## Repo layout

- `c2rescue.html` — the standalone web app (firmware + 606-board UART map embedded).
- `c2rescue_f405.hex` — prebuilt FC firmware for STM32F405 (8 MHz HSE).
- `c2rescue/` — Python library + CLI: EFM8 device table, Bluejay catalog, Intel-HEX
  parser, flash-image assembler, AN127 C2 programmer, software EFM8 simulator, tests.
- `firmware/` — portable C2 bit-bang core (`c2_core.c`), wire-protocol dispatcher
  (`protocol.c`), STM32F4 backend (`port_stm32f4.c`); `f405/` buildable project.
- `board_db.json` — 619 boards with candidate C2 pad-pairs + hazard flags.
- `DESIGN.md` — architecture, the C2/AN127 details, and findings.

## Build the firmware

Prebuilt `c2rescue_f405.hex` is included. To rebuild (needs `arm-none-eabi-gcc`):

```sh
cd firmware
git clone --depth 1 https://github.com/hathach/tinyusb
git clone --depth 1 https://github.com/STMicroelectronics/cmsis_device_f4
git clone --depth 1 https://github.com/ARM-software/CMSIS_5
cd f405 && python build.py     # or: make
```

Other MCU families (F7/H7/G4/AT32) reuse `c2_core.c` + `protocol.c` and need their
own `port_<mcu>.c` + clock/USB init.

## Run the tests

```sh
python -m pytest c2rescue/tests -q          # 13 pass
cd firmware/test && make                     # native protocol dispatcher test
```

## Safety

- Pick the ESC layout you're flashing carefully — a wrong FET mapping can drive
  motors. Verify on a spare ESC first.
- Back up the chip (and your Betaflight `diff all`) before erasing — the web app
  holds backups in browser-tab memory until you click **Download**.

## Credits

C2 protocol per Silicon Labs **AN127**; bit-level framing cross-checked against the
Linux `c2port` driver and **bird-sanctuary/arduino-c2-interface**. Bluejay firmware:
**bird-sanctuary/bluejay**.
