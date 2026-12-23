/* SPDX-License-Identifier: MIT */
/* XBUS / MEI CD-ROM transport. */
#ifndef OSS3DO_XBUS_H
#define OSS3DO_XBUS_H

#include <stdint.h>

#define XBUS_SECTOR_SIZE 2048u

/* Attach to MEI unit 0.  Acknowledges media access (clearing the DIPIR CURRENT
 * latch through the CLIO reset if it was set), resynchronises the status FIFO
 * with the common resync, and falls back to the bounded device reset.
 * Returns 0 when the interface is attached and status framing is usable; the
 * data path may still be SCRUB_REQUIRED, in which case commands stay refused
 * until a strict read proves it (possible only for raw-format data; cooked
 * data can never be proven and is refused).  It never forces the data path to IDLE or
 * clears the recovery budget. */
int xbus_attach(void);

/* A MEI command is exactly seven bytes.  Builders name each field so a byte
 * position cannot silently drift (the READ sector count once went to byte 4
 * instead of byte 6).  The reply opcode is byte 0. */
typedef struct {
    /* Volatile on purpose: the ARM60 has no halfword transfers, so the
     * compiler must not merge adjacent byte stores into STRH/LDRH.  Each
     * field access stays a single byte access. */
    volatile uint8_t byte[7];
} XbusCommand;

/* Builders fill a caller-provided command; no struct is returned by value
 * (the freestanding build has no memcpy for the copy). */
void xbus_cmd_status(XbusCommand *command);
void xbus_cmd_spin_up(XbusCommand *command);
void xbus_cmd_disc_info(XbusCommand *command);
void xbus_cmd_session_info(XbusCommand *command);
void xbus_cmd_toc(uint8_t track, XbusCommand *command);
/* READ: 10 <minute> <second> <frame> 00 00 <sectors>, binary MSF.
 * The count is the last byte; 0 is undefined and is emitted as 1.  The
 * maximum is unverified, so the driver only ever asks for one sector. */
void xbus_cmd_read(uint32_t block, uint8_t sectors, XbusCommand *command);

/* Send a structured command and collect the status reply. */
int xbus_command_ex(XbusCommand command, volatile uint32_t reply[4],
                    uint32_t *reply_len, uint32_t *status);

/* Send a 7-byte command (packed big-endian in two words) and collect the
 * status reply.  Legacy packing kept for the non-data commands; new code
 * uses xbus_command_ex().  w0 holds command bytes 0..3, w1 bytes 4..6 in its top 24
 * bits.  The reply is packed four bytes per word and reply_len bytes are
 * valid.
 *
 * Only a proven-idle data path may send a command: its reply shares the
 * status FIFO with an unfinished sector transfer.  In any other state the
 * command is refused with -8 before any MMIO access.
 *
 * Returns 0 on success, -1 when no reply byte arrived, -2 for a short or
 * timed-out reply, -3 for an over-response (including a late extra byte),
 * -4 for a malformed reply (opcode mismatch) and -8 when the bus is
 * desynchronised or the data path is not idle. */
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
 * A transfer is complete only when exactly one sector arrived, its status
 * reply was consumed, the drive reported no error, no extra status byte
 * followed, and the sector does not contradict the requested address.  After
 * an abandoned transfer the device FIFOs are reset, but a quiet FIFO window
 * is evidence, not proof, that the old transfer stopped: the next transfer
 * then runs in strict mode and is committed only when the sector positively
 * identifies itself (CD address header) as the requested block.
 *
 * The MEI data stream is 2048 bytes of cooked user data (the volume label is
 * at offset 40), and raw format is not assumed without evidence, so a normal
 * sector has no address header and strict mode cannot prove it: the read is
 * refused and the bounded recovery budget
 * decides when the data path is declared failed.  This is deliberate - no
 * guess is committed - and it means a CD fault can make the drive unusable
 * until an explicit device reset.  Short data phases cannot be detected at
 * all while POLL_DATA_VALID is level-held; framing, not content, is what the
 * driver guarantees.
 *
 * Re-entrancy contract: the busy guard masks IRQ and FIQ around its
 * check-and-set and restores CPSR exactly, so the guard itself is
 * mode-independent.  A nested call (for example from an FIQ handler) is
 * refused with an error, never queued.  The media-acknowledgement path,
 * however, is SVC-only: it pushes/pops on the current stack and the DIPIR
 * reset resumes in SVC.  Runtime dipir re-entry is NOT implemented; only the
 * boot thread (SVC) calls this driver.
 *
 * A new READ command is assumed to clear POLL_DATA_VALID (observed on 5DO).
 * If a drive kept it asserted with an empty FIFO, a short data phase could not
 * be detected; see the transfer-integrity notes above.
 *
 * dst is written only after a complete transfer, so a failed read leaves it
 * unchanged.
 *
 * Returns 0 on success, -2 for a timeout or short transfer, -4 for a drive
 * error, -5 for a malformed reply, -6 for status residue, -7 for an
 * out-of-range MSF, -8 when the bus is desynchronised or recovery failed and
 * -9 when the sector cannot be identified as the requested one.  The MSF is
 * validated before any MMIO access. */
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

/* Recover the bus after a fault.  Handles both FIFO states: status framing is
 * resynchronised, and an unfinished data transfer is cancelled with a bounded
 * device reset followed by reinitialisation (MEI unit 0 selected, media
 * access acknowledged, DIPIR latch cleared through the CLIO reset).  Returns 0 when the bus is usable again, -1 when the
 * bounded attempts are exhausted or the reset cannot be verified.  Once the
 * bounded attempts are exhausted, further calls are refused without touching
 * the bus until xbus_reset() succeeds.
 *
 * After a reset the data path may still be unproven (a quiet window is not
 * proof that an old transfer stopped).  That is not hidden here: the next
 * xbus_read_block() runs in strict mode and must prove the sector before it
 * is committed. */
int xbus_recover(void);

/* Software divide (the ARM60 has no divide instruction).  A zero divisor is
 * defined and terminating: the quotient is 0 and *rem (when non-null) is n. */
uint32_t udivmod32(uint32_t n, uint32_t d, uint32_t *rem);

#endif
