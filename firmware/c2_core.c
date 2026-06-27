/*
 * c2_core.c - Silicon Labs C2 (2-wire) protocol primitives.
 *
 * Implements the four C2 register operations (Address Read/Write, Data
 * Read/Write) plus device reset, per the C2 Interface Specification and Silabs
 * AN127. All fields are shifted LSB-first; data reads honour the target WAIT
 * field. These are the primitives the host's AN127 flash sequence drives over
 * USB-serial.
 *
 * BRING-UP NOTE: the bit ordering and field layout below follow the published
 * C2 spec / common open implementations, but the exact c2_bit_delay() timing
 * and edge behaviour must be confirmed on a scope against a known-good EFM8
 * before trusting writes. Start with a conservative (~1 us) bit delay.
 */
#include "c2_core.h"
#include "c2_gpio.h"

/* Upper bound on WAIT-field strobes (covers a flash erase; ~hundreds of ms at
 * the slowest clock) so an unresponsive target can never spin the FC forever. */
#define C2_WAIT_LIMIT  200000u

/* INS field (2 bits, LSB-first on the wire) */
#define C2_INS_DATA_READ   0x00
#define C2_INS_DATA_WRITE  0x01
#define C2_INS_ADDR_READ   0x02
#define C2_INS_ADDR_WRITE  0x03

/* One C2CK strobe: drive CK low, settle, drive CK high, settle, then sample C2D.
 * Per AN127 / the Linux c2port driver, the target presents read data during the
 * CK-HIGH phase, so C2D must be sampled AFTER the rising edge (while CK is high).
 * Sampling during the CK-low phase reads the idle (pulled-up) line -> all 0xFF.
 * The sample is only meaningful when reading; it is ignored on writes. */
static int c2_strobe(void)
{
    c2_ck_low();
    c2_bit_delay_low();
    c2_ck_high();
    c2_bit_delay_high();
    return c2_d_read();
}

/* Shift `nbits` of `value` out on C2D, LSB-first, one strobe per bit. */
static void c2_send_bits(uint8_t value, int nbits)
{
    for (int i = 0; i < nbits; i++) {
        if (value & 1)
            c2_d_high();
        else
            c2_d_low();
        c2_strobe();
        value >>= 1;
    }
}

/* Read `nbits` from C2D, LSB-first. */
static uint8_t c2_recv_bits(int nbits)
{
    uint8_t v = 0;
    for (int i = 0; i < nbits; i++) {
        int bit = c2_strobe();
        v >>= 1;
        if (bit)
            v |= (uint8_t)(1u << (nbits - 1));
    }
    return v;
}

/* START: D high for one strobe (with D driven). */
static void c2_start(void)
{
    c2_d_output();
    c2_d_high();
    c2_strobe();
}

/* STOP: release the bus, leave D idle-high as input. */
static void c2_stop(void)
{
    c2_d_input();
    c2_strobe();
}

int c2_pin_probe(int ck_level)
{
    c2_d_input();            /* C2D as input (pull-up) so we read, not drive it */
    if (ck_level)
        c2_ck_high();
    else
        c2_ck_low();
    c2_delay_us(5);          /* settle (covers wire RC if jumpered) */
    return c2_d_read();
}

void c2_reset(void)
{
    /* Pulse C2CK low > 20 us to reset the target, then idle high. */
    c2_ck_low();
    c2_delay_us(25);
    c2_ck_high();
    c2_delay_us(5);
    c2_d_input();
}

void c2_addr_write(uint8_t addr)
{
    c2_start();
    c2_send_bits(C2_INS_ADDR_WRITE, 2);
    c2_send_bits(addr, 8);
    c2_stop();
}

uint8_t c2_addr_read(void)
{
    uint8_t addr;
    c2_start();
    c2_send_bits(C2_INS_ADDR_READ, 2);
    c2_d_input();
    addr = c2_recv_bits(8);
    c2_stop();
    return addr;
}

void c2_data_write(uint8_t value)
{
    c2_start();
    c2_send_bits(C2_INS_DATA_WRITE, 2);
    c2_send_bits(0x00, 2);            /* LENGTH = 1 byte */
    c2_send_bits(value, 8);
    /* WAIT: target pulls D low until the write completes. Bounded so a
     * non-responding/running device can never hang the FC; the bound is large
     * enough to cover a flash page/device erase. */
    c2_d_input();
    for (uint32_t w = 0; w < C2_WAIT_LIMIT && c2_strobe() == 0; w++) { }
    c2_stop();
}

uint8_t c2_data_read(void)
{
    uint8_t value;
    c2_start();
    c2_send_bits(C2_INS_DATA_READ, 2);
    c2_send_bits(0x00, 2);            /* LENGTH = 1 byte */
    /* WAIT: switch to input and strobe until target signals ready (D high). */
    c2_d_input();
    for (uint32_t w = 0; w < C2_WAIT_LIMIT && c2_strobe() == 0; w++) { }
    value = c2_recv_bits(8);
    c2_stop();
    return value;
}
