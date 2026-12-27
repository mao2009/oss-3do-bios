/* SPDX-License-Identifier: MIT */
#include "xbus.h"
#include "dipir.h"
#include "mei_reply.h"
#include "hw.h"
#include "log.h"
#include "util.h"
#include "display.h"

/* Implemented in start.S: CLIO reset that clears the DIPIR latch and resumes
 * here through the reset vector's warm-resume contract. */
void xbus_dipir_reset(void);

/* Overridable so host tests can exercise timeout paths without polling a
 * production-sized budget. */
#ifndef XBUS_TIMEOUT
#define XBUS_TIMEOUT 4000000u
#endif
/* Whole-transfer budget, shared by every byte wait of one command or sector
 * read.  The per-byte timeout alone cannot bound a 2048-byte transfer. */
#ifndef XBUS_TRANSFER_TIMEOUT
#define XBUS_TRANSFER_TIMEOUT XBUS_TIMEOUT
#endif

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
 * Transfer state model
 * --------------------
 * ONE state describes the data-transfer pipeline.  Status-FIFO framing is a
 * separate concern (xbus_sync below) because the two FIFOs are independent:
 * a status desync must not make an abandoned data transfer look finished,
 * and a data transfer must not be "fixed" by draining status bytes.
 *
 *   IDLE              no transfer outstanding; a read may start
 *   COMMAND_PENDING   read command written, awaiting the first FIFO event
 *   DATA_PENDING      the drive announced sector data; not drained yet
 *   TRANSFER_ACTIVE   sector/status bytes are being consumed
 *   CANCELLING        a transfer was abandoned (timeout, missing status)
 *   DRAINING          FIFOs are being drained/re-framed
 *   RECOVERING        an explicit recovery reset is in progress
 *   RESET_REQUIRED    completion of an old transfer is unproven and the
 *                     last device reset could not be verified
 *   SCRUB_REQUIRED    the device FIFOs were reset and observed quiet, but a
 *                     quiet window is not proof that the old transfer
 *                     stopped.  The next sector read runs in strict mode:
 *                     it must prove by its own contents (sector address
 *                     header, protocol length, status) that it is the
 *                     requested sector before anything is committed.
 *   FAILED            recovery/reset could not be verified; the bounded
 *                     attempts are used up until xbus_reset() succeeds
 *
 * Invariants:
 *   - Only IDLE permits a normal sector read.
 *   - A transfer is complete only when its status reply was consumed.  A
 *     quiet FIFO window is evidence, not proof, so it never turns
 *     CANCELLING directly into a new transfer.
 *   - RESET_REQUIRED/SCRUB_REQUIRED/FAILED are left only by xbus_recover(),
 *     xbus_reset() or a strict read that proved itself.
 *   - CANCELLING -> RESET_REQUIRED -> FAILED is driven by the bounded
 *     recovery attempts; the state never retries on its own.
 *   - xbus_attach() never forces IDLE: a re-attach cannot bypass recovery.
 *
 * Transitions:
 *   IDLE            -> COMMAND_PENDING   read command written
 *   COMMAND_PENDING -> DATA_PENDING      data announced
 *   COMMAND_PENDING -> CANCELLING        timeout, or status without data
 *   DATA_PENDING    -> TRANSFER_ACTIVE   draining the sector
 *   TRANSFER_ACTIVE -> IDLE              status reply consumed
 *   TRANSFER_ACTIVE -> CANCELLING        status timeout/malformed/drive error
 *   CANCELLING      -> RECOVERING        xbus_recover()
 *   RESET_REQUIRED  -> RECOVERING        xbus_recover()
 *   FAILED          -> RECOVERING        xbus_recover() while budget remains
 *   RECOVERING      -> SCRUB_REQUIRED    reset and quiet windows verified
 *   RECOVERING      -> RESET_REQUIRED    reset failed, budget remains
 *   RECOVERING      -> FAILED            reset failed, budget exhausted
 *   SCRUB_REQUIRED  -> IDLE              strict read proved the sector
 *   SCRUB_REQUIRED  -> CANCELLING        strict read could not prove it
 *   any             -> FAILED            xbus_reset() could not verify a FIFO
 */
enum xbus_state {
    XBUS_STATE_IDLE = 0,
    XBUS_STATE_COMMAND_PENDING,
    XBUS_STATE_DATA_PENDING,
    XBUS_STATE_TRANSFER_ACTIVE,
    XBUS_STATE_CANCELLING,
    XBUS_STATE_DRAINING,
    XBUS_STATE_RECOVERING,
    XBUS_STATE_RESET_REQUIRED,
    XBUS_STATE_SCRUB_REQUIRED,
    XBUS_STATE_FAILED
};

static enum xbus_state xbus_state = XBUS_STATE_IDLE;

/* Set while bytes of an abandoned transfer may still be delivered.  A state
 * name alone cannot answer this: a status-only failure also ends in FAILED
 * while the data path was never used.  Cleared only by a proven transfer. */
