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
 * valid.
 *
 * Returns 0 on success, -1 when no reply byte arrived, -2 for a short or
 * timed-out reply, -3 for an over-response (status residue), -4 for a
 * malformed reply (opcode mismatch) and -8 when the bus is desynchronised
 * and cannot be resynchronised. */
int xbus_command(uint32_t w0, uint32_t w1, volatile uint32_t reply[4],
                 uint32_t *reply_len, uint32_t *status);

/* Byte i of a packed reply. */
static inline uint32_t xbus_reply_byte(const volatile uint32_t reply[4],
                                      uint32_t i)
{
    return (reply[i >> 2] >> (8 * (3 - (i & 3)))) & 0xFFu;
}

/* Read one 2048-byte data sector at an absolute CD frame.
 *
 * A transfer is complete only when its status reply has been consumed.  If a
 * read times out, its data phase may still deliver bytes; the next read
 * cancels the old transfer with a FIFO reset and proceeds only when both
 * FIFOs were verified quiet.  When that cannot be verified the read is
 * refused rather than mixing old data into the new sector.
 *
 * Returns 0 on success, -2 for a timeout, -4 for a drive error, -5 for a
 * malformed reply, -6 for status residue, -7 for an out-of-range MSF and
 * -8 when the bus is desynchronised or an abandoned transfer could not be
 * cancelled.  The MSF is validated before any MMIO access. */
int xbus_read_block(uint32_t block, void *dst);

/* Reset the drive FIFOs through the POLL register.  This is a device reset:
 * only use it with a documented reason (cancelling an abandoned transfer or
 * after a permanent FIFO failure), never unconditionally.  Framing is
 * re-established afterwards (late in-flight bytes are drained and both
 * FIFOs must stay quiet).  Returns 0 when status framing and data quiet were
 * both verified, -1 otherwise; on failure the affected state stays failed
 * until a later reset succeeds.  The selected MEI unit (XBUS_SEL) is
 * preserved. */
int xbus_reset(void);

/* Resynchronise the status FIFO after an abnormal reply.  Returns 0 on
 * success; on failure later commands are refused until this succeeds.  After
 * repeated failures further calls are refused without touching the bus until
 * xbus_reset() clears the FIFO state. */
int xbus_recover(void);

/* Software divide (the ARM60 has no divide instruction). */
uint32_t udivmod32(uint32_t n, uint32_t d, uint32_t *rem);

#endif
