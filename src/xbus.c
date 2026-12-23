/* SPDX-License-Identifier: MIT */
#include "xbus.h"
#include "mei_reply.h"
#include "hw.h"
#include "log.h"

#define XBUS_TIMEOUT 4000000u

/*
 * MMIO access seam.
 *
 * Firmware accesses the XBUS registers through REG32().  The host test
 * defines these two macros to a fake FIFO model backed by an mmap'd page at
 * XBUS_BASE, so the driver logic can be exercised without hardware.  The
 * defaults are the real memory-mapped accesses.
 */
#ifndef XBUS_READ32
#define XBUS_READ32(a) REG32(a)
#endif
#ifndef XBUS_WRITE32
#define XBUS_WRITE32(a, v) (REG32(a) = (v))
#endif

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

/*
 * FIFO synchronisation state.  An abnormal reply marks the bus as needing
 * resynchronisation once; a failed resynchronisation leaves it failed and
 * every command and sector read is refused until xbus_recover() succeeds.
 */
enum xbus_sync_state {
    XBUS_SYNC_OK = 0, /* FIFOs are framed */
    XBUS_SYNC_NEEDED, /* an abnormal reply was seen; resync once */
    XBUS_SYNC_FAILED  /* resync failed; refuse until xbus_recover() */
};

static enum xbus_sync_state xbus_sync = XBUS_SYNC_OK;

#define XBUS_RESYNC_DRAIN 64u
/* Polls without a pending byte before the FIFO counts as quiet.  This is a
 * measured heuristic, not a hardware guarantee: it is far longer than the
 * observed inter-byte gaps of a reply and far shorter than XBUS_TIMEOUT. */
#define XBUS_RESYNC_IDLE  64u

/*
 * Drain a bounded amount and require the FIFO to stay empty for an idle
 * window before declaring it resynchronised.  A FIFO that is momentarily
 * empty in the middle of a late reply is therefore not mistaken for a
 * completed one.  This never resets the device: an OS-owned drive keeps its
 * configuration.
 */
static int xbus_resync(void)
{
    uint32_t drained = 0;
    uint32_t idle = 0;

    while (drained < XBUS_RESYNC_DRAIN) {
        if (XBUS_READ32(XBUS_POLL) & POLL_STAT_VALID) {
            (void)XBUS_READ32(XBUS_CMDSTAT);
            drained++;
            idle = 0;
        } else if (++idle >= XBUS_RESYNC_IDLE) {
            xbus_sync = XBUS_SYNC_OK;
            return 0;
        }
    }
    /* Drain bound reached: the FIFO is in sync only if nothing is pending. */
    if (!(XBUS_READ32(XBUS_POLL) & POLL_STAT_VALID)) {
        xbus_sync = XBUS_SYNC_OK;
        return 0;
    }
    xbus_sync = XBUS_SYNC_FAILED;
    return -1;
}

/* Explicit recovery entry for callers that know the bus may be desynced.
 * This is the only way out of XBUS_SYNC_FAILED. */
int xbus_recover(void)
{
    xbus_sync = XBUS_SYNC_NEEDED;
    return xbus_resync();
}

/* Gate every command path.  A failed resynchronisation keeps the bus
 * refused; a merely-needed one is retried once. */
static int xbus_ready(void)
{
    if (xbus_sync == XBUS_SYNC_FAILED)
        return -1;
    if (xbus_sync == XBUS_SYNC_NEEDED && xbus_resync() != 0)
        return -1;
    return 0;
}