static int xbus_data_unproven;

/* Identity result of the last transfer: 1 header matched the block, 0 no
 * header, -1 not reached (failure).  Only meaningful for RAW data. */
static int xbus_last_ident;

/*
 * Transfer format contract.
 *
 * The MEI data stream observed on every verified emulator is 2048 bytes of
 * cooked user data (the ISO volume label sits at offset 40, and there is no
 * sync pattern, header, EDC or ECC).  Raw sectors are therefore NOT assumed:
 * interpreting 2048 cooked bytes as a raw sector would invent a header that
 * the drive never sent.  A raw format exists only behind this explicit
 * switch, and nothing selects it because there is no evidence that the MEI
 * READ command returns raw data.
 */
enum xbus_data_format { XBUS_DATA_COOKED = 0, XBUS_DATA_RAW = 1 };
static enum xbus_data_format xbus_data_format = XBUS_DATA_COOKED;

/* One sector transfer (defined below the recovery helpers). */
static int xbus_transfer_locked(uint32_t block, void *dst);

/*
 * Status-FIFO framing state.  Invariants:
 *   OK     - the status FIFO is framed; commands may be sent.
 *   NEEDED - an abnormal reply or timeout was seen.  The next command path
 *            performs exactly one bounded resync and then either proceeds
 *            (OK) or refuses (FAILED).  A command is never sent after a
 *            failed resync.
 *   FAILED - the resync or an explicit recovery failed.  Commands and
 *            sector reads are refused until xbus_recover() succeeds or
 *            xbus_reset() re-establishes framing.  A normal retry never
 *            clears FAILED; only recovery or reset can.
 */
enum xbus_sync_state {
    XBUS_SYNC_OK = 0,
    XBUS_SYNC_NEEDED,
    XBUS_SYNC_FAILED
};

static enum xbus_sync_state xbus_sync = XBUS_SYNC_OK;

/* Consecutive failed explicit recoveries.  The normal resync retry in
 * xbus_ready() is not counted: it happens at most once per NEEDED
 * transition and cannot retry once the bus is FAILED. */
static uint32_t xbus_recover_failures;

/*
 * Re-entrancy
 * -----------
 * The state above is file-scope and the driver is not re-entrant.  All
 * callers run in the boot thread (SVC mode) before the disc OS is entered;
 * the resident IRQ/FIQ vectors (src/resident.S) do not call XBUS.  On ARMv3
 * an aligned 32-bit load or store is atomic, so a single enum/uint32 update
 * cannot tear, but a check-then-act sequence can be preempted.  xbus_enter()
 * rejects same-mode re-entry (for example a nested call from an MMIO access
 * hook); IRQ/FIQ callers remain unsupported because the guard itself is a
 * non-atomic check-then-set and would need interrupts masked around it.
 */
static volatile uint32_t xbus_busy;
static uint32_t xbus_lock_cpsr;

/*
 * The guard is a check-and-set, so interrupts are masked around it: a plain
 * read-then-write could be preempted between the two and both contexts would
 * enter.  ARMv3 has no exclusive load/store, but a single CPU only needs the
 * interrupt mask; CPSR is saved and restored exactly.  On the host build the
 * operations are single-threaded and the seam is a no-op.
 */
#if defined(__arm__)
static uint32_t xbus_critical_enter(void)
{
    uint32_t cpsr;

    /* The memory clobbers keep the compiler from moving accesses to the
     * guarded state across the mask (CR14-04). */
    __asm__ volatile ("mrs %0, cpsr" : "=r"(cpsr) :: "memory");
    __asm__ volatile ("msr cpsr_c, %0" :: "r"(cpsr | 0xC0u) : "memory"); /* IRQ | FIQ */
    return cpsr;
}

static void xbus_critical_exit(uint32_t cpsr)
{
    __asm__ volatile ("msr cpsr_c, %0" :: "r"(cpsr) : "memory");
}
#else
static uint32_t xbus_critical_enter(void) { return 0; }
static void xbus_critical_exit(uint32_t cpsr) { (void)cpsr; }
#endif

static int xbus_enter(void)
{
    uint32_t cpsr = xbus_critical_enter();

    if (xbus_busy) {
        xbus_critical_exit(cpsr);
        return -1;
    }
    xbus_busy = 1;
    xbus_lock_cpsr = cpsr;
    return 0;
}

static void xbus_exit(void)
{
    uint32_t cpsr = xbus_lock_cpsr;

    xbus_busy = 0;
    xbus_critical_exit(cpsr);
}

#define XBUS_RESYNC_DRAIN 64u
/* Polls without a pending byte before the FIFO counts as quiet.  This is a
 * measured heuristic, not a hardware guarantee: it is far longer than the
 * observed inter-byte gaps of a reply and far shorter than XBUS_TIMEOUT. */
#define XBUS_RESYNC_IDLE  64u
/* Polls after a complete reply during which the status FIFO must stay empty.
 * A reply that is still arriving after its protocol length (a delayed extra
 * byte) would otherwise be framed as the next command's first byte. */
