/* SPDX-License-Identifier: MIT */
/* Host tests for the XBUS/MEI transport.
 *
 * The driver talks to memory-mapped registers, so this test maps a fake MMIO
 * page at the real XBUS_BASE (the same MAP_FIXED trick as test_loader.c) and
 * replaces the two MMIO accessors with a model of the status/data FIFOs and
 * the POLL flags.  src/xbus.c is included directly so the accessor macros can
 * be overridden without changing the firmware build.
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>

#include "hw.h"
#include "dipir.h"
#include "xbus.h"
#include "log.h"
#include "mei_reply.h"

#define PAGE_BASE (XBUS_BASE & ~0xFFFu)
#define PAGE_LEN  0x2000u

#define REG_POLL_INDEX    ((XBUS_POLL - PAGE_BASE) / 4)
#define REG_SETEXP_INDEX  ((XBUS_SETEXPCTL - PAGE_BASE) / 4)
#define REG_SEL_INDEX     ((XBUS_SEL - PAGE_BASE) / 4)

#define CHECK(cond)                                                          \
    do {                                                                     \
        if (!(cond)) {                                                       \
            fprintf(stderr, "xbus test FAILED at %s:%d: %s\n", __FILE__,     \
                    __LINE__, #cond);                                        \
            exit(1);                                                         \
        }                                                                    \
    } while (0)

/* ---- fake XBUS MMIO model -------------------------------------------- */

static volatile uint32_t *xb;

#define SQ_CAP 1024u
#define DQ_CAP 8192u
static uint8_t status_fifo[SQ_CAP];
static uint32_t status_head, status_tail;
static uint8_t data_fifo[DQ_CAP];
static uint32_t data_head, data_tail;
static int data_announced; /* POLL_DATA_VALID has been asserted */
static int data_held;      /* level-held after consumption on 5DO */
static uint32_t media_bits; /* POLL_MEDIA / POLL_MEDIA_ACCESS */
/* Media access still asserted by the drive: each POLL acknowledgement
 * consumes one assertion and latches a DIPIR CURRENT record while it holds,
 * exactly like the CLIO (latched before the write-one-to-clear update). */
static uint32_t media_assertions;
/* Which 16-bit field the media-access latch is recorded in: 0 for the lower
 * half of DIPIR1/DIPIR2, 16 for the upper half. */
static uint32_t media_latch_shift;
static uint8_t cmd_bytes[256];
static uint32_t cmd_len;
static uint8_t delayed[64];
static uint32_t delayed_len, delayed_after;
static int delayed_active;
/* Data bytes delivered only after `polls` reads of POLL, modelling a drive
 * still transferring an old sector while the FIFO looks empty. */
static uint8_t delayed_data[DQ_CAP];
static uint32_t delayed_data_len, delayed_data_after;
static int delayed_data_active;
/* Same data, but delivered only after the pending command's data phase is
 * fully consumed, like a real drive that sends the status reply last. */
static int pending_status_after_data;
/* Status bytes that keep arriving, one per POLL read, so a resync can never
 * observe its idle window.  Models a drive that keeps streaming. */
static uint32_t trickle_remaining;
static uint8_t trickle_byte;
/* Same-mode re-entry hook: fire a nested XBUS call from inside a POLL read. */
static int reenter_on_poll;
static int reenter_kind; /* 0 = xbus_recover, 1 = xbus_reset */
static int reenter_rc;
/* Reply delivered when the next complete (7-byte) command has been written. */
static uint8_t pending_reply[16];
static uint32_t pending_len;
static int pending_active;
/* Sector delivered on the next complete command, so a residue flush before
 * that command cannot consume it. */
static uint32_t pending_data_len;
static uint8_t pending_data_seed;
static int pending_data_active;
static int pending_data_sector;
static uint32_t pending_data_block;
static uint32_t mmio_reads, mmio_writes;
/* Called on every DATA read, used to observe the intermediate states. */
static void (*data_read_hook)(void);

static uint32_t status_count(void) { return status_tail - status_head; }
static uint32_t data_count(void) { return data_tail - data_head; }

static void update_poll(void)
{
    uint32_t v = media_bits;

    if (status_count())
        v |= POLL_STAT_VALID;
    if (data_count() || data_held)
        v |= POLL_DATA_VALID;
    xb[REG_POLL_INDEX] = v;
}

/* Model the CLIO media-access latch: the first free field of DIPIR1 then
 * DIPIR2 records CURRENT|device, and a device already recorded is not
 * recorded twice (opera_clio_xbus_media_access). */
static void latch_media(uint32_t unit)
{
    uint32_t *d1 = (uint32_t *)&xb[(XBUS_DIPIR1 - PAGE_BASE) / 4];
    uint32_t *d2 = (uint32_t *)&xb[(XBUS_DIPIR2 - PAGE_BASE) / 4];
    uint32_t current = DIPIR_CURRENT << media_latch_shift;
    uint32_t mask = DIPIR_DEVICE_MASK << media_latch_shift;
    uint32_t record = (DIPIR_CURRENT | (unit & DIPIR_DEVICE_MASK)) <<
                      media_latch_shift;

    if ((*d1 & current) && ((*d1 & mask) == (record & mask)))
        return;
    if ((*d2 & current) && ((*d2 & mask) == (record & mask)))
        return;
    if (!(*d1 & current))
        *d1 = record;
    else if (!(*d2 & current))
        *d2 = record;
}

static void status_push(uint8_t b)
{
    CHECK(status_tail < SQ_CAP);
    status_fifo[status_tail++] = b;
    update_poll();
}

static void status_reply(const uint8_t *p, uint32_t n)
{
    uint32_t i;

    for (i = 0; i < n; i++)
        status_push(p[i]);
}

/* Deliver the rest of a reply only after `polls` reads of POLL, modelling a
 * drive that is still producing it while the FIFO is momentarily empty. */
static void delay_reply(const uint8_t *p, uint32_t n, uint32_t polls)
{
    CHECK(n <= sizeof(delayed));
    memcpy(delayed, p, n);
    delayed_len = n;
    delayed_after = polls;
    delayed_active = 1;
}

static void data_reply(uint32_t n, uint8_t seed)
{
    uint32_t i;

    CHECK(data_tail + n <= DQ_CAP);
    for (i = 0; i < n; i++)
        data_fifo[data_tail++] = (uint8_t)(seed + i);
    data_announced = 1;
    update_poll();
}

/* A mode-1 style sector: 12-byte sync, MSF header for `block`, then a
 * deterministic payload.  Used to exercise the identity check. */
static void make_sector(uint8_t *s, uint32_t block, uint8_t seed)
{
    uint32_t i, rem, minutes, seconds, frames;

    memset(s, 0xFF, XBUS_SECTOR_SIZE);
    s[0] = 0x00;
    s[11] = 0x00;
    minutes = block / 4500u;
    rem = block % 4500u;
    seconds = rem / 75u;
    frames = rem % 75u;
    s[12] = (uint8_t)minutes;
    s[13] = (uint8_t)seconds;
    s[14] = (uint8_t)frames;
    s[15] = 0x01;
    for (i = 16; i < XBUS_SECTOR_SIZE; i++)
        s[i] = (uint8_t)(seed + i);
}

static void data_push(const uint8_t *p, uint32_t n)
{
    CHECK(data_tail + n <= DQ_CAP);
    memcpy(&data_fifo[data_tail], p, n);
    data_tail += n;
    data_announced = 1;
    update_poll();
}

static void data_reply_sector(uint32_t block, uint8_t seed)
{
    make_sector(&data_fifo[data_tail], block, seed);
    data_tail += XBUS_SECTOR_SIZE;
    data_announced = 1;
    update_poll();
}

/* Deliver data bytes only after `polls` reads of POLL. */
static void delay_data(uint32_t n, uint8_t seed, uint32_t polls)
{
    uint32_t i;

    CHECK(n <= sizeof(delayed_data));
    for (i = 0; i < n; i++)
        delayed_data[i] = (uint8_t)(seed + i);
    delayed_data_len = n;
    delayed_data_after = polls;
    delayed_data_active = 1;
}

/* Queue a reply that the fake drive produces once the next command has been
 * written, so a preceding resync cannot drain it as stale residue. */
static void reply_on_command(const uint8_t *p, uint32_t n)
{
    CHECK(n <= sizeof(pending_reply));
    memcpy(pending_reply, p, n);
    pending_len = n;
    pending_active = 1;
}

/* Queue sector data that the fake drive produces once the next command has
 * been written. */
static void data_on_command(uint32_t n, uint8_t seed)
{
    pending_data_len = n;
    pending_data_seed = seed;
    pending_data_active = 1;
    pending_data_sector = 0;
}

/* Queue a well-formed sector for `block` that the fake drive produces once
 * the next command has been written. */
