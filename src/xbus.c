/* SPDX-License-Identifier: MIT */
#include "xbus.h"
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
 * Status and data are read with 32-bit loads.  On the reference hardware a
 * 32-bit load takes four FIFO bytes (big endian); some cores advance the FIFO
 * by one byte per access instead.  For data this is detected from the FIFO
 * fill level (never from the data values): after 512 word reads, remaining
 * data means each access consumed one byte.
 */

/* Short bounded wait used to distinguish an empty FIFO from a slow one. */
static int wait_mask_short(uint32_t mask)
{
    uint32_t t = 200000u;
    while (t--) {
        if (REG32(XBUS_POLL) & mask)
            return 0;
    }
    return -1;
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

/* Expected MEI reply length per opcode (opcode + payload + drive status).
 * Zero means "unknown", in which case the reply is drained until the FIFO
 * stays empty. */
static uint32_t reply_length(uint32_t op)
{
    switch (op) {
    case 0x02: return 2;
    case 0x10: return 2;
    case 0x82: return 10;
    case 0x8B: return 8;
    case 0x8C: return 10;
    case 0x8D: return 8;
    default: return 0;
    }
}

/* Collect a status reply into a canonical 16-byte big-endian buffer.
 *
 * Returns the number of valid reply bytes when the expected length was
 * reached (or when no length is known), or -1 for an incomplete reply.
 * After the expected length is reached the FIFO is still drained until it
 * stays empty, so a longer-than-expected reply leaves no residue. */
static int drain_status(uint32_t expected, uint32_t reply[4],
                        uint32_t *reply_len)
{
    uint32_t raw[16];
    uint32_t count = 0, need = 0, valid, max_raw = 16;
    uint32_t packed = 0, decided = 0, idle = 0, i;

    while (count < max_raw) {
        if (REG32(XBUS_POLL) & POLL_STAT_VALID) {
            raw[count++] = REG32(XBUS_CMDSTAT);
            idle = 0;
            if (!decided) {
                packed = raw[0] > 0xFFu;
                decided = 1;
                /* Four reply bytes per access: at most four words fit in
                 * the 16-byte canonical buffer. */
                max_raw = packed ? 4u : 16u;
                if (expected)
                    need = packed ? (expected + 3u) / 4u : expected;
            }
        } else if (!count || (need && count < need)) {
            if (++idle > 100000u)
                break;
        } else if (++idle > 2000u) {
            break;
        }
    }

    reply[0] = reply[1] = reply[2] = reply[3] = 0;
    if (count == 0) {
        *reply_len = 0;
        return expected ? -1 : 0;
    }
    if (packed) {
        for (i = 0; i < count && i < 4; i++)
            reply[i] = raw[i];
        *reply_len = count * 4;
    } else {
        for (i = 0; i < count; i++)
            reply[i >> 2] |= (raw[i] & 0xFFu) << (8 * (3 - (i & 3)));
        *reply_len = count;
    }
    valid = *reply_len;
    if (valid > 16) {
        /* Cannot happen with max_raw, but never report more than stored. */
        *reply_len = 16;
        valid = 16;
    }
    if (expected && valid < expected)
        return -1;
    return (int)valid;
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
                 uint32_t *reply_len)
{
    uint32_t i;
    uint32_t local[4];

    for (i = 0; i < 4; i++)
        REG32(XBUS_CMDSTAT) = (uint8_t)(w0 >> (24 - 8 * i));
    for (i = 0; i < 3; i++)
        REG32(XBUS_CMDSTAT) = (uint8_t)(w1 >> (24 - 8 * i));

    if (wait_mask(POLL_STAT_VALID))
        return -1;

    {
        int r = drain_status(reply_length(w0 >> 24), local, reply_len);
        for (i = 0; i < 4; i++)
            reply[i] = local[i];
        return r < 0 ? -2 : 0;
    }
}

int xbus_read_block(uint32_t block, void *dst)
{
    uint32_t *words = (uint32_t *)dst;
    uint8_t *bytes = (uint8_t *)dst;
    uint32_t w0, w1, i;

    {
        uint32_t rem, minutes, seconds, frames;
        minutes = udivmod32(block, 4500u, &rem);
        seconds = udivmod32(rem, 75u, &frames);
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
            uint32_t reply[4], len;
            drain_status(reply_length(w0 >> 24), reply, &len);
            return -3;
        }
    }

    /* The drive announces the whole sector; drain it without re-polling.
     * Read 512 words.  If the FIFO still holds data, each 32-bit access
     * consumed a single byte, so compact the 512 bytes already read and
     * drain the rest one byte per access.  This never inspects the data
     * values. */
    for (i = 0; i < XBUS_SECTOR_SIZE / 4; i++)
        words[i] = REG32(XBUS_DATA);
    if (wait_mask_short(POLL_DATA_VALID) == 0) {
        for (i = 0; i < XBUS_SECTOR_SIZE / 4; i++)
            bytes[i] = (uint8_t)(words[i] & 0xFFu);
        for (i = XBUS_SECTOR_SIZE / 4; i < XBUS_SECTOR_SIZE; i++)
            bytes[i] = (uint8_t)(REG32(XBUS_DATA) & 0xFFu);
    }

    if (wait_mask(POLL_STAT_VALID))
        return -2;

    {
        uint32_t reply[4], len;
        int r = drain_status(reply_length(w0 >> 24), reply, &len);
        if (r < 0)
            return -5;
        if (len >= 2 && (xbus_reply_last_nonzero(reply, len) & 0x10))
            return -4;
    }

    return 0;
}
