/*
 * port_stm32f4.c - STM32F4 backend for the C2 bit-bang core.
 *
 * Implements c2_gpio.h using direct register access (BSRR/MODER/IDR) for
 * deterministic, fast pin toggling, and the DWT cycle counter for sub-
 * microsecond delays. This is the first of several per-family backends
 * (F4/F7/H7/G4/AT32); the others differ only in register/HAL details.
 *
 * NOT COMPILED in this repo's host tests: it needs the CMSIS device headers
 * (stm32f4xx.h) and a USB CDC stack (TinyUSB recommended). It is provided as a
 * reference implementation to drop into a Betaflight-style target build or a
 * minimal bare-metal project. See firmware/README.md.
 *
 * F4-SPECIFIC HAZARD: some F4 boards route SBUS/SmartPort UART RX/TX through an
 * external hardware inverter. Those pads are unsuitable as C2 lines. The host's
 * board_db candidate selection already flags `external_inverter` /
 * `possible_sbus_inverter`; honour that when choosing the pad.
 */
#if defined(STM32F4) && !defined(C2_HOST_TEST)

#include "c2_gpio.h"
#include "stm32f4xx.h"   /* CMSIS */

static GPIO_TypeDef *const GPIO_BANKS[] = {
    GPIOA, GPIOB, GPIOC, GPIOD, GPIOE, GPIOF, GPIOG, GPIOH, GPIOI
};

static GPIO_TypeDef *ck_bank, *d_bank;
static uint8_t ck_pin_n, d_pin_n;
static uint32_t cycles_per_us;

static void enable_gpio_clock(uint8_t port)
{
    RCC->AHB1ENR |= (1u << port);   /* GPIOAEN..GPIOIEN are bits 0.. */
    (void)RCC->AHB1ENR;             /* read-back to ensure clock is up */
}

void c2_gpio_set_pins(uint8_t ck_port, uint8_t ck_pin,
                      uint8_t d_port, uint8_t d_pin)
{
    enable_gpio_clock(ck_port);
    enable_gpio_clock(d_port);
    ck_bank = GPIO_BANKS[ck_port];
    d_bank  = GPIO_BANKS[d_port];
    ck_pin_n = ck_pin;
    d_pin_n  = d_pin;

    /* C2CK: push-pull output, idle high. */
    ck_bank->MODER &= ~(3u << (ck_pin_n * 2));
    ck_bank->MODER |=  (1u << (ck_pin_n * 2));      /* 01 = output */
    ck_bank->OTYPER &= ~(1u << ck_pin_n);           /* push-pull */
    ck_bank->BSRR = (1u << ck_pin_n);               /* set high */

    /* C2D: start as input with pull-up. */
    d_bank->MODER &= ~(3u << (d_pin_n * 2));        /* 00 = input */
    d_bank->PUPDR &= ~(3u << (d_pin_n * 2));
    d_bank->PUPDR |=  (1u << (d_pin_n * 2));         /* 01 = pull-up */
}

void c2_gpio_init(void)
{
    /* Enable DWT cycle counter for delays. */
    CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
    DWT->CYCCNT = 0;
    DWT->CTRL |= DWT_CTRL_CYCCNTENA_Msk;
    cycles_per_us = SystemCoreClock / 1000000u;
}

void c2_ck_high(void) { ck_bank->BSRR = (1u << ck_pin_n); }
void c2_ck_low(void)  { ck_bank->BSRR = (1u << (ck_pin_n + 16)); }

void c2_d_high(void)  { d_bank->BSRR = (1u << d_pin_n); }
void c2_d_low(void)   { d_bank->BSRR = (1u << (d_pin_n + 16)); }

void c2_d_output(void)
{
    d_bank->MODER &= ~(3u << (d_pin_n * 2));
    d_bank->MODER |=  (1u << (d_pin_n * 2));   /* 01 = output, push-pull */
}

void c2_d_input(void)
{
    d_bank->MODER &= ~(3u << (d_pin_n * 2));   /* 00 = input */
}