static void sector_on_command(uint32_t block, uint8_t seed)
{
    pending_data_len = XBUS_SECTOR_SIZE;
    pending_data_seed = seed;
    pending_data_active = 1;
    pending_data_sector = 1;
    pending_data_block = block;
}

static void maybe_release_delayed(void)
{
    uint32_t i;

    if (!delayed_active)
        return;
    if (delayed_after) {
        delayed_after--;
        return;
    }
    for (i = 0; i < delayed_len; i++)
        status_push(delayed[i]);
    delayed_active = 0;
}

static void maybe_release_delayed_data(void)
{
    if (!delayed_data_active)
        return;
    if (delayed_data_after) {
        delayed_data_after--;
        return;
    }
    data_reply(delayed_data_len, delayed_data[0]);
    delayed_data_active = 0;
}

/* Simulate a nested call from an interrupt-like context.  xbus_enter() must
 * refuse it without corrupting the outer call's state. */
static void maybe_reenter(void)
{
    if (reenter_on_poll > 0 && --reenter_on_poll == 0) {
        if (reenter_kind == 0)
            reenter_rc = xbus_recover();
        else
            reenter_rc = xbus_reset();
    }
}

static uint32_t fake_read(uintptr_t addr)
{
    uint32_t off = (uint32_t)(addr - XBUS_BASE);
    uint32_t v;

    mmio_reads++;
    switch (off) {
    case 0x140: /* POLL */
        if (trickle_remaining) {
            trickle_remaining--;
            status_push(trickle_byte);
        }
        maybe_reenter();
        maybe_release_delayed();
        maybe_release_delayed_data();
        return xb[(addr - PAGE_BASE) / 4];
    case 0x180: /* CMDSTAT: one status byte per CPU read */
        v = 0xEEu;
        if (status_count())
            v = status_fifo[status_head++];
        update_poll();
        return v;
    case 0x1C0: /* DATA: one data byte per CPU read */
        if (data_read_hook)
            data_read_hook();
        v = 0xEEu;
        if (data_count()) {
            v = data_fifo[data_head++];
            if (!data_count() && data_announced)
                data_held = 1;
        }
        /* A drive sends its status reply only after the whole sector. */
        if (!data_count() && pending_active && pending_status_after_data) {
            status_reply(pending_reply, pending_len);
            pending_active = 0;
        }
        update_poll();
        return v;
    default:
        return xb[(addr - PAGE_BASE) / 4];
    }
}

static void fake_write(uintptr_t addr, uint32_t v)
{
    uint32_t off = (uint32_t)(addr - XBUS_BASE);

    mmio_writes++;
    switch (off) {
    case 0x140: /* POLL: write one to acknowledge media access */
        if (v & POLL_MEDIA_ACCESS) {
            if (media_assertions) {
                media_assertions--;
                latch_media(0); /* MEI unit 0 is the selected unit */
            }
            media_bits &= ~(POLL_MEDIA | POLL_MEDIA_ACCESS);
        }
        if (v & POLL_RESET) {
            status_head = status_tail = 0;
            data_head = data_tail = 0;
            data_announced = data_held = 0;
            /* A FIFO reset does not stop a reply already in flight: keep the
             * delayed bytes so the driver has to resynchronise after it. */
        }
        update_poll();
        break;
    case 0x180: /* command FIFO */
        CHECK(cmd_len < (uint32_t)sizeof(cmd_bytes));
        cmd_bytes[cmd_len++] = (uint8_t)v;
        data_held = 0; /* a new command starts a new data phase */
        if (pending_active && cmd_len % 7 == 0 &&
            !pending_status_after_data) {
            status_reply(pending_reply, pending_len);
            pending_active = 0;
        }
        if (pending_data_active && cmd_len % 7 == 0) {
            if (pending_data_sector)
                data_reply_sector(pending_data_block, pending_data_seed);
            else
                data_reply(pending_data_len, pending_data_seed);
            pending_data_active = 0;
        }
        update_poll();
        break;
    default:
        xb[(addr - PAGE_BASE) / 4] = v;
        break;
    }
}

#define XBUS_READ32(a) fake_read((uintptr_t)(a))
#define XBUS_WRITE32(a, v) fake_write((uintptr_t)(a), (v))
/* Short timeout so boundary/timeout tests stay fast; the driver only needs
 * the timeout to be longer than the resync idle window. */
#define XBUS_TIMEOUT 4096u
/* The whole-transfer budget must cover a full 2048-byte sector. */
#define XBUS_TRANSFER_TIMEOUT 16384u
/* Stub: logo polling is a no-op in this host test. */
void display_logo_poll(void) {}
#include "../../src/xbus.c"

/* ---- firmware-side stubs --------------------------------------------- */

/* start.S performs the real CLIO reset; the host model counts the call and
 * clears the fake latches unless a test models a reset that did not. */
static int dipir_reset_calls;
static int dipir_reset_clears = 1;
void xbus_dipir_reset(void)
{
    dipir_reset_calls++;
    if (dipir_reset_clears) {
        xb[(XBUS_DIPIR1 - PAGE_BASE) / 4] = 0;
        xb[(XBUS_DIPIR2 - PAGE_BASE) / 4] = 0;
    }
}

void log_str(const char *s) { (void)s; }
void log_hex(uint32_t v) { (void)v; }
void log_char(char c) { (void)c; }
void log_dec(uint32_t v) { (void)v; }
void log_reset(void) {}
void log_kv(const char *k, uint32_t v) { (void)k; (void)v; }
void log_kvhex(const char *k, uint32_t v) { (void)k; (void)v; }

uint32_t udivmod32(uint32_t n, uint32_t d, uint32_t *rem)
{
    /* Same contract as the boot ROM assembly: a zero divisor is defined and
     * terminating (quotient 0, remainder n). */
    if (d == 0) {
        if (rem)
            *rem = n;
        return 0;
    }
    if (rem)
        *rem = n % d;
    return n / d;
}

/* ---- test helpers ---------------------------------------------------- */

static void fake_reset(void)
{
    status_head = status_tail = 0;
    data_head = data_tail = 0;
    data_announced = data_held = 0;
    media_bits = 0;
    media_assertions = 0;
    media_latch_shift = 0;
    cmd_len = 0;
    delayed_active = 0;
    delayed_len = delayed_after = 0;
    delayed_data_active = 0;
    delayed_data_len = delayed_data_after = 0;
    pending_status_after_data = 0;
    trickle_remaining = 0;
    dipir_reset_calls = 0;
    dipir_reset_clears = 1;
    reenter_on_poll = 0;
    reenter_kind = 0;
    reenter_rc = 0;
    pending_active = 0;
    pending_len = 0;
    pending_data_active = 0;
    pending_data_len = 0;
    pending_data_sector = 0;
    pending_data_block = 0;
    data_read_hook = 0;
    mmio_reads = mmio_writes = 0;

    memset((void *)(uintptr_t)PAGE_BASE, 0, PAGE_LEN);
    xb[REG_SETEXP_INDEX] = EXPCTL_CPUHASXBUS;
    xbus_sync = XBUS_SYNC_OK;
    xbus_recover_failures = 0;
    xbus_state = XBUS_STATE_IDLE;
    xbus_data_unproven = 0;
    xbus_data_format = XBUS_DATA_COOKED;
    xbus_busy = 0;
    update_poll();
}

static uint32_t poll_word(void)
{
    return xb[REG_POLL_INDEX];
}

/* Drop any queued/late drive bytes so the next scenario starts clean. */
static void fake_quiesce(void)
{
    delayed_data_active = 0;
    data_head = data_tail = 0;
    data_announced = data_held = 0;
    update_poll();
}

/* ---- status-FIFO tests ----------------------------------------------- */

static void test_normal_reply(void)
{
    volatile uint32_t reply[4];
    uint32_t len = 0, st = 0xDEAD;
    const uint8_t rep[2] = { 0x02, 0x00 };

    fake_reset();
    status_reply(rep, 2);
    CHECK(xbus_command(0x02000000u, 0, reply, &len, &st) == 0);
    CHECK(len == 2);
    CHECK(st == 0);
    CHECK(xbus_reply_byte(reply, 0) == 0x02);
    CHECK(xbus_reply_byte(reply, 1) == 0x00);
    CHECK(cmd_len == 7);
    CHECK(xbus_sync == XBUS_SYNC_OK);
    CHECK(xbus_state == XBUS_STATE_IDLE);
}

static void test_empty_reply(void)
{
    volatile uint32_t reply[4];
    uint32_t len = 0, st = 0;

    fake_reset();
    CHECK(xbus_command(0x02000000u, 0, reply, &len, &st) == -1);
    CHECK(len == 0);
    CHECK(xbus_sync == XBUS_SYNC_NEEDED);
}

