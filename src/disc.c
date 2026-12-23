/* SPDX-License-Identifier: MIT */
#include "disc.h"
#include "xbus.h"
#include "hw.h"
#include "log.h"
#include "util.h"

/* Absolute-frame addressing: MEI uses frame + 75*second + 4500*minute with
 * no lead-in subtraction. */

static uint8_t sector_buf[DISC_BLOCK_SIZE] __attribute__((aligned(4)));

static void delay_50ms(void)
{
    /* ~50 ms at 15.75 scanline transitions per millisecond. */
    volatile uint32_t n = 800000u;
    while (n--)
        ;
}

int disc_wait_ready(void)
{
    volatile uint32_t reply[4];
    uint32_t len = 0;
    int tries;

    for (tries = 0; tries < 80; tries++) {
        if (xbus_command(0x82000000u, 0, reply, &len) == 0 && len >= 2) {
            uint32_t status = xbus_reply_last_nonzero(reply, len);
            log_str("cd status ");
            log_hex(status);
            log_str("\n");
            if ((status & 0x80) && (status & 0x40) && !(status & 0x10)) {
                if (!(status & 0x20)) {
                    log_str("cd spin-up\n");
                    (void)xbus_command(0x02000000u, 0, reply, &len);
                }
                return 0;
            }
        }
        delay_50ms();
    }
    return -1;
}

int disc_track_start(uint32_t *first_block)
{
    volatile uint32_t reply[4];
    uint32_t len = 0;

    /* Disc information. */
    if (xbus_command(0x8B000000u, 0, reply, &len) != 0 || len < 4) {
        log_str("cd: disc info failed\n");
        return -1;
    }
    log_str("cd info discid=");
    log_hex(xbus_reply_byte(reply, 1));
    log_str(" first=");
    log_hex(xbus_reply_byte(reply, 2));
    log_str(" last=");
    log_hex(xbus_reply_byte(reply, 3));
    log_str("\n");
    if (xbus_reply_byte(reply, 2) != 1) {
        log_str("cd: first track not 1\n");
        return -1;
    }

    /* Session information (multisession flag). */
    if (xbus_command(0x8D000000u, 0, reply, &len) == 0 && len >= 2) {
        uint32_t flags = xbus_reply_byte(reply, 1);
        log_str("cd session flags=");
        log_hex(flags);
        log_str("\n");
        if (flags & 0x80) {
            log_str("cd: multisession unsupported\n");
            return -1;
        }
    }

    /* Track 1 TOC. */
    if (xbus_command(0x8C000100u, 0, reply, &len) != 0 || len < 8) {
        log_str("cd: TOC failed\n");
        return -1;
    }
    {
        uint32_t addrctl = xbus_reply_byte(reply, 2);
        uint32_t minute = xbus_reply_byte(reply, 5);
        uint32_t second = xbus_reply_byte(reply, 6);
        uint32_t frame = xbus_reply_byte(reply, 7);

        log_str("cd toc addrctl=");
        log_hex(addrctl);
        log_str(" track=");
        log_hex(xbus_reply_byte(reply, 3));
        log_str(" msf=");
        log_hex(minute);
        log_hex(second);
        log_hex(frame);
        log_str("\n");
        if (!(addrctl & 0x04)) {
            log_str("cd: track 1 is not digital data\n");
            return -1;
        }
        if (addrctl & 0x01) {
            log_str("cd: audio preemphasis on track 1\n");
            return -1;
        }
        if (addrctl & 0x08) {
            log_str("cd: four-channel audio on track 1\n");
            return -1;
        }
        *first_block = minute * 4500u + second * 75u + frame;
    }
    log_kvhex("cd first_block", *first_block);
    return 0;
}

static int label_valid(const uint8_t *b)
{
    int i;
    if (b[0] != 1)
        return 0;
    for (i = 1; i <= 5; i++)
        if (b[i] != 0x5A)
            return 0;
    return 1;
}

int disc_find_label(uint32_t first_block, uint8_t label[DISC_LABEL_SIZE],
                    uint32_t *label_block)
{
    static const uint32_t probes[] = { 0, 225, 0, 33011 };
    uint32_t i;

    for (i = 0; i < sizeof(probes) / sizeof(probes[0]); i++) {
        uint32_t phys = first_block + probes[i];
        if (xbus_read_block(phys, sector_buf) != 0) {
            log_str("cd: label read failed at ");
            log_hex(phys);
            log_str("\n");
            continue;
        }
        if (label_valid(sector_buf)) {
            mem_copy(label, sector_buf, DISC_LABEL_SIZE);
            *label_block = phys;
            log_kvhex("cd label block", phys);
            return 0;
        }
    }
    return -1;
}

int disc_read_romtags(uint32_t first_block, RomTag *tags, uint32_t max_tags,
                      uint32_t *count)
{
    uint32_t i, n = 0;

    if (xbus_read_block(first_block + 1, sector_buf) != 0) {
        log_str("cd: RomTag read failed\n");
        return -1;
    }

    for (i = 0; i + 32 <= DISC_BLOCK_SIZE && n < max_tags; i += 32) {
        const uint8_t *e = sector_buf + i;
        if (e[0] == 0)
            break;
        tags[n].subsystem = e[0];
        tags[n].type = e[1];
        tags[n].version = e[2];
        tags[n].revision = e[3];
        tags[n].flags = e[4];
        tags[n].type_specific = e[5];
        tags[n].offset = be32(e + 8);
        tags[n].size = be32(e + 12);
        n++;
    }
    *count = n;

    if (n == 0) {
        log_str("cd: empty RomTag table\n");
        return -1;
    }
    /* The table must terminate inside the sector. */
    if (i + 32 > DISC_BLOCK_SIZE) {
        log_str("cd: unterminated RomTag table\n");
        return -1;
    }

    for (i = 0; i < n; i++) {
        log_str("tag ");
        log_hex(tags[i].subsystem);
        log_str(":");
        log_hex(tags[i].type);
        log_str(" v");
        log_dec(tags[i].version);
        log_str(".");
        log_dec(tags[i].revision);
        log_str(" off=");
        log_hex(tags[i].offset);
        log_str(" size=");
        log_hex(tags[i].size);
        log_str("\n");
    }
    return 0;
}
