/* SPDX-License-Identifier: MIT */
#include "disc.h"
#include "xbus.h"
#include "hw.h"
#include "log.h"
#include "util.h"
#include "display.h"

/* Absolute-frame addressing: MEI uses frame + 75*second + 4500*minute with
 * no lead-in subtraction. */

static uint8_t sector_buf[DISC_BLOCK_SIZE] __attribute__((aligned(4)));
static uint32_t disc_track_first;
static uint32_t disc_end_block;
static int disc_media_valid;

uint32_t disc_last_block(void)
{
    return disc_media_valid ? disc_end_block : 0;
}

int disc_media_known(void)
{
    return disc_media_valid;
}

uint32_t disc_first_block(void)
{
    return disc_media_valid ? disc_track_first : 0;
}

void disc_invalidate_media(void)
{
    disc_media_valid = 0;
    disc_track_first = 0;
    disc_end_block = 0;
}

/* Is the block range [first, first + count) inside the current media?
 * The disc-information end is treated as the last addressable block
 * (inclusive), matching the observed MEI reply; the range is rejected when
 * the end is unknown rather than assumed to be unbounded.  The shared
 * validation lives in disc_parse.h so the loader applies the same rules. */
int disc_range_ok(uint32_t first, uint32_t count)
{
    if (!disc_media_valid)
        return 0;
    return disc_range_valid(first, count, disc_track_first, disc_end_block);
}

static void delay_50ms(void)
{
    /* Historical retry-pacing constant (not a calibrated 50 ms).  Poll the
     * logo timer once per chunk (gap << one frame) so VCNT wraps are counted
     * without stretching the delay. */
    uint32_t chunks = 195u;
    volatile uint32_t n;

    while (chunks--) {
        n = 4096u;
        while (n--)
            ;
        display_logo_poll();
    }
    n = 800000u - 195u * 4096u; /* 1280 */
    while (n--)
        ;
    display_logo_poll();
}

static int drive_status(uint32_t *status)
{
    volatile uint32_t reply[4];
    uint32_t len = 0;
    XbusCommand command;

    xbus_cmd_status(&command);
    if (xbus_command_ex(command, reply, &len, status) != 0 || len < 2)
        return -1;
    return 0;
}

/* Shared readiness predicate: closed door, disc present, spinning,
 * no drive error and the ready bit set. */
static int status_ready(uint32_t status)
{
    return !(status & 0x10) && (status & 0x80) && (status & 0x40) &&
           (status & 0x20) && (status & 0x01);
}

int disc_wait_ready(void)
{
    uint32_t status = 0;
    int tries;
    int failures = 0;
    int proved = 0;

    for (tries = 0; tries < 80; tries++) {
        if (drive_status(&status) != 0) {
            failures++;
            log_str("cd: status command failed\n");
            if (failures == 1) {
                /* Bounded recovery attempt: a failed XBUS resync would
                 * otherwise make CD I/O terminal for the rest of the boot. */
                log_str("cd: attempting XBUS recovery\n");
                (void)xbus_recover();
            } else if (!proved) {
                /* The reset leaves the data path unproven: only a real
                 * sector read can prove it before status commands are
                 * accepted again. */
                proved = 1;
                log_str("cd: proving the CD data path\n");
                if (xbus_read_block(0, sector_buf) != 0) {
                    log_str("cd: CD data path unusable; giving up\n");
                    return -1;
                }
            } else {
                log_str("cd: CD transport unusable; giving up\n");
                return -1;
            }
        } else {
            failures = 0;
            log_str("cd status ");
            log_hex(status);
            log_str("\n");
            if (status & 0x10) {
                log_str("cd: drive error\n");
            } else if (!(status & 0x80)) {
                log_str("cd: door open\n");
            } else if (!(status & 0x40)) {
                log_str("cd: no disc\n");
            } else {
                if (!(status & 0x20)) {
                    volatile uint32_t srep[4];
                    uint32_t slen = 0;
                    log_str("cd: spin-up\n");
                    uint32_t st = 0;
                    XbusCommand spin;

                    xbus_cmd_spin_up(&spin);
                    if (xbus_command_ex(spin, srep, &slen, &st) != 0) {
                        log_str("cd: spin-up command failed\n");
                    } else {
                        log_str("cd: spin-up status ");
                        log_hex(st);
                        log_str("\n");
                        if (st & 0x10) {
                            delay_50ms();
                            continue;
                        }
                    }
                    /* The drive becomes ready asynchronously: re-poll. */
                    if (drive_status(&status) != 0)
                        status = 0;
                    log_str("cd: re-poll status ");
                    log_hex(status);
                    log_str("\n");
                }
                if (status_ready(status))
                    return 0;
                log_str("cd: waiting for ready\n");
            }
        }
        delay_50ms();
    }
    log_str("cd: drive not ready (timeout)\n");
    return -1;
}