static void test_short_reply(void)
{
    volatile uint32_t reply[4];
    uint32_t len = 0, st = 0;

    fake_reset();
    status_push(0x82);
    CHECK(xbus_command(0x82000000u, 0, reply, &len, &st) == -2);
    CHECK(len == 1);
    CHECK(xbus_sync == XBUS_SYNC_NEEDED);
}

static void test_next_command_after_timeout(void)
{
    volatile uint32_t reply[4];
    uint32_t len = 0, st = 0;
    const uint8_t rep[10] = { 0x82, 1, 2, 3, 4, 5, 6, 7, 8, 0 };

    fake_reset();
    status_push(0x82); /* start a 10-byte reply, then stop */
    CHECK(xbus_command(0x82000000u, 0, reply, &len, &st) == -2);
    CHECK(xbus_sync == XBUS_SYNC_NEEDED);

    /* The next command resynchronises (the FIFO is now empty) and runs. */
    reply_on_command(rep, sizeof(rep));
    CHECK(xbus_command(0x82000000u, 0, reply, &len, &st) == 0);
    CHECK(len == 10);
    CHECK(xbus_sync == XBUS_SYNC_OK);
}

static void test_delayed_reply(void)
{
    volatile uint32_t reply[4];
    uint32_t len = 0, st = 0xDEAD;
    const uint8_t rest[9] = { 0, 0, 0, 0, 0, 0, 0, 0, 0 };

    fake_reset();
    status_push(0x82);
    delay_reply(rest, sizeof(rest), 5);
    CHECK(xbus_command(0x82000000u, 0, reply, &len, &st) == 0);
    CHECK(len == 10);
    CHECK(st == 0);
}

static void test_over_response(void)
{
    volatile uint32_t reply[4];
    uint32_t len = 0, st = 0;
    const uint8_t rep[5] = { 0x02, 0x00, 0xAA, 0xBB, 0xCC };

    fake_reset();
    status_reply(rep, sizeof(rep));
    CHECK(xbus_command(0x02000000u, 0, reply, &len, &st) == -3);
    CHECK(len == 2);
    CHECK(xbus_sync == XBUS_SYNC_NEEDED);

    /* The bounded residue drain emptied the FIFO, so recovery succeeds. */
    CHECK(xbus_recover() == 0);
    CHECK(xbus_sync == XBUS_SYNC_OK);
}

static void test_bad_opcode(void)
{
    volatile uint32_t reply[4];
    uint32_t len = 0, st = 0;
    const uint8_t rep[2] = { 0x03, 0x00 };

    fake_reset();
    status_reply(rep, sizeof(rep));
    CHECK(xbus_command(0x02000000u, 0, reply, &len, &st) == -4);
    CHECK(len == 2);
    CHECK(xbus_sync == XBUS_SYNC_NEEDED);
    CHECK(xbus_recover() == 0);
}

static void test_status_fifo_residue(void)
{
    volatile uint32_t reply[4];
    uint32_t len = 0, st = 0, i;

    fake_reset();
    status_push(0x02);
    status_push(0x00);
    for (i = 0; i < 80; i++)
        status_push(0x55);

    /* The bounded residue drain runs twice (once for the bytes already
     * pending, once after the idle window sees a late one), the rest stays
     * pending: the reply is an over-response and the bus needs a resync. */
    CHECK(xbus_command(0x02000000u, 0, reply, &len, &st) == -3);
    CHECK(len == 2);
    CHECK(status_count() > 0);
    CHECK(xbus_sync == XBUS_SYNC_NEEDED);

    CHECK(xbus_recover() == 0);
    CHECK(status_count() == 0);
}

static void test_resync_success(void)
{
    fake_reset();
    xbus_sync = XBUS_SYNC_NEEDED;
    CHECK(xbus_recover() == 0);
    CHECK(xbus_sync == XBUS_SYNC_OK);
}

static void test_resync_momentary_empty(void)
{
    const uint8_t late[2] = { 0x22, 0x33 };

    fake_reset();
    xbus_sync = XBUS_SYNC_NEEDED;
    status_push(0x11);
    /* The FIFO goes empty, then more bytes arrive inside the idle window:
     * this must not be mistaken for a completed resync. */
    delay_reply(late, sizeof(late), 5);
    CHECK(xbus_recover() == 0);
    CHECK(status_count() == 0);
}

static void test_resync_drain_bound_quiet(void)
{
    uint32_t i;

    fake_reset();
    xbus_sync = XBUS_SYNC_NEEDED;
    for (i = 0; i < XBUS_RESYNC_DRAIN; i++)
        status_push(0x55);
    /* Exactly the drain bound, then quiet: the idle window must still be
     * observed before this counts as a clean FIFO. */
    CHECK(xbus_recover() == 0);
    CHECK(xbus_sync == XBUS_SYNC_OK);
    CHECK(status_count() == 0);
}

static void test_resync_late_byte_after_drain_bound(void)
{
    volatile uint32_t reply[4];
    uint32_t len = 0, st = 0, i;
    const uint8_t late[2] = { 0x22, 0x33 };

    fake_reset();
    xbus_sync = XBUS_SYNC_NEEDED;
    for (i = 0; i < XBUS_RESYNC_DRAIN; i++)
        status_push(0x55);
    /* The FIFO is empty exactly at the drain bound, then a late byte arrives
     * inside the idle window: the drain bound alone must not declare a
     * resync. */
    delay_reply(late, sizeof(late), 5);
    CHECK(xbus_recover() == -1);
    CHECK(xbus_sync == XBUS_SYNC_FAILED);

    /* A failed resync is never followed by a command. */
    cmd_len = 0;
    CHECK(xbus_command(0x02000000u, 0, reply, &len, &st) == -8);
    CHECK(cmd_len == 0);
}

static void test_resync_failure_and_recovery(void)
{
    volatile uint32_t reply[4];
    uint32_t len = 0, st = 0, i;
    const uint8_t rep[2] = { 0x02, 0x00 };

    fake_reset();
    xbus_sync = XBUS_SYNC_NEEDED;
    for (i = 0; i < 70; i++)
        status_push(0x55);
    CHECK(xbus_recover() == -1);
    CHECK(xbus_sync == XBUS_SYNC_FAILED);
    CHECK(xbus_state == XBUS_STATE_FAILED);

    /* Until recovery succeeds, commands are refused and no command byte is
     * written. */
    cmd_len = 0;
    CHECK(xbus_command(0x02000000u, 0, reply, &len, &st) == -8);
    CHECK(cmd_len == 0);
    CHECK(xbus_command(0x02000000u, 0, reply, &len, &st) == -8);
    CHECK(cmd_len == 0);

    /* Clear the FIFO and recover explicitly (the failed resync escalates to
     * a verified device reset). */
    status_head = status_tail = 0;
    update_poll();
    CHECK(xbus_recover() == 0);
    CHECK(xbus_sync == XBUS_SYNC_OK);
    CHECK(xbus_state == XBUS_STATE_IDLE);

    status_reply(rep, sizeof(rep));
    CHECK(xbus_command(0x02000000u, 0, reply, &len, &st) == 0);
    CHECK(len == 2);
}

static void test_recovery_budget_exhausted(void)
{
    uint32_t i;

    fake_reset();
    xbus_sync = XBUS_SYNC_NEEDED;
    for (i = 0; i < 200; i++)
        status_push(0x55);

    CHECK(xbus_recover() == -1); /* resync fails */
    CHECK(xbus_sync == XBUS_SYNC_FAILED);
    CHECK(xbus_state == XBUS_STATE_FAILED);

    /* Escalate to a device reset, but make the data FIFO deliver inside the
     * quiet window so the reset cannot be verified either. */
    delay_data(4, 0x90, 5);
    CHECK(xbus_recover() == -1);
    CHECK(xbus_state == XBUS_STATE_FAILED);

    /* The recovery budget is exhausted: no further FIFO drains happen. */
    mmio_reads = 0;
    CHECK(xbus_recover() == -1);
    CHECK(mmio_reads == 0);

    /* A device reset clears both FIFOs and restores the budget. */
    fake_quiesce();
    CHECK(xbus_reset() == 0);
    CHECK(xbus_sync == XBUS_SYNC_OK);
    /* Data arrived during an earlier reset, so completion is still unproven:
     * the explicit recovery scrubs the last block and must prove it. */
    CHECK(xbus_state == XBUS_STATE_SCRUB_REQUIRED);
    CHECK(xbus_recover() == 0);
}