#define XBUS_REPLY_IDLE   16u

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

    /* idle counts consecutive polls without a pending status byte.  It is
     * reset only by an actual byte, never by reaching the drain bound, so
     * the bound alone can never prove the FIFO quiet. */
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

    /* Drain bound reached.  Keep requiring the idle window: a byte that
     * arrives just after the bound is a still-active reply, not a clean
     * FIFO, and must not be left for the next command. */
    while (idle < XBUS_RESYNC_IDLE) {
        if (XBUS_READ32(XBUS_POLL) & POLL_STAT_VALID) {
            xbus_sync = XBUS_SYNC_FAILED;
            return -1;
        }
        idle++;
    }
    xbus_sync = XBUS_SYNC_OK;
    return 0;
}

/* Is the status FIFO still empty for a bounded window after a reply?  A
 * byte arriving here is an over-response (CR12-04), whatever the earlier
 * drain saw. */
static int xbus_status_idle(void)
{
    uint32_t idle = 0;

    while (idle < XBUS_REPLY_IDLE) {
        if (XBUS_READ32(XBUS_POLL) & POLL_STAT_VALID)
            return -1;
        idle++;
    }
    return 0;
}

/*
 * Check that the data FIFO is quiet after a FIFO reset.  POLL_DATA_VALID is
 * level-held after a transfer (5DO), so it cannot bound a drain loop; only a
 * reset clears it and gives a fresh observation window.  Any assertion
 * inside that window means an old transfer is still delivering bytes, and
 * because the flag then stays held there is no way to prove the FIFO quiet
 * afterwards.  Callers must therefore treat a failure as requiring another
 * reset, and a success as evidence (an idle window), not proof: a byte can
 * still arrive later.
 */
static int xbus_data_quiet(void)
{
    uint32_t idle = 0;

    while (idle < XBUS_RESYNC_IDLE) {
        if (XBUS_READ32(XBUS_POLL) & POLL_DATA_VALID)
            return -1;
        idle++;
    }
    return 0;
}

/* Does the data path carry an unfinished transfer?  These are the states in
 * which a byte of an older transfer could still be delivered. */
static int xbus_data_uncertain(void)
{
    return xbus_data_unproven != 0;
}

#define XBUS_RECOVER_ATTEMPTS 2u

static void xbus_write_command(XbusCommand command)
{
    uint32_t i;

    for (i = 0; i < 7; i++)
        XBUS_WRITE32(XBUS_CMDSTAT, command.byte[i]);
}

static void xbus_cmd_clear(XbusCommand *command, uint8_t opcode)
{
    uint32_t i;

    command->byte[0] = opcode;
    for (i = 1; i < 7; i++)
        command->byte[i] = 0;
}

void xbus_cmd_status(XbusCommand *command)
{
    xbus_cmd_clear(command, 0x82);
}

void xbus_cmd_spin_up(XbusCommand *command)
{
    xbus_cmd_clear(command, 0x02);
}

void xbus_cmd_disc_info(XbusCommand *command)
{
    xbus_cmd_clear(command, 0x8B);
}

void xbus_cmd_session_info(XbusCommand *command)
{
    xbus_cmd_clear(command, 0x8D);
}

void xbus_cmd_toc(uint8_t track, XbusCommand *command)
{
    xbus_cmd_clear(command, 0x8C);
    command->byte[2] = track;
}

/*
 * MEI READ command.
 *
 * The command MSF is binary, not BCD, and is an absolute CD frame with no
 * lead-in subtraction (track 1 of a data disc starts at 00:02:00 = block
 * 150).  The sector count is the LAST command byte (byte 6); earlier code
 * put it in byte 4, which asks for 65536 sectors.  Only one sector is used:
 * the protocol's maximum is not verified, so the builder accepts 1..255 but
 * the driver only ever asks for one.
 */
void xbus_cmd_read(uint32_t block, uint8_t sectors, XbusCommand *command)
{
    uint32_t rem, minutes, seconds, frames;

    xbus_cmd_clear(command, 0x10);
    minutes = udivmod32(block, 4500u, &rem);
    seconds = udivmod32(rem, 75u, &frames);
    command->byte[1] = (uint8_t)minutes;
    command->byte[2] = (uint8_t)seconds;
    command->byte[3] = (uint8_t)frames;
    /* Zero is undefined in the protocol (some drives read it as 256), so it
     * is never emitted.  The maximum is unverified; the driver asks for 1. */
    command->byte[6] = sectors ? sectors : 1;
}

/*
 * Reset both device FIFOs and re-establish framing.  Returns 0 only when the
 * status FIFO was resynchronised and the data FIFO was observed quiet; on
 * failure the corresponding state is left failed rather than assumed clean.
 *
 * A FIFO reset is a device reset.  It is used here only for a documented
 * reason: cancelling a read transfer whose completion could not be observed
 * (a timeout), or an explicit caller request after a permanent failure.
 *
 * The data state is cleared only after xbus_data_quiet() observed an empty
 * FIFO: clearing it unconditionally would let a late byte from the abandoned
 * transfer be read as the next sector.  Device selection (XBUS_SEL) is a
 * separate register and is preserved; no SEL write is performed here.
 */