int disc_track_start(uint32_t *first_block)
{
    volatile uint32_t reply[4];
    uint32_t len = 0;

    /* A new inquiry replaces any information from earlier media. */
    disc_invalidate_media();

    /* Disc information. */
    uint32_t status = 0;
    XbusCommand command;

    xbus_cmd_disc_info(&command);
    if (xbus_command_ex(command, reply, &len, &status) != 0 || len < 7) {
        log_str("cd: disc info failed\n");
        return -1;
    }
    if (status & 0x10) {
        log_str("cd: disc info drive error\n");
        return -1;
    }
    {
        uint32_t em = xbus_reply_byte(reply, 4);
        uint32_t es = xbus_reply_byte(reply, 5);
        uint32_t ef = xbus_reply_byte(reply, 6);
        log_str("cd info discid=");
        log_hex(xbus_reply_byte(reply, 1));
        log_str(" first=");
        log_hex(xbus_reply_byte(reply, 2));
        log_str(" last=");
        log_hex(xbus_reply_byte(reply, 3));
        log_str(" end=");
        log_hex(em);
        log_hex(es);
        log_hex(ef);
        log_str("\n");
        if (xbus_reply_byte(reply, 2) != 1) {
            log_str("cd: first track not 1\n");
            return -1;
        }
        if (xbus_reply_byte(reply, 3) < 1) {
            log_str("cd: no tracks\n");
            return -1;
        }
        if (em > 99 || es > 59 || ef > 74) {
            log_str("cd: invalid disc end MSF\n");
            return -1;
        }
        disc_end_block = em * 4500u + es * 75u + ef;
    }

    /* Session information (multisession flag).  A failed command or a
     * drive error means the flag is unknown: the payload is not interpreted
     * as flags in that case (R-45). */
    {
        int have_session = 0;
        uint32_t flags = 0;
        xbus_cmd_session_info(&command);
        if (xbus_command_ex(command, reply, &len, &status) != 0 ||
            len < 2) {
            log_str("cd: session information unavailable\n");
        } else if (status & 0x10) {
            log_str("cd: session information drive error\n");
        } else {
            flags = xbus_reply_byte(reply, 1);
            have_session = 1;
            log_str("cd session flags=");
            log_hex(flags);
            log_str("\n");
        }
        if (have_session && (flags & 0x80)) {
            log_str("cd: multisession unsupported\n");
            return -1;
        }
        if (!have_session)
            log_str("cd: assuming a single session\n");
    }

    /* Track 1 TOC. */
    xbus_cmd_toc(1, &command);
    if (xbus_command_ex(command, reply, &len, &status) != 0 || len < 8) {
        log_str("cd: TOC failed\n");
        return -1;
    }
    if (status & 0x10) {
        log_str("cd: TOC drive error\n");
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
        if (xbus_reply_byte(reply, 3) != 1) {
            log_str("cd: TOC track mismatch\n");
            return -1;
        }
        if (minute > 99 || second > 59 || frame > 74) {
            log_str("cd: invalid track MSF\n");
            return -1;
        }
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
        /* Binary MSF components (not BCD), per the MEI protocol. */
        *first_block = minute * 4500u + second * 75u + frame;
    }
    if (*first_block > disc_end_block) {
        log_str("cd: track start beyond disc end\n");
        return -1;
    }
    disc_track_first = *first_block;
    disc_media_valid = 1;
    log_kvhex("cd first_block", *first_block);
    return 0;
}

int disc_find_label(uint32_t first_block, uint8_t label[DISC_LABEL_SIZE],
                    uint32_t *label_block)
{
    /* Candidate offsets of the volume label from track 1's first block.
     * The table used to list 0 twice; a failed read is retried by the next
     * probe only when it has a distinct offset, so the duplicate was
     * removed.  Ranges are checked against the disc end before reading. */
    static const uint32_t probes[] = { 0, 225, 33011 };
    uint32_t i;

    for (i = 0; i < sizeof(probes) / sizeof(probes[0]); i++) {
        uint32_t phys;
        if (first_block > 0xFFFFFFFFu - probes[i]) {
            log_str("cd: label probe overflow\n");
            continue;
        }
        phys = first_block + probes[i];
        if (!disc_range_ok(phys, 1)) {
            log_str("cd: label probe beyond disc end ");
            log_hex(phys);
            log_str("\n");
            continue;
        }
        {
            int rr = xbus_read_block(phys, sector_buf);
            if (rr != 0) {
                log_str("cd: label read failed at ");
                log_hex(phys);
                log_str(" err ");
                log_hex((uint32_t)-rr);
                log_str("\n");
                continue;
            }
        }
        if (disc_label_valid(sector_buf)) {
            mem_copy(label, sector_buf, DISC_LABEL_SIZE);
            *label_block = phys;
            log_kvhex("cd label block", phys);
            return 0;
        }
    }
    return -1;
}

int disc_read_romtags(uint32_t table_block, RomTag *tags, uint32_t max_tags,
                      uint32_t *count)
{
    uint32_t i;
    int n;

    if (!disc_range_ok(table_block, 1)) {
        log_str("cd: RomTag block beyond disc end\n");
        return -1;
    }
    if (xbus_read_block(table_block, sector_buf) != 0) {
        log_str("cd: RomTag read failed\n");
        return -1;
    }

    n = romtag_parse(sector_buf, tags, max_tags);
    if (n <= 0) {
        log_str(n == 0 ? "cd: empty RomTag table\n"
                       : "cd: unterminated RomTag table\n");
        return -1;
    }
    *count = (uint32_t)n;

    for (i = 0; i < *count; i++) {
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