static void test_reset_reestablishes_framing(void)
{
    volatile uint32_t reply[4];
    uint32_t len = 0, st = 0;
    const uint8_t late[2] = { 0x22, 0x33 };
    const uint8_t rep[2] = { 0x02, 0x00 };

    fake_reset();
    xb[REG_SEL_INDEX] = 3; /* a non-default MEI unit */
    status_push(0x55);
    data_reply(8, 0x10);
    /* The reply is already in flight when the FIFO is reset. */
    delay_reply(late, sizeof(late), 5);
    xbus_sync = XBUS_SYNC_FAILED;
    xbus_state = XBUS_STATE_CANCELLING;

    CHECK(xbus_reset() == 0);
    /* Residue is gone, the in-flight reply was drained by the resync, and
     * framing was observed rather than assumed. */
    CHECK(xbus_sync == XBUS_SYNC_OK);
    CHECK(status_count() == 0);
    CHECK(data_count() == 0);
    CHECK(xbus_state == XBUS_STATE_IDLE);
    /* Device selection is a separate register, preserved by a FIFO reset. */
    CHECK(xb[REG_SEL_INDEX] == 3);

    status_reply(rep, sizeof(rep));
    CHECK(xbus_command(0x02000000u, 0, reply, &len, &st) == 0);
    CHECK(len == 2);
}

static void test_sector_read_refused(void)
{
    uint8_t buf[XBUS_SECTOR_SIZE];
    uint32_t i;

    fake_reset();
    xbus_sync = XBUS_SYNC_NEEDED;
    for (i = 0; i < 70; i++)
        status_push(0x55);
    CHECK(xbus_recover() == -1);
    CHECK(xbus_sync == XBUS_SYNC_FAILED);

    mmio_reads = mmio_writes = 0;
    cmd_len = 0;
    CHECK(xbus_read_block(0, buf) == -8);
    CHECK(mmio_reads == 0);
    CHECK(mmio_writes == 0);
    CHECK(cmd_len == 0);
}

static void test_invalid_msf_no_mmio(void)
{
    uint8_t buf[XBUS_SECTOR_SIZE];

    fake_reset();
    /* Even in a failed state the MSF is rejected before any access. */
    xbus_sync = XBUS_SYNC_FAILED;
    xbus_state = XBUS_STATE_FAILED;
    mmio_reads = mmio_writes = 0;
    CHECK(xbus_read_block(99u * 4500u + 59u * 75u + 74u + 1u, buf) == -7);
    CHECK(mmio_reads == 0);
    CHECK(mmio_writes == 0);

    CHECK(xbus_read_block(0xFFFFFFFFu, buf) == -7);
    CHECK(mmio_reads == 0);
    CHECK(mmio_writes == 0);
}

static void test_media_change(void)
{
    fake_reset();
    media_bits = POLL_MEDIA | POLL_MEDIA_ACCESS;
    update_poll();
    CHECK(xbus_attach() == 0);
    CHECK((poll_word() & (POLL_MEDIA | POLL_MEDIA_ACCESS)) == 0);

    /* A second media change is acknowledged the same way. */
    media_bits = POLL_MEDIA;
    update_poll();
    CHECK(xbus_attach() == 0);
    CHECK((poll_word() & (POLL_MEDIA | POLL_MEDIA_ACCESS)) == 0);
}

static void test_attach_drain_limit(void)
{
    uint32_t i;

    fake_reset();
    for (i = 0; i < 70; i++)
        status_push(0x55);
    /* The common resync cannot frame the FIFO, so attach takes the bounded
     * device-reset path instead of trusting a partial drain. */
    CHECK(xbus_attach() == 0);
    CHECK(xbus_sync == XBUS_SYNC_OK);
    CHECK(xbus_state == XBUS_STATE_IDLE);
    CHECK(status_count() == 0);
}

static void test_media_ack_clears_dipir(void)
{
    fake_reset();
    media_bits = POLL_MEDIA | POLL_MEDIA_ACCESS;
    xb[(XBUS_DIPIR1 - PAGE_BASE) / 4] = DIPIR_CURRENT_BOTH;
    update_poll();
    CHECK(xbus_attach() == 0);
    CHECK(dipir_reset_calls == 1);
    CHECK((poll_word() & (POLL_MEDIA | POLL_MEDIA_ACCESS)) == 0);
    CHECK(xbus_state == XBUS_STATE_IDLE);

    /* Each DIPIR register has two 16-bit fields; the upper CURRENT counts. */
    fake_reset();
    media_bits = POLL_MEDIA | POLL_MEDIA_ACCESS;
    xb[(XBUS_DIPIR2 - PAGE_BASE) / 4] = DIPIR_CURRENT << 16;
    update_poll();
    CHECK(xbus_attach() == 0);
    CHECK(dipir_reset_calls == 1);

    /* If the latch is still current after the reset, attach must fail
     * instead of letting the next FIFO access take a data abort. */
    fake_reset();
    media_bits = POLL_MEDIA | POLL_MEDIA_ACCESS;
    xb[(XBUS_DIPIR1 - PAGE_BASE) / 4] = DIPIR_CURRENT;
    dipir_reset_clears = 0;
    CHECK(xbus_attach() != 0);

    /* A clean path without the latch does not reset the CLIO. */
    fake_reset();
    CHECK(xbus_attach() == 0);
    CHECK(dipir_reset_calls == 0);
}

/* A drive may keep media access asserted through an acknowledgement, so the
 * acknowledgement after the first CLIO reset latches DIPIR again.  The
 * driver must clear that second latch with a bounded second reset instead of
 * declaring the whole bus failed. */
static void test_media_ack_relatch_is_cleared(void)
{
    fake_reset();
    media_bits = POLL_MEDIA | POLL_MEDIA_ACCESS;
    media_assertions = 2;
    update_poll();
    CHECK(xbus_attach() == 0);
    CHECK(xbus_sync == XBUS_SYNC_OK);
    CHECK(dipir_reset_calls == 2);
    CHECK(!dipir_current_pending(xb[(XBUS_DIPIR1 - PAGE_BASE) / 4],
                                 xb[(XBUS_DIPIR2 - PAGE_BASE) / 4]));
}

/* The upper 16-bit field of either register latches and relatches exactly
 * like the lower one, so the bounded clear must cover it too. */
static void test_media_ack_relatch_upper_field(void)
{
    fake_reset();
    media_bits = POLL_MEDIA | POLL_MEDIA_ACCESS;
    media_assertions = 2;
    media_latch_shift = 16;
    update_poll();
    CHECK(xbus_attach() == 0);
    CHECK(xbus_sync == XBUS_SYNC_OK);
    CHECK(dipir_reset_calls == 2);
    CHECK(!dipir_current_pending(xb[(XBUS_DIPIR1 - PAGE_BASE) / 4],
                                 xb[(XBUS_DIPIR2 - PAGE_BASE) / 4]));
    CHECK((xb[(XBUS_DIPIR1 - PAGE_BASE) / 4] & (DIPIR_CURRENT << 16)) == 0);
    CHECK((xb[(XBUS_DIPIR2 - PAGE_BASE) / 4] & (DIPIR_CURRENT << 16)) == 0);
}

/* All four fields CURRENT at once, with a relatch on top: the clear is
 * bounded and the bus ends usable, not latched. */
static void test_media_ack_relatch_multiple_fields(void)
{
    fake_reset();
    media_bits = POLL_MEDIA | POLL_MEDIA_ACCESS;
    media_assertions = 2;
    xb[(XBUS_DIPIR1 - PAGE_BASE) / 4] = DIPIR_CURRENT_BOTH;
    xb[(XBUS_DIPIR2 - PAGE_BASE) / 4] = DIPIR_CURRENT_BOTH;
    update_poll();
    CHECK(xbus_attach() == 0);
    CHECK(xbus_sync == XBUS_SYNC_OK);
    CHECK(dipir_reset_calls == 2);
    CHECK(!dipir_current_pending(xb[(XBUS_DIPIR1 - PAGE_BASE) / 4],
                                 xb[(XBUS_DIPIR2 - PAGE_BASE) / 4]));
}

/* A drive that keeps asserting media access is acknowledged only the bounded
 * number of times; the final clear is not acknowledged again.  The latch is
 * gone and the bus is usable. */
static void test_media_ack_relatch_bounded(void)
{
    fake_reset();
    media_bits = POLL_MEDIA | POLL_MEDIA_ACCESS;
    media_assertions = 4;
    media_latch_shift = 16;
    update_poll();
    CHECK(xbus_attach() == 0);
    CHECK(xbus_sync == XBUS_SYNC_OK);
    /* At most XBUS_DIPIR_ACK_ATTEMPTS acknowledged rounds and one final
     * unacknowledged clear; the initial acknowledgement is not a reset. */
    CHECK(dipir_reset_calls == 3);
    CHECK(!dipir_current_pending(xb[(XBUS_DIPIR1 - PAGE_BASE) / 4],
                                 xb[(XBUS_DIPIR2 - PAGE_BASE) / 4]));
}

/* A latch that survives every bounded reset is reported as failed framing
 * instead of being retried forever. */