static int xbus_reset_locked(void)
{
    int was_clean = !xbus_data_unproven;

    XBUS_WRITE32(XBUS_POLL, POLL_RESET);
    XBUS_WRITE32(XBUS_POLL, 0);

    /*
     * POLL_RESET clears both FIFOs, but replies already in flight can still
     * arrive afterwards, so an unconditional OK would be an assumption
     * rather than an observation.  Re-establish status framing with the
     * bounded resync (it drains late bytes and requires the idle window) and
     * verify the data separately: the two FIFOs are independent, so a
     * status failure must not skip the data check or vice versa.
     */
    xbus_sync = XBUS_SYNC_NEEDED;
    xbus_state = XBUS_STATE_DRAINING;
    if (xbus_resync() != 0) {
        /* A status failure is reported through xbus_sync; the data result
         * is kept independent but never discarded: bytes seen here mean the
         * data path is definitely not drained, and a later reset must not
         * declare it clean from a quiet window alone. */
        if (xbus_data_quiet() != 0)
            xbus_data_unproven = 1;
        xbus_state = XBUS_STATE_RESET_REQUIRED;
        return -1;
    }
    if (xbus_data_quiet() != 0) {
        /* Bytes arrived after the FIFO reset: the data path is definitely
         * not drained, whatever the state name says later. */
        xbus_data_unproven = 1;
        xbus_state = XBUS_STATE_RESET_REQUIRED;
        return -1;
    }
    /* A quiet window is evidence, not proof, that an abandoned transfer
     * stopped.  Only a reset that started from a clean state may declare
     * IDLE; otherwise the next read has to prove itself (strict mode). */
    xbus_state = was_clean ? XBUS_STATE_IDLE : XBUS_STATE_SCRUB_REQUIRED;
    return 0;
}

/*
 * Acknowledge a pending media access and clear the DIPIR CURRENT latch.
 *
 * Acknowledging media access can latch DIPIR for the selected unit; while
 * CURRENT is set the CLIO blocks FIFO accesses to that unit (a data abort on
 * the first command byte).  The latch is cleared through the CLIO reset, which
 * also resets the XBUS interface, so unit selection and FIFO framing are
 * re-established afterwards rather than assumed.
 *
 * Each acknowledgement is itself a POLL write and can latch media access
 * again while the drive still asserts it, so the reset/acknowledge round is
 * bounded (XBUS_DIPIR_ACK_ATTEMPTS) and followed by one final reset that is
 * not acknowledged again.  A latch that survives even that is reported as a
 * failed framing state: the next FIFO access would abort.
 *
 * This runs for every media-access acknowledgement (attach and recovery), not
 * only the first boot.
 */
#define XBUS_DIPIR_ACK_ATTEMPTS 2u
static void xbus_media_ack_locked(void)
{
    uint32_t dipir1;
    uint32_t dipir2;
    uint32_t attempt;

    XBUS_WRITE32(XBUS_POLL, POLL_MEDIA_ACCESS);
    dipir1 = XBUS_READ32(XBUS_DIPIR1);
    dipir2 = XBUS_READ32(XBUS_DIPIR2);
    if (!dipir_current_pending(dipir1, dipir2))
        return;                    /* clean path: no CLIO reset */

    xbus_sync = XBUS_SYNC_NEEDED;
    for (attempt = 0; attempt < XBUS_DIPIR_ACK_ATTEMPTS; attempt++) {
        xbus_dipir_reset();
        /* The CLIO reset may have cleared the unit selection and the FIFOs;
         * MEI unit 0 is the only unit this ROM uses. */
        XBUS_WRITE32(XBUS_SEL, 0);
        XBUS_WRITE32(XBUS_POLL, POLL_MEDIA_ACCESS);
        dipir1 = XBUS_READ32(XBUS_DIPIR1);
        dipir2 = XBUS_READ32(XBUS_DIPIR2);
        if (!dipir_current_pending(dipir1, dipir2))
            return;
    }

    /* The last acknowledgement may have re-latched media access.  Clear it
     * once more without acknowledging, then verify. */
    xbus_dipir_reset();
    XBUS_WRITE32(XBUS_SEL, 0);
    dipir1 = XBUS_READ32(XBUS_DIPIR1);
    dipir2 = XBUS_READ32(XBUS_DIPIR2);
    if (dipir_current_pending(dipir1, dipir2)) {
        log_str("xbus: DIPIR still current after reset ");
        log_hex(dipir1);
        log_str(" ");
        log_hex(dipir2);
        log_str("\n");
        xbus_sync = XBUS_SYNC_FAILED;
    }
    /* No transfer state is changed here: an outstanding transfer stays
     * unproven (strict read required), while an idle path stays idle -
     * the CLIO reset cannot make a completed transfer incomplete. */
}

