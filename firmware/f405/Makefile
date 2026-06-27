TARGET = c2rescue_f405
TU = ../tinyusb/src
CMSIS_DEV = ../cmsis_device_f4
CMSIS_CORE = ../CMSIS_5/CMSIS/Core/Include

CC = arm-none-eabi-gcc
OBJCOPY = arm-none-eabi-objcopy
SIZE = arm-none-eabi-size

MCU = -mcpu=cortex-m4 -mthumb -mfpu=fpv4-sp-d16 -mfloat-abi=hard
DEFS = -DSTM32F405xx -DSTM32F4
INC = -I. -I.. -I$(TU) -I$(CMSIS_DEV)/Include -I$(CMSIS_CORE)
CFLAGS = $(MCU) $(DEFS) $(INC) -Os -ffunction-sections -fdata-sections \
         -Wall -fno-common -std=gnu11 -g
LDFLAGS = $(MCU) -TSTM32F405RG.ld -Wl,--gc-sections \
          -specs=nano.specs -specs=nosys.specs -Wl,-Map=$(TARGET).map

C_SRC = main.c usb_descriptors.c ../c2_core.c ../protocol.c ../port_stm32f4.c \
        system_stm32f4xx.c \
        $(TU)/tusb.c $(TU)/common/tusb_fifo.c \
        $(TU)/device/usbd.c \
        $(TU)/class/cdc/cdc_device.c \
        $(TU)/portable/synopsys/dwc2/dcd_dwc2.c \
        $(TU)/portable/synopsys/dwc2/dwc2_common.c
ASM_SRC = startup_stm32f405xx.s

OBJ = $(addprefix build/,$(notdir $(C_SRC:.c=.o))) build/startup_stm32f405xx.o
VPATH = $(sort $(dir $(C_SRC)))

all: build/$(TARGET).hex build/$(TARGET).bin
	$(SIZE) build/$(TARGET).elf

build/%.o: %.c | build
	$(CC) $(CFLAGS) -c $< -o $@
build/startup_stm32f405xx.o: startup_stm32f405xx.s | build
	$(CC) $(MCU) -c $< -o $@
build/$(TARGET).elf: $(OBJ)
	$(CC) $(LDFLAGS) $(OBJ) -o $@
build/$(TARGET).hex: build/$(TARGET).elf
	$(OBJCOPY) -O ihex $< $@
build/$(TARGET).bin: build/$(TARGET).elf
	$(OBJCOPY) -O binary $< $@
build:
	mkdir -p build
clean:
	rm -rf build