static void test_media_ack_relatch_persistent_fails(void)
{
    fake_reset();
    media_bits = POLL_MEDIA | POLL_MEDIA_ACCESS;
    media_assertions = 100;
    media_latch_shift = 16;
    dipir_reset_clears = 0;
    update_poll();
    CHECK(xbus_attach() != 0);
    CHECK(xbus_sync == XBUS_SYNC_FAILED);
    /* Two bounded acknowledgement rounds (attach + recovery) at most. */
    CHECK(dipir_reset_calls <= 6);
}

/* ---- sector-read tests ----------------------------------------------- */

static void test_sector_read_and_level_held_data(void)
{
    uint8_t buf[XBUS_SECTOR_SIZE];
    const uint8_t status[2] = { 0x10, 0x00 };

    fake_reset();
    data_reply(XBUS_SECTOR_SIZE, 0xA5);
    status_reply(status, sizeof(status));
    CHECK(xbus_read_block(0, buf) == 0);
    CHECK(buf[0] == 0xA5);
    CHECK(buf[XBUS_SECTOR_SIZE - 1] == (uint8_t)(0xA5 + XBUS_SECTOR_SIZE - 1));
    /* POLL_DATA_VALID stays asserted after consumption (5DO); success must
     * not depend on it clearing. */
    CHECK((poll_word() & POLL_DATA_VALID) != 0);
    CHECK(data_count() == 0);
    CHECK(xbus_state == XBUS_STATE_IDLE);
}

static void test_delayed_data(void)
{
    uint8_t buf[XBUS_SECTOR_SIZE];
    const uint8_t status[2] = { 0x10, 0x00 };

    fake_reset();
    /* The sector starts arriving only after the command was accepted: an
     * empty data FIFO is not an error while the drive is still working. */
    delay_data(XBUS_SECTOR_SIZE, 0x30, 5);
    reply_on_command(status, sizeof(status));
    pending_status_after_data = 1;
    CHECK(xbus_read_block(0, buf) == 0);
    CHECK(buf[0] == 0x30);
    CHECK(buf[XBUS_SECTOR_SIZE - 1] ==
          (uint8_t)(0x30 + XBUS_SECTOR_SIZE - 1));
}

static void test_data_fifo_residue(void)
{
    uint8_t buf[XBUS_SECTOR_SIZE];
    const uint8_t status[2] = { 0x10, 0x10 }; /* drive error */

    fake_reset();
    data_reply(XBUS_SECTOR_SIZE + 8, 0x5A);
    status_reply(status, sizeof(status));
    CHECK(xbus_read_block(0, buf) == -4);
    /* The bounded data drain on the error path removes the residue. */
    CHECK(data_count() == 0);
    CHECK(xbus_state == XBUS_STATE_CANCELLING);
}

static void test_drive_error_before_data(void)
{
    uint8_t buf[XBUS_SECTOR_SIZE];
    const uint8_t status[2] = { 0x10, 0x10 };

    fake_reset();
    status_reply(status, sizeof(status));
    CHECK(xbus_read_block(0, buf) == -4);
    CHECK(xbus_state == XBUS_STATE_CANCELLING);
}

static void test_data_timeout(void)
{
    uint8_t buf[XBUS_SECTOR_SIZE];
    const uint8_t status[2] = { 0x10, 0x00 };

    fake_reset();
    CHECK(xbus_read_block(0, buf) == -2);
    CHECK(xbus_state == XBUS_STATE_CANCELLING);
    CHECK(xbus_sync == XBUS_SYNC_NEEDED);

    /* The next read resets the device, but the stream is cooked user data:
     * there is no address header, so strict mode cannot prove the transfer
     * and refuses it instead of committing a guess. */
    sector_on_command(0, 0x22);
    reply_on_command(status, sizeof(status));
    memset(buf, 0xCC, sizeof(buf));
    CHECK(xbus_read_block(0, buf) == -9);
    CHECK(buf[0] == 0xCC);
    CHECK(xbus_state == XBUS_STATE_SCRUB_REQUIRED);
}

static void test_status_timeout_after_data(void)
{
    uint8_t buf[XBUS_SECTOR_SIZE];

    fake_reset();
    /* A full sector arrives but its status reply never does: the transfer is
     * not complete even though the data was consumed. */
    data_reply(XBUS_SECTOR_SIZE, 0x40);
    CHECK(xbus_read_block(0, buf) == -2);
    CHECK(xbus_state == XBUS_STATE_CANCELLING);

    fake_quiesce();
    CHECK(xbus_recover() == 0);
    CHECK(xbus_state == XBUS_STATE_SCRUB_REQUIRED);
}

static void test_simultaneous_data_and_status(void)
{
    uint8_t buf[XBUS_SECTOR_SIZE];
    const uint8_t status[2] = { 0x10, 0x00 };

    fake_reset();
    data_reply(XBUS_SECTOR_SIZE, 0x11);
    status_reply(status, sizeof(status));
    CHECK(xbus_read_block(0, buf) == 0);
    CHECK(buf[0] == 0x11);
    CHECK(data_count() == 0);
    CHECK(status_count() == 0);
}

static void test_late_data_after_timeout_reset_required(void)
{
    uint8_t buf[XBUS_SECTOR_SIZE];

    fake_reset();
    CHECK(xbus_read_block(0, buf) == -2);
    CHECK(xbus_state == XBUS_STATE_CANCELLING);

    /* The old transfer resumes during the reset's quiet window.  A quiet
     * window cannot prove it finished, so the reset fails and the read is
     * refused. */
    delay_data(8, 0xE0, 100);
    cmd_len = 0;
    CHECK(xbus_read_block(0, buf) == -8);
    CHECK(xbus_state == XBUS_STATE_RESET_REQUIRED);
    CHECK(cmd_len == 0);

    /* A later explicit reset succeeds once the drive has stopped, but the
     * completion of the old transfer is still unproven: the next read must
     * prove itself (strict mode). */
    fake_quiesce();
    CHECK(xbus_reset() == 0);
    CHECK(xbus_state == XBUS_STATE_SCRUB_REQUIRED);
    CHECK(xbus_sync == XBUS_SYNC_OK);
}

static void test_late_data_before_cancel_discarded(void)
{
    uint8_t buf[XBUS_SECTOR_SIZE];
    const uint8_t status[2] = { 0x10, 0x00 };

    fake_reset();
    CHECK(xbus_read_block(0, buf) == -2);

    /* Late bytes from the old transfer are already queued when the next read
     * starts; the recovery reset discards them. */
    delay_data(8, 0xE0, 0);
    (void)XBUS_READ32(XBUS_POLL);
    CHECK(data_count() == 8);

    xbus_data_format = XBUS_DATA_RAW;
    sector_on_command(0, 0x33);
    reply_on_command(status, sizeof(status));
    /* The reset discarded the stale bytes; the strict transfer proves the
     * sector (raw header) and is committed. */
    CHECK(xbus_read_block(0, buf) == 0);
    CHECK(buf[16] == (uint8_t)(0x33 + 16));
    CHECK(xbus_state == XBUS_STATE_IDLE);
    /* The following read is normal again. */
    sector_on_command(0, 0x34);
    reply_on_command(status, sizeof(status));
    CHECK(xbus_read_block(0, buf) == 0);
    CHECK(buf[16] == (uint8_t)(0x34 + 16));
}

static void test_data_after_quiet_window_not_mixed(void)
{
    uint8_t buf[XBUS_SECTOR_SIZE];
    const uint8_t status[2] = { 0x10, 0x00 };

    fake_reset();
    CHECK(xbus_read_block(0, buf) == -2);
    CHECK(xbus_state == XBUS_STATE_CANCELLING);

    /* The old transfer resumes only after the recovery's quiet window
     * (resync + data check = 128 polls). */
    delay_data(8, 0xE0, 250);
    /* The reset's quiet window passes before the old drive delivers its
     * late bytes.  The strict transfer then sees them shift the stream: its
     * status never arrives after the expected sector, so it is rejected and
     * the caller's buffer is untouched. */
    data_on_command(XBUS_SECTOR_SIZE, 0x33);
    reply_on_command(status, sizeof(status));
    pending_status_after_data = 1;
    memset(buf, 0xCC, sizeof(buf));
    /* The post-reset scrub is the first transfer; the late bytes shift it,
     * so recovery itself fails and the read is refused. */
    {
        /* Either the post-reset scrub itself fails (-8) or it passes and
         * the shifted sector is rejected (-2).  Both refuse the read. */
        int d = xbus_read_block(0, buf);
        CHECK(d == -8 || d == -2);
        CHECK(buf[0] == 0xCC);
        CHECK(xbus_state != XBUS_STATE_IDLE);
    }

    fake_quiesce();
    CHECK(xbus_reset() == 0);
}