/*
 * Reinitialise the unit after a verified reset.  Unit selection is kept (a
 * FIFO reset does not change it and the driver only uses the selected
 * unit), while a pending media change is acknowledged so that a fault during
 * a disc change does not leave the media-access bit asserted forever.
 */
static void xbus_reinit_locked(void)
{
    xbus_media_ack_locked();
}

/*
 * Bounded recovery for both FIFOs.
 *
 *   - Unfinished data transfer: device reset, then reinitialisation.  Only
 *     when the reset could be verified.
 *   - Status framing only: one bounded resync.
 *
 * The reset is bounded by XBUS_RECOVER_ATTEMPTS across calls: once both
 * attempts failed, further calls refuse without touching the bus until an
 * explicit xbus_reset() succeeds.  This is what stops a caller that retries
 * forever from spinning on a dead FIFO.
 */
static int xbus_recover_locked(void)
{
    /* A verified reset already happened and the data path is waiting for a
     * transfer that proves itself.  Only a sector read can provide that
     * proof (it is the only operation that observes the data stream), so
     * recovery reports the state instead of pretending to have proven it:
     * the CD layer follows up with a read of a known block. */
    if (xbus_state == XBUS_STATE_SCRUB_REQUIRED &&
        xbus_sync == XBUS_SYNC_OK)
        return 0;

    if (xbus_state == XBUS_STATE_IDLE && xbus_sync == XBUS_SYNC_OK)
        return 0;

    if (xbus_recover_failures >= XBUS_RECOVER_ATTEMPTS) {
        log_str("xbus: recovery failed repeatedly; reset required\n");
        return -1;
    }

    /* A device reset is the escalation both for an unfinished data transfer
     * and for a status FIFO that could not be resynchronised. */
    if (xbus_data_uncertain() || xbus_sync == XBUS_SYNC_FAILED) {
        xbus_state = XBUS_STATE_RECOVERING;
        if (xbus_reset_locked() != 0) {
            xbus_recover_failures++;
            xbus_state = xbus_recover_failures >= XBUS_RECOVER_ATTEMPTS
                             ? XBUS_STATE_FAILED
                             : XBUS_STATE_RESET_REQUIRED;
            log_str("xbus: recovery reset failed\n");
            return -1;
        }
        xbus_reinit_locked();
        /* The budget is deliberately NOT cleared here: a reset followed by
         * a transfer that fails again would otherwise retry forever.  Only
         * a proven transfer clears it. */
        return 0;
    }

    /* Status framing only: a data reset is not justified yet. */
    xbus_state = XBUS_STATE_DRAINING;
    if (xbus_resync() != 0) {
        xbus_recover_failures++;
        xbus_state = XBUS_STATE_FAILED;
        log_str("xbus: recovery resync failed\n");
        return -1;
    }
    xbus_recover_failures = 0;
    xbus_state = XBUS_STATE_IDLE;
    return 0;
}

/* Explicit recovery entry for callers that know the bus may be desynced.
 * This is the only way out of RESET_REQUIRED/FAILED (besides a device
 * reset). */
int xbus_recover(void)
{
    int rc;

    if (xbus_enter())
        return -1;
    rc = xbus_recover_locked();
    xbus_exit();
    return rc;
}

/* Gate every command path.  A failed resynchronisation keeps the bus
 * refused; a merely-needed one is retried once. */
static int xbus_ready(void)
{
    if (xbus_sync == XBUS_SYNC_FAILED)
        return -1;
    if (xbus_sync == XBUS_SYNC_NEEDED && xbus_resync() != 0) {
        log_str("xbus: resync failed after abnormal reply\n");
        return -1;
    }
    return 0;
}

/* Remaining polls for the current command/transfer (CR13A-09). */
static uint32_t xbus_budget;

static void xbus_budget_start(uint32_t budget)
{
    xbus_budget = budget;
}

/*
 * Wait until any bit of mask is set, charging one poll against the shared
 * budget.  Returns the POLL value on success and stores it in *poll; returns
 * -1 when the budget is exhausted.  A slow but progressing drive is not
 * rejected by a per-byte timeout as long as the whole operation fits.
 */
static int xbus_wait_poll(uint32_t mask, uint32_t *poll)
{
    while (xbus_budget) {
        uint32_t v = XBUS_READ32(XBUS_POLL);
        xbus_budget--;
        display_logo_poll();
        if (v & mask) {
            if (poll)
                *poll = v;
            return 0;
        }
    }
    return -1;
}

