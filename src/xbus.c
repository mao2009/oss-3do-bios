/* SPDX-License-Identifier: MIT */
#include "xbus.h"
#include "mei_reply.h"
#include "hw.h"
#include "log.h"

#define XBUS_TIMEOUT 4000000u

/*
 * XBUS FIFO access notes
 * ----------------------
 * Command bytes are written with 32-bit stores: every implementation we
 * target takes one byte (the low byte) per CPU write to 0x580.  8-bit
 * command writes are not accepted by all of them.
 *
 * Status and data are read with 32-bit loads; each access takes one FIFO
 * byte on every verified CPU model (see xbus_read_block).  Status framing is
 * handled separately by mei_reply.c, which knows the protocol length of each
 * reply and its status position.
 */

/* FIFO synchronisation state.
 *   0: in sync
 *   1: resynchronisation needed (a reply was short, late or too long)
 *   2: recovery failed; commands are refused until xbus_recover() succeeds
 */
static uint32_t xbus_sync_state;

#define XBUS_RESYNC_DRAIN 64u

/* Drain what is currently pending and check that the FIFO is really empty.
 * This never resets the device: an OS-owned drive stays configured. */
static int xbus_resync(void)
{
    uint32_t i;

    for (i = 0; i < XBUS_RESYNC_DRAIN && (REG32(XBUS_POLL) & POLL_STAT_VALID);
         i++)
        (void)REG32(XBUS_CMDSTAT);
    if (REG32(XBUS_POLL) & POLL_STAT_VALID) {
        xbus_sync_state = 2;
        return -1;
    }
    xbus_sync_state = 0;
    return 0;
}

/* Explicit recovery entry for callers that know the bus may be desynced. */
int xbus_recover(void)
{
    xbus_sync_state = 1;
    return xbus_resync();
}

static int wait_mask(uint32_t mask)
{
    uint32_t t = XBUS_TIMEOUT;
    while (t--) {
        if (REG32(XBUS_POLL) & mask)
            return 0;
    }
    return -1;
}

/*
 * Collect a status reply into a canonical 16-byte big-endian buffer.
 *
 * Every CPU read of the status FIFO returns exactly one byte on all verified
 * models (see the file comment), so a reply is framed by its protocol length
 * rather than by the number of CPU accesses.  The FIFO may go empty between
 * bytes while the drive is still producing the reply, so each expected byte
 * is waited for with a bounded timeout instead of treating an empty FIFO as
 * completion.
 *
 * Returns 0 on success, -1 for an empty reply, -2 for a short or timed-out
 * reply, -3 when the FIFO produced more than the expected reply and -4 for a
 * malformed reply (opcode mismatch).  The drive status byte is written to
 * status when requested; a status of zero is valid.
 */
static int drain_status(uint32_t opcode, uint32_t reply[4],
                        uint32_t *reply_len, uint32_t *status)
{
    uint8_t bytes[16];
    uint32_t count = 0, i, len = 0, excess = 0;
    uint32_t st = 0;
    MeiReplySpec spec;
    int known = mei_reply_spec(opcode, &spec) == 0;
    uint32_t expected = known ? spec.length : 0;

    if (known) {
        /* Read exactly the protocol length; an empty FIFO in the middle is a
         * delayed reply, not the end of it. */
        for (count = 0; count < expected && count < 16; count++) {
            if (wait_mask(POLL_STAT_VALID)) {
                /* The rest of a late reply would desync the next command. */
                xbus_sync_state = 1;
                return -2;
            }
            bytes[count] = (uint8_t)(REG32(XBUS_CMDSTAT) & 0xFFu);
        }
        len = count;
        if (len < expected)
            return -2;
    } else {
        /* Unknown opcode: no protocol length is known, so collect until the
         * FIFO stays empty for a bounded idle period or the buffer is full. */
        uint32_t idle = 0;
        while (count < 16) {
            if (REG32(XBUS_POLL) & POLL_STAT_VALID) {
                bytes[count++] = (uint8_t)(REG32(XBUS_CMDSTAT) & 0xFFu);
                idle = 0;
            } else if (++idle > 64) {
                break;
            }
        }
        len = count;
    }

    /* Anything still pending after the expected reply is an over-response;
     * drain a bounded residue so the next command starts clean. */
    for (i = 0; i < 16 && (REG32(XBUS_POLL) & POLL_STAT_VALID); i++) {
        (void)REG32(XBUS_CMDSTAT);
        excess = 1;
    }
    if (excess || (REG32(XBUS_POLL) & POLL_STAT_VALID))
        xbus_sync_state = 1;

    reply[0] = reply[1] = reply[2] = reply[3] = 0;
    for (i = 0; i < len; i++)
        reply[i >> 2] |= (uint32_t)bytes[i] << (8 * (3 - (i & 3)));
    *reply_len = len;
    if (status)
        *status = 0;

    if (excess)
        return -3;
    if (len == 0)
        return -1;
    if (mei_reply_parse(opcode, bytes, len, &st) != 0)
        return -4;
    if (status)
        *status = st;
    return 0;
}