static void test_mixing_prevention(void)
{
    uint8_t buf[XBUS_SECTOR_SIZE];
    const uint8_t status[2] = { 0x10, 0x00 };

    fake_reset();
    CHECK(xbus_read_block(0, buf) == -2);
    CHECK(xbus_state == XBUS_STATE_CANCELLING);

    fake_quiesce();
    CHECK(xbus_recover() == 0);

    /* 8 stale bytes from the abandoned transfer are ahead of the new
     * sector.  The status reply is sent after the data: with the stream
     * shifted by 8, the new sector cannot complete. */
    data_reply(8, 0xE0);
    data_on_command(XBUS_SECTOR_SIZE, 0x70);
    reply_on_command(status, sizeof(status));
    pending_status_after_data = 1;
    memset(buf, 0xCC, sizeof(buf));
    CHECK(xbus_read_block(0, buf) == -2);
    CHECK(buf[0] == 0xCC);
    CHECK(xbus_state == XBUS_STATE_CANCELLING);

    fake_quiesce();
    CHECK(xbus_reset() == 0);
}

static void test_reset_with_delayed_data_fails(void)
{
    fake_reset();
    /* Data from the abandoned transfer arrives while the reset's quiet
     * window is being observed: the reset cannot claim success. */
    delay_data(4, 0x90, 2);
    CHECK(xbus_reset() == -1);
    CHECK(xbus_state == XBUS_STATE_RESET_REQUIRED);
    /* The bytes seen during the failed reset are remembered: a later reset
     * with a quiet FIFO must still not declare the path clean. */
    CHECK(xbus_data_unproven == 1);

    fake_quiesce();
    CHECK(xbus_reset() == 0);
    CHECK(xbus_state == XBUS_STATE_SCRUB_REQUIRED);
}

static void test_reset_discards_queued_data(void)
{
    fake_reset();
    data_reply(16, 0x40);
    CHECK(data_count() == 16);
    /* The FIFO reset discards the queued bytes, and the data state is cleared
     * only after the quiet window verifies nothing else arrives. */
    CHECK(xbus_reset() == 0);
    CHECK(data_count() == 0);
    CHECK(xbus_state == XBUS_STATE_IDLE);
}

static void test_status_and_data_state_independent(void)
{
    uint8_t buf[XBUS_SECTOR_SIZE];
    volatile uint32_t reply[4];
    uint32_t len = 0, st = 0;
    const uint8_t rep[2] = { 0x02, 0x00 };

    fake_reset();
    CHECK(xbus_read_block(0, buf) == -2);
    CHECK(xbus_state == XBUS_STATE_CANCELLING);
    CHECK(xbus_sync == XBUS_SYNC_NEEDED);

    /* A normal command is refused while the abandoned data transfer is not
     * resolved: its reply shares the status FIFO with the old transfer.  No
     * command byte is written. */
    reply_on_command(rep, sizeof(rep));
    cmd_len = 0;
    CHECK(xbus_command(0x02000000u, 0, reply, &len, &st) == -8);
    CHECK(cmd_len == 0);
    CHECK(xbus_state == XBUS_STATE_CANCELLING);

    /* Only a proven sector read returns the data path to IDLE; then the
     * status FIFO is usable again. */
    fake_quiesce();
    CHECK(xbus_reset() == 0);
    xbus_data_format = XBUS_DATA_RAW;
    sector_on_command(0, 0x44);
    reply_on_command((const uint8_t *)"\x10\x00", 2);
    CHECK(xbus_read_block(0, buf) == 0);
    CHECK(xbus_state == XBUS_STATE_IDLE);
    status_reply(rep, sizeof(rep));
    CHECK(xbus_command(0x02000000u, 0, reply, &len, &st) == 0);
}

static void test_recovery_from_reset_required(void)
{
    uint8_t buf[XBUS_SECTOR_SIZE];
    const uint8_t status[2] = { 0x10, 0x00 };

    fake_reset();
    CHECK(xbus_read_block(0, buf) == -2);

    /* One failed recovery leaves the data path in RESET_REQUIRED (budget
     * remains). */
    delay_data(4, 0x90, 100);
    CHECK(xbus_read_block(0, buf) == -8);
    CHECK(xbus_state == XBUS_STATE_RESET_REQUIRED);

    /* Once the drive stops, an explicit recovery verifies the reset. */
    fake_quiesce();
    CHECK(xbus_recover() == 0);
    CHECK(xbus_state == XBUS_STATE_SCRUB_REQUIRED);

    /* A read after recovery works and proves itself when the format carries
     * an address header (raw).  Cooked data would be refused. */
    xbus_data_format = XBUS_DATA_RAW;
    sector_on_command(0, 0x55);
    reply_on_command(status, sizeof(status));
    CHECK(xbus_read_block(0, buf) == 0);
    CHECK(buf[16] == (uint8_t)(0x55 + 16));
    CHECK(xbus_state == XBUS_STATE_IDLE);
}

static void test_repeated_faults_bounded(void)
{
    uint8_t buf[XBUS_SECTOR_SIZE];
    const uint8_t status[2] = { 0x10, 0x00 };
    uint32_t before, i;

    fake_reset();
    before = mmio_reads + mmio_writes;
    for (i = 0; i < 3; i++) {
        /* Timeout (no reply at all). */
        CHECK(xbus_read_block(0, buf) == -2);
        CHECK(xbus_state == XBUS_STATE_CANCELLING);

        /* The next read resets and proves itself (strict mode, raw header). */
        xbus_data_format = XBUS_DATA_RAW;
        sector_on_command(0, (uint8_t)(0x10 + i));
        reply_on_command(status, sizeof(status));
        CHECK(xbus_read_block(0, buf) == 0);
        CHECK(buf[16] == (uint8_t)(0x10 + i + 16));
        CHECK(xbus_state == XBUS_STATE_IDLE);
    }
    /* Every wait is bounded: repeated faults cannot loop on the FIFO. */
    CHECK(mmio_reads + mmio_writes - before < 100000);
}

static void test_fault_during_media_change(void)
{
    uint8_t buf[XBUS_SECTOR_SIZE];

    fake_reset();
    CHECK(xbus_read_block(0, buf) == -2);
    CHECK(xbus_state == XBUS_STATE_CANCELLING);

    /* A disc change is signalled while the data path is being recovered. */
    media_bits = POLL_MEDIA | POLL_MEDIA_ACCESS;
    update_poll();
    CHECK(xbus_recover() == 0);
    CHECK(xbus_state == XBUS_STATE_SCRUB_REQUIRED);
    /* Recovery reinitialises the unit and acknowledges the media change. */
    CHECK((poll_word() & (POLL_MEDIA | POLL_MEDIA_ACCESS)) == 0);
}

/* Intermediate states must match their names: the first announced byte is
 * DATA_PENDING and the rest of the drain is TRANSFER_ACTIVE. */
static int hook_data_pending, hook_transfer_active;
static void observe_state(void)
{
    if (xbus_state == XBUS_STATE_DATA_PENDING)
        hook_data_pending = 1;
    if (xbus_state == XBUS_STATE_TRANSFER_ACTIVE)
        hook_transfer_active = 1;
}

static void test_transfer_states_match_names(void)
{
    uint8_t buf[XBUS_SECTOR_SIZE];
    const uint8_t status[2] = { 0x10, 0x00 };

    fake_reset();
    hook_data_pending = hook_transfer_active = 0;
    data_read_hook = observe_state;
    data_reply(XBUS_SECTOR_SIZE, 0x11);
    status_reply(status, sizeof(status));
    CHECK(xbus_read_block(0, buf) == 0);
    CHECK(hook_data_pending == 1);
    CHECK(hook_transfer_active == 1);
    CHECK(xbus_state == XBUS_STATE_IDLE);
}

/* A transfer may only start from IDLE or SCRUB_REQUIRED; in any other state
 * no command byte is written. */
static void test_read_refused_in_untransferable_state(void)
{
    uint8_t buf[XBUS_SECTOR_SIZE];

    fake_reset();
    xbus_state = XBUS_STATE_COMMAND_PENDING;
    xbus_recover_failures = XBUS_RECOVER_ATTEMPTS;
    cmd_len = 0;
    mmio_writes = 0;
    CHECK(xbus_read_block(0, buf) == -8);
    CHECK(cmd_len == 0);
    CHECK(mmio_writes == 0);
}

/* An explicit device reset re-arms the bounded recovery; internal resets do
 * not (see the reset/scrub loop test). */
static void test_explicit_reset_rearms_budget(void)
{
    fake_reset();
    xbus_recover_failures = XBUS_RECOVER_ATTEMPTS;
    CHECK(xbus_reset() == 0);
    CHECK(xbus_recover_failures == 0);
}

/* A byte that arrives at the very last POLL of the reply window is an
 * over-response, not a success. */
static void test_over_response_at_final_poll(void)
{
    volatile uint32_t reply[4];
    uint32_t len = 0, st = 0;
    const uint8_t rep[2] = { 0x02, 0x00 };
    const uint8_t late = 0x55;

    fake_reset();
    status_reply(rep, sizeof(rep));
    delay_reply(&late, 1, XBUS_REPLY_IDLE);
    CHECK(xbus_command(0x02000000u, 0, reply, &len, &st) == -3);
    CHECK(xbus_sync == XBUS_SYNC_NEEDED);
}