static int wait_mask(uint32_t mask)
{
    return xbus_wait_poll(mask, 0);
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
        /* A byte may arrive just after the reply looked complete.  The idle
         * window is the only way to see it; treating the first empty poll as
         * the end would frame it as the next command's reply. */
        if (xbus_status_idle() != 0) {
            for (i = 0; i < 16 &&
                        (XBUS_READ32(XBUS_POLL) & POLL_STAT_VALID); i++)
                (void)XBUS_READ32(XBUS_CMDSTAT);
            excess = 1;
        }
        /* The final poll can itself observe a byte that arrived after the
         * idle window.  It is an over-response too, not a success: report it
         * and drain it bounded instead of leaving it for the next command. */
        if (XBUS_READ32(XBUS_POLL) & POLL_STAT_VALID) {
            for (i = 0; i < 16 &&
                        (XBUS_READ32(XBUS_POLL) & POLL_STAT_VALID); i++)
                (void)XBUS_READ32(XBUS_CMDSTAT);
            excess = 1;
        }
        if (excess)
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
    uint32_t t;
    int rc = 0;

    if (xbus_enter())
        return -1;

    t = XBUS_TIMEOUT;
    while (!(XBUS_READ32(XBUS_SETEXPCTL) & EXPCTL_CPUHASXBUS)) {
        display_logo_poll();
        if (!t--) {
            rc = -1;
            goto out;
        }
    }

    log_str("xbus expctl=");
    log_hex(XBUS_READ32(XBUS_SETEXPCTL));
    log_str(" dipir1=");
    log_hex(XBUS_READ32(XBUS_DIPIR1));
    log_str(" dipir2=");
    log_hex(XBUS_READ32(XBUS_DIPIR2));
    log_str("\n");

    XBUS_WRITE32(XBUS_SEL, 0); /* MEI unit 0 */

    /* Acknowledge media access (write one to clear), clearing DIPIR if the
     * acknowledgement latched it. */
    xbus_media_ack_locked();
    log_str("xbus poll after ack=");
    log_hex(XBUS_READ32(XBUS_POLL));
    log_str(" dipir1=");
    log_hex(XBUS_READ32(XBUS_DIPIR1));
    log_str(" dipir2=");
    log_hex(XBUS_READ32(XBUS_DIPIR2));
    log_str("\n");

    /* One common resynchronisation instead of a bespoke drain: late status
     * bytes, intermittent replies and the drain bound are handled there.
     * Keep a FAILED framing state: a stuck DIPIR latch is not repaired by
     * resynchronising the status FIFO. */
    if (xbus_sync == XBUS_SYNC_OK)
        xbus_sync = XBUS_SYNC_NEEDED;
    if (xbus_resync() != 0) {
        log_str("xbus: attach resync failed; bounded reset\n");
        if (xbus_recover_locked() != 0)
            rc = -1;
    }
    /* The resync only proves the status FIFO.  A DIPIR CURRENT latch that
     * survived the reset still makes the next FIFO access abort. */
    if (dipir_current_pending(XBUS_READ32(XBUS_DIPIR1),
                              XBUS_READ32(XBUS_DIPIR2)))
        xbus_sync = XBUS_SYNC_FAILED;

out:
    if (rc == 0 && (xbus_state != XBUS_STATE_IDLE ||
                    xbus_sync != XBUS_SYNC_OK)) {
        /* Attaching again (media change, re-open) is not a way around the
         * recovery path: run the same bounded recovery and keep its result.
         * The recovery budget is never reset here either. */
        if (xbus_recover_locked() != 0 || xbus_sync != XBUS_SYNC_OK)
            rc = -1;
    }
    xbus_exit();
    return rc;
}

int xbus_reset(void)
{
    int rc;

    if (xbus_enter())
        return -1;
    rc = xbus_reset_locked();
    if (rc == 0) {
        /* An explicit, verified device reset is the documented way out of a
         * failed recovery: it re-arms the bounded budget.  Internal
         * automatic resets deliberately do not (a reset/scrub loop would
         * otherwise never converge). */
        xbus_recover_failures = 0;
    }
    xbus_exit();
    return rc;
}

int xbus_command_ex(XbusCommand command, volatile uint32_t reply[4],
                    uint32_t *reply_len, uint32_t *status)
{
    uint32_t i;
    uint32_t local[4] = { 0, 0, 0, 0 };
    uint32_t len = 0;
    int rc;

    *reply_len = 0;
    if (status)
        *status = 0;

    if (xbus_enter())
        return -8;

    xbus_budget_start(XBUS_TIMEOUT);

    /* Only a proven-idle data path may issue a command: its reply shares
     * the status FIFO with an unfinished sector transfer, so refusing here
     * keeps the two from being confused.  This is checked before any MMIO
     * access. */
    if (xbus_state != XBUS_STATE_IDLE) {
        log_str("cd: xbus data path busy; command refused\n");
        rc = -8;
        goto out;
    }

    /* A desynced FIFO is resynchronised once, then commands are refused if
     * that failed.  No device reset is issued here. */
    if (xbus_ready() != 0) {
        log_str("cd: xbus not resynchronised; command refused\n");
        rc = -8;
        goto out;
    }
    xbus_write_command(command);

    if (wait_mask(POLL_STAT_VALID)) {
        xbus_sync = XBUS_SYNC_NEEDED;
        rc = -1;
        goto out;
    }

    rc = drain_status(command.byte[0], local, &len, status);
    for (i = 0; i < 4; i++)
        reply[i] = local[i];
    *reply_len = len;

out:
    xbus_exit();
    return rc;
}