int c2_d_read(void)
{
    return (d_bank->IDR >> d_pin_n) & 1u;
}

void c2_delay_us(uint32_t us)
{
    /* Safety net: if c2_gpio_init() was never called, cycles_per_us is 0 and
     * every delay would silently become a no-op (collapsing the C2 reset pulse
     * and bit timing). Self-initialise rather than fail silently. */
    if (cycles_per_us == 0)
        c2_gpio_init();

    uint32_t start = DWT->CYCCNT;
    uint32_t ticks = us * cycles_per_us;
    while ((DWT->CYCCNT - start) < ticks) { }
}

/* C2 clock-period knob, in microseconds. Runtime-tunable (SET_TIMING op) so the
 * host can slow the C2 clock to cope with capacitance/pull-ups on a real ESC line
 * without a rebuild. The CK-LOW phase is capped at 4 us because the C2 spec says a
 * CK-low longer than ~5 us is read as a RESET; the CK-HIGH phase carries the rest
 * of the slowdown and also gives C2D time to settle before we sample it. */
static volatile uint32_t g_delay_us = 1;

void c2_set_bit_delay(uint32_t us)
{
    g_delay_us = us ? us : 1;
}

void c2_bit_delay_low(void)
{
    uint32_t d = g_delay_us;
    if (d > 4) d = 4;            /* keep CK-low < 5 us (reset guard) */
    c2_delay_us(d);
}

void c2_bit_delay_high(void)
{
    c2_delay_us(g_delay_us);    /* uncapped: this is the real slowdown knob */
}

/* ---- software DFU re-entry ("bl") ----------------------------------------
 * c2_enter_bootloader() stashes a magic in a no-init RAM word (survives a soft
 * reset, lives in the .noinit section so startup does not zero it) and issues a
 * system reset. c2_check_bootloader() runs at the very top of main(), while the
 * chip is still in its reset-default state (HSI clock, USB off), and if the
 * magic is set it jumps to the STM32F4 system-memory DFU bootloader. Starting
 * from a clean reset (rather than tearing down a live USB stack) is what makes
 * the host see a reliable re-enumeration as "STM32 BOOTLOADER" (0483:DF11). */
#define C2_BOOT_MAGIC 0xB00710ADu
__attribute__((section(".noinit"))) static volatile uint32_t c2_boot_flag;

void c2_enter_bootloader(void)
{
    c2_boot_flag = C2_BOOT_MAGIC;
    __DSB();
    NVIC_SystemReset();      /* never returns */
}

void c2_check_bootloader(void)
{
    if (c2_boot_flag != C2_BOOT_MAGIC)
        return;
    c2_boot_flag = 0;

    /* We run at the very top of main(), right after a system reset, so RCC/USB
     * are already at their reset defaults (HSI, USB off) — the same state the
     * ROM DFU bootloader sees on a BOOT0 power-up. So we only: map system memory
     * to 0x00000000, load the bootloader's stack pointer, and jump.
     *
     * Critically, do NOT leave interrupts masked: the ROM USB stack runs on
     * interrupts, and a set PRIMASK makes the bootloader enumerate then fail the
     * device-descriptor request ("Unknown USB Device" in Windows). PRIMASK is
     * already clear here (fresh reset); we assert it and barrier before jumping. */
    volatile uint32_t *boot = (volatile uint32_t *)0x1FFF0000u; /* F4 system mem */
    RCC->APB2ENR |= RCC_APB2ENR_SYSCFGEN;
    SYSCFG->MEMRMP = 0x01u;          /* alias system flash at 0x00000000 */
    __set_MSP(boot[0]);              /* bootloader's initial stack pointer */
    __DSB();
    __ISB();
    __enable_irq();                  /* ensure PRIMASK clear for the ROM USB ISR */
    void (*jump)(void) = (void (*)(void))boot[1];  /* bootloader reset vector */
    jump();
    while (1) { }
}

#endif /* STM32F4 */
