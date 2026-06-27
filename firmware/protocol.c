/*
 * protocol.c - host<->FC wire protocol dispatcher.
 *
 * Mirrors c2rescue/esc/c2link.py SerialC2Link. Reads one opcode (+ args) from a
 * byte source and writes a status byte (+ optional data) to a byte sink. The
 * transport (USB CDC) is abstracted as two function pointers so this is
 * host-testable.
 */
#include "protocol.h"
#include "c2_core.h"
#include "c2_gpio.h"

#define OP_RESET      0x01
#define OP_ADDR_WRITE 0x02
#define OP_ADDR_READ  0x03
#define OP_DATA_WRITE 0x04
#define OP_DATA_READ  0x05
#define OP_IDENTIFY   0x06   /* atomic: reset+read device id/rev (no USB latency) */
#define OP_ENTER_PROG 0x07   /* atomic: reset+FPCTL halt, then settle */
#define OP_PING       0x10
#define OP_SET_PINS   0x20
#define OP_PIN_PROBE  0x21
#define OP_SET_TIMING 0x22
#define OP_REBOOT_BL  0x30
#define STATUS_OK     0x00
#define STATUS_ERR    0x01

/* Process exactly one command. Returns 0 on success, -1 on a framing/EOF error
 * (no more input). */
int protocol_step(c2_byte_src get, c2_byte_sink put, void *ctx)
{
    int op = get(ctx);
    if (op < 0)
        return -1;

    switch (op) {
    case OP_PING:
        put(ctx, STATUS_OK);
        put(ctx, 'C');
        put(ctx, '2');
        break;

    case OP_SET_PINS: {
        int ckp = get(ctx), ckn = get(ctx), dp = get(ctx), dn = get(ctx);
        if (ckp < 0 || ckn < 0 || dp < 0 || dn < 0) return -1;
        c2_gpio_set_pins((uint8_t)ckp, (uint8_t)ckn, (uint8_t)dp, (uint8_t)dn);
        put(ctx, STATUS_OK);
        break;
    }

    case OP_PIN_PROBE: {
        int lvl = get(ctx);
        if (lvl < 0) return -1;
        put(ctx, STATUS_OK);
        put(ctx, (unsigned char)(c2_pin_probe(lvl ? 1 : 0) & 1));
        break;
    }

    case OP_SET_TIMING: {
        int us = get(ctx);          /* clock-period knob in microseconds */
        if (us < 0) return -1;
        c2_set_bit_delay((uint8_t)us);
        put(ctx, STATUS_OK);
        break;
    }

    case OP_REBOOT_BL:
        put(ctx, STATUS_OK);
        c2_enter_bootloader();   /* resets into STM32 DFU; never returns */
        break;

    case OP_RESET:
        c2_reset();
        put(ctx, STATUS_OK);
        break;

    /* Atomic identify: do reset -> read DEVICEID -> read REVID entirely on the
     * FC, with no USB round-trips in between. A running ESC comes out of the C2
     * reset and re-grabs the shared C2D pin within ~ms; splitting these steps
     * across USB lets that happen, so they MUST run back-to-back here. */
    case OP_IDENTIFY: {
        c2_reset();
        c2_addr_write(0x00);
        uint8_t id = c2_data_read();
        c2_addr_write(0x01);
        uint8_t rev = c2_data_read();
        put(ctx, STATUS_OK);
        put(ctx, id);
        put(ctx, rev);
        break;
    }

    /* Atomic programming-mode entry: reset, then immediately write FPCTL
     * (0x02,0x04,0x01) to halt the core into the flash interface, then wait
     * >20 ms (AN127). Once halted the device stays put, so later block ops can
     * be host-driven over USB without the device running off. */
    case OP_ENTER_PROG:
        c2_reset();
        c2_addr_write(0x02);          /* FPCTL */
        c2_data_write(0x02);
        c2_data_write(0x04);
        c2_data_write(0x01);
        c2_delay_us(25000);           /* >20 ms flash-controller init */
        put(ctx, STATUS_OK);
        break;

    case OP_ADDR_WRITE: {
        int b = get(ctx);
        if (b < 0) return -1;
        c2_addr_write((uint8_t)b);
        put(ctx, STATUS_OK);
        break;
    }

    case OP_ADDR_READ:
        put(ctx, STATUS_OK);
        put(ctx, c2_addr_read());
        break;

    case OP_DATA_WRITE: {
        int b = get(ctx);
        if (b < 0) return -1;
        c2_data_write((uint8_t)b);
        put(ctx, STATUS_OK);
        break;
    }

    case OP_DATA_READ:
        put(ctx, STATUS_OK);
        put(ctx, c2_data_read());
        break;

    default:
        put(ctx, STATUS_ERR);
        break;
    }
    return 0;
}

void protocol_run(c2_byte_src get, c2_byte_sink put, void *ctx)
{
    while (protocol_step(get, put, ctx) == 0)
        ;
}
