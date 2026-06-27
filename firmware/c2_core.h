/* c2_core.h - C2 register primitives (see c2_core.c) */
#ifndef C2_CORE_H
#define C2_CORE_H

#include <stdint.h>

void    c2_reset(void);
void    c2_addr_write(uint8_t addr);
uint8_t c2_addr_read(void);
void    c2_data_write(uint8_t value);
uint8_t c2_data_read(void);

/* Bring-up diagnostic: drive C2CK to `ck_level`, then sample C2D (as input).
 * With C2CK jumpered to C2D on the FC, the returned level must follow ck_level,
 * proving the FC pins + SET_PINS mapping + drive/read all work, independent of
 * any ESC. Returns the sampled C2D level (0/1). */
int     c2_pin_probe(int ck_level);

#endif /* C2_CORE_H */