/* Legacy two-word packing: w0 is bytes 0..3, w1 bytes 4..6 in its top 24
 * bits.  Kept so existing callers and tests are unchanged; the READ path uses
 * xbus_cmd_read() instead. */
int xbus_command(uint32_t w0, uint32_t w1, volatile uint32_t reply[4],
                 uint32_t *reply_len, uint32_t *status)
{
    XbusCommand command;
    uint32_t i;

    for (i = 0; i < 4; i++)
        command.byte[i] = (uint8_t)(w0 >> (24 - 8 * i));
    for (i = 0; i < 3; i++)
        command.byte[4 + i] = (uint8_t)(w1 >> (24 - 8 * i));
    return xbus_command_ex(command, reply, reply_len, status);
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

/* Staging buffer.  A sector is copied to the caller only after the whole
 * transfer is proven complete, so a failed read never leaves old or partial
 * bytes in dst.  File-scope because the driver is single-threaded (see the
 * re-entrancy note) and a 2 KiB stack frame in the boot path is avoided. */
static uint8_t xbus_sector[XBUS_SECTOR_SIZE];

/*
 * Does the staged sector identify itself as `block`?
 *
 *   1  it has a CD sector header and the address matches
 *   0  it has no CD sector header: nothing to compare, so not proof
 *  -1  it has a header but the address is a different sector
 *
 * A mixed stream (stale bytes of an older transfer in front of a new
 * sector) shifts the header away from offset 12 or changes its address, so
 * it fails this test.  This is a content check used only for integrity, not
 * for the FIFO width model (which never inspects data values).
 */
static int xbus_sector_ident(uint32_t block, const uint8_t *s)
{
    uint32_t rem, minutes, seconds, frames, i;

    for (i = 0; i < 12; i++) {
        uint8_t want = (i == 0 || i == 11) ? 0x00u : 0xFFu;
        if (s[i] != want)
            return 0;
    }
    minutes = udivmod32(block, 4500u, &rem);
    seconds = udivmod32(rem, 75u, &frames);
    if (s[12] != (uint8_t)minutes || s[13] != (uint8_t)seconds ||
        s[14] != (uint8_t)frames)
        return -1;
    return 1;
}

/*
 * One sector transfer: command write, data phase, status reply.
 *
 * Returns 0 only for a complete, consistent transfer: exactly one sector of
 * data arrived before the status reply, that reply framed and matched the
 * read opcode, the drive reported no error, the status FIFO stayed empty
 * afterwards, and the sector does not contradict the requested address.
 * In strict mode the sector must positively identify itself as `block`:
 * that is the proof a quiet window cannot give, because after a reset the
 * drive may still deliver bytes of an abandoned transfer.
 *
 * dst is written only on success, so a failed transfer never leaves old or
 * partial bytes in the caller's buffer.
 */
static int xbus_transfer_locked(uint32_t block, void *dst)
{
    XbusCommand command;
    uint32_t i;
    uint32_t reply[4], len = 0, st = 0;
    int r;

    /* Every path to a transfer passes this gate: only IDLE may start a
     * normal read and only SCRUB_REQUIRED may start a recovery read. */
    if (xbus_state != XBUS_STATE_IDLE &&
        xbus_state != XBUS_STATE_SCRUB_REQUIRED) {
        log_str("cd: transfer in a non-transferable state\n");
        return -8;
    }

    xbus_cmd_read(block, 1, &command);

    xbus_state = XBUS_STATE_COMMAND_PENDING;
    xbus_write_command(command);

    for (i = 0; i < XBUS_SECTOR_SIZE; i++) {
        for (;;) {
            uint32_t poll = 0;

            if (xbus_wait_poll(POLL_DATA_VALID | POLL_STAT_VALID, &poll)) {
                log_str("cd: sector data timeout\n");
                xbus_sync = XBUS_SYNC_NEEDED;
                xbus_data_unproven = 1;
                xbus_state = XBUS_STATE_CANCELLING;
                return -2;
            }
            if (poll & POLL_DATA_VALID)
                break;
            if (poll & POLL_STAT_VALID) {
                /* A status before the whole sector means the data stream
                 * was shorter than announced: reject instead of committing
                 * a short sector.  A drive error reported there is still
                 * reported as such. */
                uint32_t rp[4], rl = 0, rst = 0;
                int rr = drain_status(0x10, rp, &rl, &rst);
                log_str("cd: status before sector end\n");
                xbus_data_unproven = 1;
                xbus_state = XBUS_STATE_CANCELLING;
                if (rr == 0 && (rst & 0x10)) {
                    drain_data_residue();
                    return -4;
                }
                xbus_sync = XBUS_SYNC_NEEDED;
                return -2;
            }
        }
        if (i == 0)
            xbus_state = XBUS_STATE_DATA_PENDING;
        else
            xbus_state = XBUS_STATE_TRANSFER_ACTIVE;
        xbus_sector[i] = (uint8_t)(XBUS_READ32(XBUS_DATA) & 0xFFu);
    }

    xbus_state = XBUS_STATE_TRANSFER_ACTIVE;

    if (wait_mask(POLL_STAT_VALID)) {
        log_str("cd: sector status timeout\n");
        xbus_sync = XBUS_SYNC_NEEDED;
        drain_data_residue();
        xbus_data_unproven = 1;
        xbus_state = XBUS_STATE_CANCELLING;
        return -2;
    }

    r = drain_status(0x10, reply, &len, &st);
    if (r != 0) {
        drain_data_residue();
        xbus_data_unproven = 1;
        xbus_state = XBUS_STATE_CANCELLING;
        return read_err(r);
    }
    if (st & 0x10) {
        /* The drive reported a failure.  Its status was consumed, but extra
         * data bytes cannot be ruled out (the data-valid flag is
         * level-held), so the data path stays unproven. */
        drain_data_residue();
        xbus_data_unproven = 1;
        xbus_state = XBUS_STATE_CANCELLING;
        return -4;
    }

    r = xbus_data_format == XBUS_DATA_RAW
            ? xbus_sector_ident(block, xbus_sector)
            : 0;
    xbus_last_ident = r;
    if (r < 0) {
        log_str("cd: sector address mismatch\n");
        drain_data_residue();
        xbus_data_unproven = 1;
        xbus_state = XBUS_STATE_CANCELLING;
        return -9;
    }


    if (dst)
        mem_copy(dst, xbus_sector, XBUS_SECTOR_SIZE);
    xbus_state = XBUS_STATE_IDLE;
    return 0;
}

int xbus_read_block(uint32_t block, void *dst)
{
    int rc;

    /* The command carries three binary MSF fields.  Reject an address that
     * cannot be represented before touching the FIFO at all (R-43). */
    if (block > MSF_MAX_FRAME) {
        log_str("cd: read block out of MSF range\n");
        return -7;
    }

    if (xbus_enter())
        return -8;

    xbus_budget_start(XBUS_TRANSFER_TIMEOUT);

    /* Status framing must be usable before touching the bus.  A failed
     * framing state refuses the read without any MMIO access. */
    if (xbus_ready() != 0) {
        log_str("cd: xbus not resynchronised; read refused\n");
        rc = -8;
        goto out;
    }

    /*
     * An earlier transfer may still be delivering bytes.  Completion of that
     * transfer cannot be guaranteed from a quiet FIFO window, so a device
     * reset is the only way to cancel it.  After the reset the transfer below
     * runs in strict mode: it must identify the requested sector before it
     * may be committed.  If the reset or that proof fails, nothing is
     * returned and the bounded recovery budget decides whether to stop.
     */
    if (xbus_data_uncertain()) {
        if (xbus_recover_locked() != 0) {
            log_str("cd: data path recovery failed\n");
            rc = -8;
            goto out;
        }
        /* Recovery (and a media-access CLIO reset inside it) can leave the
         * status FIFO marked for resynchronisation: consume that before any
         * command byte is written. */
        if (xbus_ready() != 0) {
            log_str("cd: xbus not resynchronised after recovery\n");
            rc = -8;
            goto out;
        }
    }

    {
        int strict = xbus_state == XBUS_STATE_SCRUB_REQUIRED;

        rc = xbus_transfer_locked(block, strict ? 0 : dst);
        if (rc == 0 && strict && xbus_last_ident != 1) {
            /* A cooked sector carries no address header, so after a reset the
             * driver cannot prove that the transfer was not shifted by stale
             * bytes.  It refuses rather than guess; the bounded budget then
             * decides when the data path is declared failed. */
            log_str("cd: strict read could not be proven\n");
            xbus_state = XBUS_STATE_SCRUB_REQUIRED;
            xbus_recover_failures++;
            if (xbus_recover_failures >= XBUS_RECOVER_ATTEMPTS) {
                xbus_state = XBUS_STATE_FAILED;
                log_str("cd: data path failed; device reset required\n");
            }
            rc = -9;
        } else if (rc == 0) {
            if (strict && dst)
                mem_copy(dst, xbus_sector, XBUS_SECTOR_SIZE);
            xbus_data_unproven = 0;
            xbus_recover_failures = 0;
        } else if (strict && xbus_state == XBUS_STATE_CANCELLING) {
            /* A strict transfer that cannot prove itself after a verified
             * reset is the failure the recovery budget exists for.  A plain
             * read timeout does not consume it: the next call still gets its
             * bounded reset attempt. */
            xbus_recover_failures++;
            if (xbus_recover_failures >= XBUS_RECOVER_ATTEMPTS) {
                xbus_state = XBUS_STATE_FAILED;
                log_str("cd: data path failed; device reset required\n");
            }
        }
    }

out:
    xbus_exit();
    return rc;
}
