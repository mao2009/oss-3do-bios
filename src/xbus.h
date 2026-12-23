/* SPDX-License-Identifier: MIT */
/* XBUS / MEI CD-ROM transport. */
#ifndef OSS3DO_XBUS_H
#define OSS3DO_XBUS_H

#include <stdint.h>

#define XBUS_SECTOR_SIZE 2048u

/* Attach to MEI unit 0.  Returns 0 on success. */
int xbus_attach(void);

/* Send a 7-byte command (packed big-endian in two words) and collect the
 * status reply.  w0 holds command bytes 0..3, w1 bytes 4..6 in its top 24
 * bits.  The reply is packed four bytes per word and reply_len bytes are
 * valid. */
int xbus_command(uint32_t w0, uint32_t w1, volatile uint32_t reply[4],
                 uint32_t *reply_len);

/* Byte i of a packed reply. */
static inline uint32_t xbus_reply_byte(const volatile uint32_t reply[4],
                                      uint32_t i)
{
    return (reply[i >> 2] >> (8 * (3 - (i & 3)))) & 0xFFu;
}

/* Last non-zero reply byte: the MEI drive status byte is the final
 * significant byte of a tagged reply, followed by zero padding. */
static inline uint32_t xbus_reply_last_nonzero(const uint32_t reply[4],
                                               uint32_t len)
{
    uint32_t i;
    for (i = len; i > 0; i--) {
        uint32_t b = xbus_reply_byte(reply, i - 1);
        if (b)
            return b;
    }
    return 0;
}

/* Read one 2048-byte data sector at an absolute CD frame. */
int xbus_read_block(uint32_t block, void *dst);

/* Reset the drive FIFOs through the POLL register. */
void xbus_reset(void);

/* Software divide (the ARM60 has no divide instruction). */
uint32_t udivmod32(uint32_t n, uint32_t d, uint32_t *rem);

#endif