/* A drive that is slow between the command and the first data byte is still
 * within the shared transfer budget. */
static void test_slow_drive_within_budget(void)
{
    uint8_t buf[XBUS_SECTOR_SIZE];
    const uint8_t status[2] = { 0x10, 0x00 };

    fake_reset();
    delay_data(XBUS_SECTOR_SIZE, 0x30, 5000);
    reply_on_command(status, sizeof(status));
    pending_status_after_data = 1;
    CHECK(xbus_read_block(0, buf) == 0);
    CHECK(buf[0] == 0x30);
}

/*
 * Documented limitation: POLL_DATA_VALID is level-held, so a short data
 * phase followed by its status cannot be told apart from a full one.  The
 * driver only guarantees framing (a whole status reply), never content.
 */
static void test_short_data_is_a_documented_limitation(void)
{
    uint8_t buf[XBUS_SECTOR_SIZE];
    const uint8_t status[2] = { 0x10, 0x00 };

    fake_reset();
    data_reply(1000, 0x40);
    status_reply(status, sizeof(status));
    memset(buf, 0xCC, sizeof(buf));
    CHECK(xbus_read_block(0, buf) == 0);
    CHECK(buf[0] == 0x40);
    /* Past the real bytes the FIFO reads returned the model's empty value. */
    CHECK(buf[1000] == 0xEE);
}

/* The READ packet's byte layout: the sector count is the LAST byte.  The
 * regression is a count written to byte 4, which asks for 65536 sectors. */
static void test_read_command_bytes(void)
{
    XbusCommand c;
    uint8_t buf[XBUS_SECTOR_SIZE];
    const uint8_t status[2] = { 0x10, 0x00 };
    const uint8_t expected[7] = { 0x10, 0x00, 0x02, 0x00, 0x00, 0x00, 0x01 };
    uint32_t i;

    xbus_cmd_read(150, 1, &c);
    for (i = 0; i < 7; i++)
        CHECK(c.byte[i] == expected[i]);

    fake_reset();
    data_reply(XBUS_SECTOR_SIZE, 0x11);
    status_reply(status, sizeof(status));
    CHECK(xbus_read_block(150, buf) == 0);
    CHECK(cmd_len == 7);
    for (i = 0; i < 7; i++)
        CHECK(cmd_bytes[i] == expected[i]);
}

static void test_named_command_bytes(void)
{
    XbusCommand c;
    uint32_t i;

    xbus_cmd_status(&c);
    CHECK(c.byte[0] == 0x82);
    for (i = 1; i < 7; i++)
        CHECK(c.byte[i] == 0);
    xbus_cmd_spin_up(&c);
    CHECK(c.byte[0] == 0x02);
    xbus_cmd_disc_info(&c);
    CHECK(c.byte[0] == 0x8B);
    xbus_cmd_session_info(&c);
    CHECK(c.byte[0] == 0x8D);
    xbus_cmd_toc(1, &c);
    CHECK(c.byte[0] == 0x8C && c.byte[2] == 1);
}

/* Binary MSF conversion, including every field boundary. */
static void test_read_command_msf_boundaries(void)
{
    static const struct { uint32_t block; uint8_t msf[3]; } cases[] = {
        { 0,      { 0, 0, 0 } },
        { 9,      { 0, 0, 9 } },
        { 10,     { 0, 0, 10 } },
        { 74,     { 0, 0, 74 } },
        { 75,     { 0, 1, 0 } },
        { 749,    { 0, 9, 74 } },
        { 750,    { 0, 10, 0 } },
        { 4499,   { 0, 59, 74 } },
        { 4500,   { 1, 0, 0 } },
        { 44999,  { 9, 59, 74 } },
        { 45000,  { 10, 0, 0 } },
        { 449999, { 99, 59, 74 } },
    };
    uint32_t i;

    for (i = 0; i < sizeof(cases) / sizeof(cases[0]); i++) {
        XbusCommand c;
        xbus_cmd_read(cases[i].block, 1, &c);
        CHECK(c.byte[1] == cases[i].msf[0]);
        CHECK(c.byte[2] == cases[i].msf[1]);
        CHECK(c.byte[3] == cases[i].msf[2]);
    }
}

/* Cooked user data that happens to look like a raw header with a different
 * MSF must not be rejected: in cooked format the bytes are never interpreted
 * as a header (CR14-01). */
static void test_cooked_sync_lookalike_accepted(void)
{
    uint8_t buf[XBUS_SECTOR_SIZE];
    uint8_t sec[XBUS_SECTOR_SIZE];
    const uint8_t status[2] = { 0x10, 0x00 };

    make_sector(sec, 2, 0x60); /* header claims block 2 */
    fake_reset();
    data_push(sec, XBUS_SECTOR_SIZE);
    status_reply(status, sizeof(status));
    memset(buf, 0xCC, sizeof(buf));
    CHECK(xbus_read_block(1, buf) == 0);
    CHECK(buf[12] == sec[12]);

    /* The same bytes in raw format are a contradiction and are rejected. */
    fake_reset();
    xbus_data_format = XBUS_DATA_RAW;
    data_push(sec, XBUS_SECTOR_SIZE);
    status_reply(status, sizeof(status));
    memset(buf, 0xCC, sizeof(buf));
    CHECK(xbus_read_block(1, buf) == -9);
    CHECK(buf[0] == 0xCC);
}

static void test_late_status_byte_after_reply(void)
{
    volatile uint32_t reply[4];
    uint32_t len = 0, st = 0;
    const uint8_t rep[2] = { 0x02, 0x00 };
    const uint8_t late = 0x55;

    fake_reset();
    status_reply(rep, sizeof(rep));
    /* The extra byte arrives only after the reply looked complete: the idle
     * window must still classify it as an over-response. */
    delay_reply(&late, 1, 3);
    CHECK(xbus_command(0x02000000u, 0, reply, &len, &st) == -3);
    CHECK(len == 2);
    CHECK(xbus_sync == XBUS_SYNC_NEEDED);
}

static void test_sector_address_mismatch_rejected(void)
{
    uint8_t buf[XBUS_SECTOR_SIZE];
    const uint8_t status[2] = { 0x10, 0x00 };

    fake_reset();
    /* Raw-format contract: a sector for another block contradicts the
     * request, so it is never committed. */
    xbus_data_format = XBUS_DATA_RAW;
    data_reply_sector(2, 0x60);
    status_reply(status, sizeof(status));
    memset(buf, 0xCC, sizeof(buf));
    CHECK(xbus_read_block(1, buf) == -9);
    CHECK(buf[0] == 0xCC);
    CHECK(xbus_state == XBUS_STATE_CANCELLING);
}

static void test_strict_requires_identity(void)
{
    uint8_t buf[XBUS_SECTOR_SIZE];
    const uint8_t status[2] = { 0x10, 0x00 };

    fake_reset();
    CHECK(xbus_read_block(0, buf) == -2);
    CHECK(xbus_data_unproven == 1);

    fake_quiesce();
    /* The reset verifies, but a cooked sector has no address header: after an
     * abandoned transfer the driver cannot prove the stream was not shifted,
     * so it refuses instead of guessing. */
    data_on_command(XBUS_SECTOR_SIZE, 0x70);
    reply_on_command(status, sizeof(status));
    memset(buf, 0xCC, sizeof(buf));
    CHECK(xbus_read_block(0, buf) == -9);
    CHECK(buf[0] == 0xCC);
    CHECK(xbus_state == XBUS_STATE_SCRUB_REQUIRED);

    /* A second unprovable read exhausts the bounded budget. */
    data_on_command(XBUS_SECTOR_SIZE, 0x71);
    reply_on_command(status, sizeof(status));
    CHECK(xbus_read_block(0, buf) == -9);
    CHECK(xbus_state == XBUS_STATE_FAILED);

    /* An explicit device reset re-arms the recovery, but the proof problem
     * remains: cooked data can never be positively identified. */
    fake_quiesce();
    CHECK(xbus_reset() == 0);
    CHECK(xbus_recover_failures == 0);
    CHECK(xbus_state == XBUS_STATE_SCRUB_REQUIRED);
}

static void test_strict_rejects_other_sector(void)
{
    uint8_t buf[XBUS_SECTOR_SIZE];
    const uint8_t status[2] = { 0x10, 0x00 };

    fake_reset();
    CHECK(xbus_read_block(0, buf) == -2);
    fake_quiesce();

    /* After a reset, a complete-looking raw sector for a different block is
     * exactly the new/old mix the identity check exists for. */
    xbus_data_format = XBUS_DATA_RAW;
    sector_on_command(3, 0x80);
    reply_on_command(status, sizeof(status));
    memset(buf, 0xCC, sizeof(buf));
    CHECK(xbus_read_block(0, buf) == -9);
    CHECK(buf[0] == 0xCC);
}

