# c2rescue FC firmware

Turns a flight controller into a self-contained EFM8 **C2 programmer** so it can
recover a bricked BLHeli_S / Bluejay ESC over the C2 debug interface — no
external programmer required. The FC presents a USB CDC serial port; the host
tool (`c2rescue.esc`) drives the AN127 flash sequence over it.

## What's here

| File | Role | Tested here |
|------|------|-------------|
| `c2_gpio.h` | Abstract GPIO/timing interface | — |
| `c2_core.c/.h` | C2 protocol primitives (reset + 4 register ops) | compiles clean; **bit timing needs scope** |
| `protocol.c/.h` | host↔FC wire-protocol dispatcher | **yes — native test, 10/10** |
| `port_stm32f4.c` | STM32F4 register/DWT backend + USB glue notes | needs CMSIS + USB stack |
| `test/test_protocol.c` | native dispatcher test vs. EFM8 mock | runs on host |

```
cd test
make            # build + run the dispatcher test (no hardware)
make build      # syntax/portability check of c2_core.c
```

## Wiring

Two spare FC pads → ESC C2 pads:

```
FC C2CK pad ───────── ESC C2CK   (also the ESC MCU reset; often a test point)
FC C2D  pad ───────── ESC C2D
GND     ───────────── GND
```

UART TX/RX pads are the natural choice (reconfigured as plain GPIO). Pick the
pad pair the host's `board_db.json` reports as **hazard-free** for your board —
avoid UARTs flagged `external_inverter` / `possible_sbus_inverter` (some F4
SBUS/SmartPort pads sit behind a hardware inverter that corrupts C2).

## Build for real hardware (outline)

1. Drop `c2_core.c`, `protocol.c`, and the matching `port_<family>.c` into a
   bare-metal or Betaflight-style target project for your FC's MCU.
2. Provide a USB CDC stack (TinyUSB is recommended) and wire its byte in/out to
   `protocol_run()` via the `c2_byte_src` / `c2_byte_sink` callbacks.
3. Flash the resulting firmware to the FC over USB DFU (the FC self-flashes; no
   external tool — that's the whole point).
4. The FC enumerates as a CDC serial port. Point the host tool at it:
   `python -m c2rescue.esc.flash_cli flash --port <port> --board <name> --pins <UARTn> --target <LAYOUT_MCU_DT_PWM_VER>`

## Hardware bring-up checklist (must verify before trusting writes)

These are the items that could not be validated in software and need a logic
analyser / scope and a known-good (not bricked) EFM8 ESC:

- [ ] **C2 bit timing** — confirm `c2_bit_delay()` produces clean edges; verify
      START/INS/WAIT/STOP framing on a scope against a known device.
- [ ] **Identify** — `identify` returns device id `0x32` for a BB21 / `0x30` for
      a BB10. Confirms wiring, levels, and bit order end-to-end.
- [ ] **EFM8BB51 device id** — not yet catalogued in `devices.py`; read it from a
      real BB51 and fill it in (auto-detect cross-check, non-blocking).
- [ ] **FPDAT handshake constants** — `INBUSY=0x02`, `OUTREADY=0x01`, `RESP_OK=0x0D`,
      FPDAT at C2 `0xB4` (AN127). Verify against your silicon.
- [ ] **Device-erase key** — `0xDE 0xAD 0xA5`. Verify erase actually clears flash.
- [ ] **Read-back verify** — the host always verifies; a first run on a *spare*
      ESC should pass verify before you trust it on a bricked one.
- [ ] **Power** — ESC logic powered (bench supply / LiPo) during C2; C2CK doubles
      as reset, so keep wires short.

## Safety

Recovery writes a **complete** Bluejay image (bootloader + app). Once the
bootloader is restored, passthrough works again and you can flash your preferred
firmware/layout in the Configurator the normal way. Always read-back-verify;
never flash an app-only hex over C2 (the host refuses — see DESIGN.md).
