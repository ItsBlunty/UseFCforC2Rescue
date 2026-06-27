#!/usr/bin/env python3
"""Standalone build for c2rescue_f405 (no `make` needed).
Replicates the Makefile, using the arm-none-eabi-gcc that PlatformIO fetched."""
import os, sys, glob, subprocess, pathlib

HERE = pathlib.Path(__file__).resolve().parent

# --- locate the toolchain (PlatformIO package, user scope) ---
def find_gcc():
    cands = []
    home = pathlib.Path.home()
    cands += glob.glob(str(home / ".platformio" / "packages" / "toolchain-gccarmnoneeabi*" / "bin" / "arm-none-eabi-gcc.exe"))
    cands += glob.glob(str(home / ".platformio" / "packages" / "toolchain-gccarmnoneeabi*" / "bin" / "arm-none-eabi-gcc"))
    for c in cands:
        if os.path.exists(c):
            return c
    sys.exit("arm-none-eabi-gcc not found under ~/.platformio/packages/")

GCC = find_gcc()
BIN = pathlib.Path(GCC).parent
OBJCOPY = str(BIN / ("arm-none-eabi-objcopy" + (".exe" if os.name == "nt" else "")))
SIZE = str(BIN / ("arm-none-eabi-size" + (".exe" if os.name == "nt" else "")))

TU = "../tinyusb/src"
MCU = ["-mcpu=cortex-m4", "-mthumb", "-mfpu=fpv4-sp-d16", "-mfloat-abi=hard"]
DEFS = ["-DSTM32F405xx", "-DSTM32F4"]
INC = ["-I.", "-I..", f"-I{TU}", "-I../cmsis_device_f4/Include", "-I../CMSIS_5/CMSIS/Core/Include"]
CFLAGS = MCU + DEFS + INC + ["-Os", "-ffunction-sections", "-fdata-sections",
                             "-Wall", "-fno-common", "-std=gnu11", "-g"]

# Shared, portable C2 sources live one level up in firmware/ (no duplicate copies).
C_SRC = [
    "main.c", "usb_descriptors.c",
    "../c2_core.c", "../protocol.c", "../port_stm32f4.c",
    "system_stm32f4xx.c",
    f"{TU}/tusb.c", f"{TU}/common/tusb_fifo.c", f"{TU}/device/usbd.c",
    f"{TU}/class/cdc/cdc_device.c",
    f"{TU}/portable/synopsys/dwc2/dcd_dwc2.c",
    f"{TU}/portable/synopsys/dwc2/dwc2_common.c",
]
ASM_SRC = "startup_stm32f405xx.s"
TARGET = "c2rescue_f405"

os.chdir(HERE)
os.makedirs("build", exist_ok=True)

def run(cmd):
    print(">", " ".join(str(x) for x in cmd))
    r = subprocess.run(cmd)
    if r.returncode != 0:
        sys.exit(f"FAILED (exit {r.returncode})")

print("Using:", GCC)
run([GCC, "--version"])

objs = []
for src in C_SRC:
    obj = f"build/{pathlib.Path(src).stem}.o"
    run([GCC, *CFLAGS, "-c", src, "-o", obj])
    objs.append(obj)
# startup .s
run([GCC, *MCU, "-c", ASM_SRC, "-o", "build/startup.o"])
objs.append("build/startup.o")

LDFLAGS = MCU + ["-TSTM32F405RG.ld", "-Wl,--gc-sections",
                 "-specs=nano.specs", "-specs=nosys.specs",
                 f"-Wl,-Map=build/{TARGET}.map"]
run([GCC, *LDFLAGS, *objs, "-o", f"build/{TARGET}.elf"])
run([OBJCOPY, "-O", "ihex", f"build/{TARGET}.elf", f"build/{TARGET}.hex"])
run([OBJCOPY, "-O", "binary", f"build/{TARGET}.elf", f"build/{TARGET}.bin"])
run([SIZE, f"build/{TARGET}.elf"])
print("\nBUILD OK ->", os.path.abspath(f"build/{TARGET}.hex"))