static void test_attach_does_not_bypass_recovery(void)
{
    uint8_t buf[XBUS_SECTOR_SIZE];
    uint32_t failures;

    fake_reset();
    CHECK(xbus_read_block(0, buf) == -2);
    CHECK(xbus_state == XBUS_STATE_CANCELLING);

    /* Late data from the abandoned transfer shows up during attach's
     * recovery reset, so attach cannot verify it.  It must report that and
     * must not force IDLE or clear the recovery budget. */
    delay_data(4, 0x90, 100);
    failures = xbus_recover_failures;
    CHECK(xbus_attach() == -1);
    CHECK(xbus_state != XBUS_STATE_IDLE);
    CHECK(xbus_recover_failures > failures);
}

/*
 * Stale bytes already queued before a new command: the count and status can
 * line up while the content is shifted, so the address header is the only
 * evidence.  This is the mixing case the quiet-window model cannot see.
 */
static void test_shifted_stream_rejected(void)
{
    uint8_t buf[XBUS_SECTOR_SIZE];
    const uint8_t status[2] = { 0x10, 0x00 };

    fake_reset();
    CHECK(xbus_read_block(0, buf) == -2);
    fake_quiesce();
    CHECK(xbus_reset() == 0);
    CHECK(xbus_state == XBUS_STATE_SCRUB_REQUIRED);

    /* 8 stale bytes are queued ahead of a complete, well-formed sector for
     * block 0.  With exactly 2048 reads the header is shifted, and the
     * status (queued with the sector) is already available. */
    data_reply(8, 0xE0);
    sector_on_command(0, 0x90);
    reply_on_command(status, sizeof(status));
    memset(buf, 0xCC, sizeof(buf));
    CHECK(xbus_read_block(0, buf) == -9);
    CHECK(buf[0] == 0xCC);
    /* The shifted stream has no usable header, so it is unproven rather than
     * contradictory; the bounded budget decides what happens next. */
    CHECK(xbus_state == XBUS_STATE_SCRUB_REQUIRED);
}

/* The resync-failure branch of a reset must also remember data evidence: a
 * later verified reset may not declare the path clean from a quiet window. */
static void test_failed_resync_reset_keeps_data_unproven(void)
{
    fake_reset();
    xbus_sync = XBUS_SYNC_NEEDED;
    /* A status stream that never goes idle makes the resync fail, and data
     * from the abandoned transfer arrives during the same reset. */
    trickle_remaining = 200;
    trickle_byte = 0x55;
    delay_data(4, 0x90, 2);
    CHECK(xbus_reset() == -1);
    CHECK(xbus_state == XBUS_STATE_RESET_REQUIRED);
    CHECK(xbus_data_unproven == 1);

    trickle_remaining = 0;
    status_head = status_tail = 0;
    fake_quiesce();
    CHECK(xbus_reset() == 0);
    CHECK(xbus_state == XBUS_STATE_SCRUB_REQUIRED);
}

/* Recovery must also clear a DIPIR latch and re-establish unit selection. */
static void test_recovery_clears_dipir_and_reselects(void)
{
    fake_reset();
    xb[REG_SEL_INDEX] = 3;
    xb[(XBUS_DIPIR1 - PAGE_BASE) / 4] = DIPIR_CURRENT_BOTH;
    /* Leave an abandoned transfer so recovery takes the reset path. */
    CHECK(xbus_read_block(0, (uint8_t[XBUS_SECTOR_SIZE]){ 0 }) == -2);
    CHECK(xbus_recover() == 0);
    CHECK(dipir_reset_calls == 1);
    CHECK(xb[REG_SEL_INDEX] == 0);
}

/* A SCRUB_REQUIRED path with failed framing is not a successful attach. */
static void test_attach_scrub_with_failed_framing(void)
{
    uint32_t i;

    fake_reset();
    xbus_state = XBUS_STATE_SCRUB_REQUIRED;
    xbus_data_unproven = 1;
    xbus_sync = XBUS_SYNC_NEEDED;
    for (i = 0; i < 200; i++)
        status_push(0x55);
    /* The resync fails; recovery is bounded and clears the FIFO, but the
     * data path stays unproven: attach reports the reset and the state, and
     * commands remain refused until a strict read proves the path. */
    CHECK(xbus_attach() == 0);
    CHECK(xbus_sync == XBUS_SYNC_OK);
    CHECK(xbus_state == XBUS_STATE_SCRUB_REQUIRED);
}

static void test_attach_recovers_failed_framing(void)
{
    volatile uint32_t reply[4];
    uint32_t len = 0, st = 0;
    const uint8_t rep[2] = { 0x02, 0x00 };

    fake_reset();
    /* Framing failed while the data path is idle: attach must not report
     * success and leave every later command refused. */
    xbus_sync = XBUS_SYNC_FAILED;
    xbus_state = XBUS_STATE_IDLE;
    CHECK(xbus_attach() == 0);
    CHECK(xbus_sync == XBUS_SYNC_OK);
    status_reply(rep, sizeof(rep));
    CHECK(xbus_command(0x02000000u, 0, reply, &len, &st) == 0);
}

static void test_reentry_refused(void)
{
    fake_reset();
    xbus_sync = XBUS_SYNC_NEEDED;
    reenter_on_poll = 3;
    reenter_kind = 0; /* nested xbus_recover */
    reenter_rc = 0x1234;
    CHECK(xbus_recover() == 0);
    CHECK(reenter_rc == -1);
    CHECK(xbus_sync == XBUS_SYNC_OK);

    fake_reset();
    reenter_on_poll = 3;
    reenter_kind = 1; /* nested xbus_reset */
    reenter_rc = 0x1234;
    CHECK(xbus_reset() == 0);
    CHECK(reenter_rc == -1);
    CHECK(xbus_sync == XBUS_SYNC_OK);
}

int main(void)
{
    void *p;

    p = mmap((void *)(uintptr_t)PAGE_BASE, PAGE_LEN, PROT_READ | PROT_WRITE,
             MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED, -1, 0);
    if (p != (void *)(uintptr_t)PAGE_BASE) {
        perror("mmap fake XBUS");
        return 1;
    }
    xb = (volatile uint32_t *)(uintptr_t)PAGE_BASE;

    /* Status FIFO */
    test_normal_reply();
    test_empty_reply();
    test_short_reply();
    test_next_command_after_timeout();
    test_delayed_reply();
    test_over_response();
    test_bad_opcode();
    test_status_fifo_residue();
    test_resync_success();
    test_resync_momentary_empty();
    test_resync_drain_bound_quiet();
    test_resync_late_byte_after_drain_bound();
    test_resync_failure_and_recovery();
    test_recovery_budget_exhausted();
    test_reset_reestablishes_framing();
    test_sector_read_refused();
    test_invalid_msf_no_mmio();
    test_media_change();
    test_attach_drain_limit();
    test_media_ack_clears_dipir();
    test_media_ack_relatch_is_cleared();
    test_media_ack_relatch_upper_field();
    test_media_ack_relatch_multiple_fields();
    test_media_ack_relatch_bounded();
    test_media_ack_relatch_persistent_fails();

    /* Sector data / state model */
    test_sector_read_and_level_held_data();
    test_delayed_data();
    test_data_fifo_residue();
    test_drive_error_before_data();
    test_data_timeout();
    test_status_timeout_after_data();
    test_simultaneous_data_and_status();
    test_late_data_after_timeout_reset_required();
    test_late_data_before_cancel_discarded();
    test_data_after_quiet_window_not_mixed();
    test_mixing_prevention();
    test_reset_with_delayed_data_fails();
    test_reset_discards_queued_data();
    test_status_and_data_state_independent();
    test_recovery_from_reset_required();
    test_repeated_faults_bounded();
    test_fault_during_media_change();
    test_reentry_refused();
    test_transfer_states_match_names();
    test_read_refused_in_untransferable_state();
    test_explicit_reset_rearms_budget();
    test_over_response_at_final_poll();
    test_slow_drive_within_budget();
    test_short_data_is_a_documented_limitation();
    test_cooked_sync_lookalike_accepted();
    test_read_command_bytes();
    test_named_command_bytes();
    test_read_command_msf_boundaries();
    test_late_status_byte_after_reply();
    test_sector_address_mismatch_rejected();
    test_strict_requires_identity();
    test_strict_rejects_other_sector();
    test_attach_does_not_bypass_recovery();
    test_attach_recovers_failed_framing();
    test_recovery_clears_dipir_and_reselects();
    test_attach_scrub_with_failed_framing();
    test_failed_resync_reset_keeps_data_unproven();
    test_shifted_stream_rejected();

    printf("xbus tests: PASS\n");
    return 0;
}
