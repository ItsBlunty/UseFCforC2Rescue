/*
 * c2_gpio.h - hardware abstraction for the C2 bit-bang core.
 *
 * The timing-critical C2 line toggling is the only thing that must live on the
 * FC. Each MCU family provides a backend implementing these inline-able
 * primitives (see port_stm32f4.c). The C2 protocol logic in c2_core.c is
 * written purely against this interface, so it is portable across F4/F7/H7/
 * G4/AT32 and testable on a host with a mock backend.
 *
 * C2CK is always a push-pull output (it also drives the target's reset).
 * C2D is bidirectional: open-drain-ish, switched between output and input.
 */
#ifndef C2_GPIO_H
#define C2_GPIO_H

#include <stdint.h>

/* Select which physical pads carry C2CK and C2D. port: A=0,B=1,... pin: 0..15.
 * Called once after the host sends SET_PINS. */
void c2_gpio_set_pins(uint8_t ck_port, uint8_t ck_pin,
                      uint8_t d_port, uint8_t d_pin);

void c2_gpio_init(void);     /* configure clocks; CK output-high, D input */

void c2_ck_high(void);
void c2_ck_low(void);

void c2_d_high(void);        /* requires D in output mode */
void c2_d_low(void);
void c2_d_output(void);      /* drive mode */
void c2_d_input(void);       /* hi-Z / read mode */
int  c2_d_read(void);        /* returns 0 or 1 */

void c2_delay_us(uint32_t us);   /* coarse delay (reset/flash timing) */
void c2_bit_delay_low(void);     /* CK-low settle; capped < 5 us (reset guard) */
void c2_bit_delay_high(void);    /* CK-high settle; the tunable clock-period knob */
void c2_set_bit_delay(uint32_t us); /* set the clock-period knob (SET_TIMING) */

/* Software DFU re-entry ("bl"): reboot the FC into the STM32 system bootloader
 * so the firmware can be reflashed over USB DFU without the BOOT0 pin. */
void c2_enter_bootloader(void);  /* sets a RAM flag and resets; never returns */
void c2_check_bootloader(void);  /* call FIRST in main(): jumps to DFU if flagged */

#endif /* C2_GPIO_H */