static int wait_mask(uint32_t mask)
{
    uint32_t t = XBUS_TIMEOUT;
    while (t--) {
        if (XBUS_READ32(XBUS_POLL) & mask)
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
    int rc = 0;

    if (known) {
        /* Read exactly the protocol length; an empty FIFO in the middle is a
         * delayed reply, not the end of it. */
        for (count = 0; count < expected && count < 16; count++) {
            if (wait_mask(POLL_STAT_VALID)) {
                /* The rest of a late reply would desync the next command. */
                xbus_sync = XBUS_SYNC_NEEDED;
                rc = -2;
                break;
            }
            bytes[count] = (uint8_t)(XBUS_READ32(XBUS_CMDSTAT) & 0xFFu);
        }
        len = count;
        if (rc == 0 && len < expected) {
            xbus_sync = XBUS_SYNC_NEEDED;
            rc = -2;
        }
    } else {
        /* Unknown opcode: no protocol length is known, so collect until the
         * FIFO stays empty for a bounded idle period or the buffer is full. */
        uint32_t idle = 0;
        while (count < 16) {
            if (XBUS_READ32(XBUS_POLL) & POLL_STAT_VALID) {
                bytes[count++] = (uint8_t)(XBUS_READ32(XBUS_CMDSTAT) & 0xFFu);
                idle = 0;
            } else if (++idle > 64) {
                break;
            }
        }
        len = count;
    }

    if (rc == 0) {
        /* Anything still pending after the expected reply is an
         * over-response; drain a bounded residue so the next command starts
         * clean. */
        for (i = 0; i < 16 && (XBUS_READ32(XBUS_POLL) & POLL_STAT_VALID); i++) {
            (void)XBUS_READ32(XBUS_CMDSTAT);
            excess = 1;
        }
        if (excess || (XBUS_READ32(XBUS_POLL) & POLL_STAT_VALID))
            xbus_sync = XBUS_SYNC_NEEDED;

        if (excess)
            rc = -3;
        else if (len == 0)
            rc = -1;
        else if (mei_reply_parse(opcode, bytes, len, &st) != 0) {
            xbus_sync = XBUS_SYNC_NEEDED;
            rc = -4;
        }
    }

    /* Partial bytes are still reported on a timeout so the caller can see
     * how much of the reply arrived. */
    reply[0] = reply[1] = reply[2] = reply[3] = 0;
    for (i = 0; i < len; i++)
        reply[i >> 2] |= (uint32_t)bytes[i] << (8 * (3 - (i & 3)));
    *reply_len = len;
    if (status)
        *status = rc == 0 ? st : 0;
    return rc;
}

int xbus_attach(void)
{
    uint32_t t = XBUS_TIMEOUT;

    while (!(XBUS_READ32(XBUS_SETEXPCTL) & EXPCTL_CPUHASXBUS)) {
        if (!t--)
            return -1;
    }

    log_str("xbus expctl=");
    log_hex(XBUS_READ32(XBUS_SETEXPCTL));
    log_str(" dipir1=");
    log_hex(XBUS_READ32(XBUS_DIPIR1));
    log_str(" dipir2=");
    log_hex(XBUS_READ32(XBUS_DIPIR2));
    log_str("\n");

    XBUS_WRITE32(XBUS_SEL, 0); /* MEI unit 0 */

    /* Acknowledge media access (write one to clear) and drop the enables. */
    XBUS_WRITE32(XBUS_POLL, POLL_MEDIA_ACCESS);
    log_str("xbus poll after ack=");
    log_hex(XBUS_READ32(XBUS_POLL));
    log_str("\n");

    /* Drain any stale status bytes.  Residue beyond the bounded drain is a
     * failure: attaching is not successful while the FIFO is still framed
     * wrongly. */
    t = XBUS_RESYNC_DRAIN;
    while ((XBUS_READ32(XBUS_POLL) & POLL_STAT_VALID) && t--)
        (void)XBUS_READ32(XBUS_CMDSTAT);
    if (XBUS_READ32(XBUS_POLL) & POLL_STAT_VALID) {
        xbus_sync = XBUS_SYNC_NEEDED;
        return -1;
    }

    return 0;
}

void xbus_reset(void)
{
    XBUS_WRITE32(XBUS_POLL, POLL_RESET);
    XBUS_WRITE32(XBUS_POLL, 0);
    /* The FIFOs are reset, so any framing state derived from them is void. */
    xbus_sync = XBUS_SYNC_OK;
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
    if (xbus_ready() != 0) {
        log_str("cd: xbus not resynchronised; command refused\n");
        return -8;
    }
    for (i = 0; i < 4; i++)
        XBUS_WRITE32(XBUS_CMDSTAT, (uint8_t)(w0 >> (24 - 8 * i)));
    for (i = 0; i < 3; i++)
        XBUS_WRITE32(XBUS_CMDSTAT, (uint8_t)(w1 >> (24 - 8 * i)));

    if (wait_mask(POLL_STAT_VALID)) {
        xbus_sync = XBUS_SYNC_NEEDED;
        return -1;
    }

    r = drain_status(w0 >> 24, local, &len, status);
    for (i = 0; i < 4; i++)
        reply[i] = local[i];
    *reply_len = len;
    return r;
}

#define MSF_MAX_FRAME (99u * 4500u + 59u * 75u + 74u)

/*
 * Map a drain_status() result from the data path onto a read error that
 * keeps the causes distinguishable:
 *   -2 timeout, -5 malformed reply, -6 status residue.
 */
static int read_err(int r)
{
    switch (r) {
    case -3:
        return -6;
    case -4:
        return -5;
    case -1:
    case -2:
    default:
        return -2;
    }
}

/*
 * POLL_DATA_VALID is level-held after a transfer on 5DO, so it cannot bound
 * a drain loop.  Clear only a small fixed residue on an error path, where
 * leaving bytes behind would desync the following command.
 */
static void drain_data_residue(void)
{
    uint32_t i;
    for (i = 0; i < 16; i++)
        (void)XBUS_READ32(XBUS_DATA);
}

int xbus_read_block(uint32_t block, void *dst)
{
    uint8_t *bytes = (uint8_t *)dst;
    uint32_t w0, w1, i;
    uint32_t rem, minutes, seconds, frames;

    /* The command carries three binary MSF fields.  Reject an address that
     * cannot be represented before touching the FIFO at all (R-43). */
    if (block > MSF_MAX_FRAME) {
        log_str("cd: read block out of MSF range\n");
        return -7;
    }
    minutes = udivmod32(block, 4500u, &rem);
    seconds = udivmod32(rem, 75u, &frames);
    if (minutes > 99 || seconds > 59 || frames > 74) {
        log_str("cd: read block out of MSF range\n");
        return -7;
    }
    w0 = (0x10u << 24) | (minutes << 16) | (seconds << 8) | frames;
    w1 = 1u << 24; /* byte 6: sector count */

    if (xbus_ready() != 0) {
        log_str("cd: xbus not resynchronised; read refused\n");
        return -8;
    }

    for (i = 0; i < 4; i++)
        XBUS_WRITE32(XBUS_CMDSTAT, (uint8_t)(w0 >> (24 - 8 * i)));
    for (i = 0; i < 3; i++)
        XBUS_WRITE32(XBUS_CMDSTAT, (uint8_t)(w1 >> (24 - 8 * i)));

    /* Wait for either sector data or an error status. */
    {
        uint32_t t = XBUS_TIMEOUT;
        int have_data = 0, saw_status = 0;
        while (t--) {
            uint32_t poll = XBUS_READ32(XBUS_POLL);
            if (poll & POLL_DATA_VALID) {
                have_data = 1;
                break;
            }
            if (poll & POLL_STAT_VALID) {
                saw_status = 1;
                break;
            }
        }
        if (!have_data) {
            uint32_t reply[4], len = 0, st = 0;
            int r;
            /* Neither flag after a full timeout: no reply is coming, and a
             * second wait would only double the stall. */
            if (!saw_status) {
                xbus_sync = XBUS_SYNC_NEEDED;
                return -2;
            }
            r = drain_status(0x10, reply, &len, &st);
            if (r == 0) {
                if (st & 0x10) {
                    drain_data_residue();
                    return -4;
                }
                return -2; /* a status without data leaves nothing to read */
            }
            return read_err(r);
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
        bytes[i] = (uint8_t)(XBUS_READ32(XBUS_DATA) & 0xFFu);

    /* Data completion precedes status completion; the status reply carries
     * the drive's own error byte. */
    if (wait_mask(POLL_STAT_VALID)) {
        xbus_sync = XBUS_SYNC_NEEDED;
        drain_data_residue();
        return -2;
    }

    {
        uint32_t reply[4], len = 0, st = 0;
        int r = drain_status(0x10, reply, &len, &st);
        if (r != 0) {
            drain_data_residue();
            return read_err(r);
        }
        if (st & 0x10) {
            drain_data_residue();
            return -4;
        }
    }

    return 0;
}
