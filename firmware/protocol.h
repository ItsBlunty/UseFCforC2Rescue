/* protocol.h - host<->FC wire protocol (see protocol.c) */
#ifndef PROTOCOL_H
#define PROTOCOL_H

/* Byte source returns 0..255, or <0 on no-data/EOF.
 * Byte sink writes one byte. ctx is transport state. */
typedef int  (*c2_byte_src)(void *ctx);
typedef void (*c2_byte_sink)(void *ctx, unsigned char b);

int  protocol_step(c2_byte_src get, c2_byte_sink put, void *ctx);
void protocol_run(c2_byte_src get, c2_byte_sink put, void *ctx);

#endif /* PROTOCOL_H */