int xbus_attach(void)
{
    uint32_t t = XBUS_TIMEOUT;

    while (!(REG32(XBUS_SETEXPCTL) & EXPCTL_CPUHASXBUS)) {
        if (!t--)
            return -1;
    }

    log_str("xbus expctl=");
    log_hex(REG32(XBUS_SETEXPCTL));
    log_str(" dipir1=");
    log_hex(REG32(XBUS_DIPIR1));
    log_str(" dipir2=");
    log_hex(REG32(XBUS_DIPIR2));
    log_str("\n");

    REG32(XBUS_SEL) = 0; /* MEI unit 0 */

    /* Acknowledge media access (write one to clear) and drop the enables. */
    REG32(XBUS_POLL) = POLL_MEDIA_ACCESS;
    log_str("xbus poll after ack=");
    log_hex(REG32(XBUS_POLL));
    log_str("\n");

    /* Drain any stale status bytes. */
    t = 64;
    while ((REG32(XBUS_POLL) & POLL_STAT_VALID) && t--)
        (void)REG32(XBUS_CMDSTAT);

    return 0;
}

void xbus_reset(void)
{
    REG32(XBUS_POLL) = POLL_RESET;
    REG32(XBUS_POLL) = 0;
}

int xbus_command(uint32_t w0, uint32_t w1, volatile uint32_t reply[4],
                 uint32_t *reply_len, uint32_t *status)
{
    uint32_t i;
    uint32_t local[4] = { 0, 0, 0, 0 };
    uint32_t len = 0;
    int r;

    *reply_len = 0;
    if (status)
        *status = 0;

    /* A desynced FIFO is resynchronised once, then commands are refused if
     * that failed.  No device reset is issued. */
    if (xbus_sync_state != 0 && xbus_resync() != 0) {
        log_str("cd: xbus not resynchronised; command refused\n");
        return -8;
    }
    for (i = 0; i < 4; i++)
        REG32(XBUS_CMDSTAT) = (uint8_t)(w0 >> (24 - 8 * i));
    for (i = 0; i < 3; i++)
        REG32(XBUS_CMDSTAT) = (uint8_t)(w1 >> (24 - 8 * i));

    if (wait_mask(POLL_STAT_VALID)) {
        xbus_sync_state = 1;
        return -1;
    }

    r = drain_status(w0 >> 24, local, &len, status);
    for (i = 0; i < 4; i++)
        reply[i] = local[i];
    *reply_len = len;
    return r;
}

#define MSF_MAX_FRAME (99u * 4500u + 59u * 75u + 74u)

int xbus_read_block(uint32_t block, void *dst)
{
    uint8_t *bytes = (uint8_t *)dst;
    uint32_t w0, w1, i;

    /* The command carries three binary MSF fields.  Reject an address that
     * cannot be represented before touching the FIFO (R-43). */
    if (xbus_sync_state != 0 && xbus_resync() != 0) {
        log_str("cd: xbus not resynchronised; read refused\n");
        return -8;
    }
    if (block > MSF_MAX_FRAME) {
        log_str("cd: read block out of MSF range\n");
        return -7;
    }
    {
        uint32_t rem, minutes, seconds, frames;
        minutes = udivmod32(block, 4500u, &rem);
        seconds = udivmod32(rem, 75u, &frames);
        if (minutes > 99 || seconds > 59 || frames > 74)
            return -7;
        w0 = (0x10u << 24) | (minutes << 16) | (seconds << 8) | frames;
    }
    w1 = 1u << 24; /* byte 6: sector count */

    for (i = 0; i < 4; i++)
        REG32(XBUS_CMDSTAT) = (uint8_t)(w0 >> (24 - 8 * i));
    for (i = 0; i < 3; i++)
        REG32(XBUS_CMDSTAT) = (uint8_t)(w1 >> (24 - 8 * i));

    /* Wait for either sector data or an error status. */
    {
        uint32_t t = XBUS_TIMEOUT;
        int have_data = 0;
        while (t--) {
            uint32_t poll = REG32(XBUS_POLL);
            if (poll & POLL_DATA_VALID) {
                have_data = 1;
                break;
            }
            if (poll & POLL_STAT_VALID)
                break;
        }
        if (!have_data) {
            uint32_t reply[4], len, st;
            (void)drain_status(0x10, reply, &len, &st);
            return -3;
        }
    }

    /* The drive announces the whole sector; drain it without re-polling.
     *
     * CPU reads of the data FIFO advance it by exactly one byte per access,
     * independent of the CPU access width.  This is the documented reference
     * behaviour (opera_clio_peek -> opera_xbus_fifo_get_data for every CPU
     * read, including 32-bit reads) and was verified on 5DO and RePlay3DO.
     * The XBUS DMA path is different and is not used here.
     *
     * No data value is ever inspected to decide the transfer model.
     *
     * POLL_DATA_VALID is level-based and stays asserted after the sector has
     * been consumed (5DO), so it cannot be used to detect an over-transfer;
     * the drive guarantees exactly one sector once data is announced.
     */
    for (i = 0; i < XBUS_SECTOR_SIZE; i++)
        bytes[i] = (uint8_t)(REG32(XBUS_DATA) & 0xFFu);

    /* Data completion precedes status completion; the status reply carries
     * the drive's own error byte. */
    if (wait_mask(POLL_STAT_VALID)) {
        xbus_sync_state = 1;
        return -2;
    }

    {
        uint32_t reply[4], len, st;
        int r = drain_status(0x10, reply, &len, &st);
        if (r != 0)
            return -5;
        if (st & 0x10)
            return -4;
    }

    return 0;
}
