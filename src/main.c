/* SPDX-License-Identifier: MIT */
/* oss-3do-bios boot flow.
 *
 * Responsibilities kept deliberately narrow: initialize the machine just
 * enough to read the CD, load the disc operating system described by the
 * volume label's RomTag table, publish the dipir service contract at DRAM
 * 0x200 and transfer control to the disc OS kernel.  The disc OS owns the
 * filesystem, devices and the game launch; the boot ROM does not provide an
 * operating system of its own.
 */
#include "hw.h"
#include "log.h"
#include "util.h"
#include "xbus.h"
#include "dipir.h"
#include "disc.h"
#include "loader.h"
#include "display.h"

extern void rom_handoff(uint32_t r6, uint32_t r7, uint32_t r8, uint32_t entry)
    __attribute__((noreturn));

/* Resident exception entry points. */
extern void vec_reset(void);
extern void vec_undef(void);
extern void vec_swi(void);
extern void vec_pabt(void);
extern void vec_dabt(void);
extern void vec_addr(void);
extern void vec_irq(void);
extern void vec_fiq(void);

static uint32_t vcnt(void)
{
    return REG32(CLIO_VCNT) & 0x7FFu;
}

static uint32_t detect_timing(void)
{
    uint32_t last = vcnt();
    uint32_t i;
    uint32_t wraps = 0;

    for (i = 0; i < 0x100000u; i++) {
        uint32_t v = vcnt();
        if (v < last)
            wraps++;
        if (v >= 264)
            return 1; /* PAL */
        if (wraps >= 2)
            return 0; /* NTSC */
        last = v;
    }
    return 0;
}

static void timer_init(void)
{
    REG32(CLIO_TIM14CNT) = 61;
    REG32(CLIO_TIM14BACK) = 61;
    REG32(CLIO_TIM_CLR) = 0xFF000000u;
    REG32(CLIO_TIM_SET) = 0x73000000u;
}

static void install_vectors(void)
{
    static void (*const targets[8])(void) = {
        vec_reset, vec_undef, vec_swi, vec_pabt,
        vec_dabt, vec_addr, vec_irq, vec_fiq,
    };
    volatile uint32_t *v = (volatile uint32_t *)0;
    uint32_t i;

    for (i = 0; i < 8; i++) {
        int32_t off = ((int32_t)(uintptr_t)targets[i] -
                      (int32_t)(i * 4u + 8u)) >> 2;
        v[i] = 0xEA000000u | ((uint32_t)off & 0x00FFFFFFu);
    }
}

static void halt(void)
{
    log_str("halt\n");
    for (;;)
        ;
}

/* Stop with a stage name so a boot failure is diagnosable from the log
 * alone (the only output channel this early). */
static void halt_stage(const char *stage)
{
    log_str("boot failed: ");
    log_str(stage);
    log_str("\n");
    halt();
}

/* dipir services called by the disc OS. */

/* Per-mode diagnostic slots published by the resident dipir entry.  Each
 * mode group has three words: return address, entry count, version count.
 * Group 0 is every mode except FIQ; group 1 is FIQ's own bank. */
extern volatile uint32_t dipir_diag[6];

static uint32_t dipir_cpsr(void)
{
    uint32_t cpsr;

    __asm__ volatile ("mrs %0, cpsr" : "=r"(cpsr));
    return cpsr;
}

static volatile uint32_t *dipir_slot(uint32_t cpsr)
{
    return &dipir_diag[(cpsr & 0x1Fu) == 0x11u ? 3 : 0];
}

/* The diagnostic counters are read-modify-write.  ARMv3 makes a single
 * aligned word access atomic, not the increment, and an IRQ can preempt a
 * dipir service.  FIQ has its own slot group, so masking IRQ is enough for
 * the shared group.  The mask is restored exactly. */
static uint32_t dipir_lock(void)
{
    uint32_t cpsr;

    __asm__ volatile ("mrs %0, cpsr" : "=r"(cpsr) :: "memory");
    __asm__ volatile ("msr cpsr_c, %0" :: "r"(cpsr | 0x80u) : "memory");
    return cpsr;
}

static void dipir_unlock(uint32_t cpsr)
{
    __asm__ volatile ("msr cpsr_c, %0" :: "r"(cpsr) : "memory");
}

int32_t rom_dipir_entry(uint32_t a0, uint32_t a1, uint32_t a2, uint32_t a3)
{
    uint32_t cpsr = dipir_cpsr();
    volatile uint32_t *slot = dipir_slot(cpsr);
    uint32_t lock = dipir_lock();
    /* Read the recorded return address with IRQ masked.  The resident entry
     * writes it before calling here, so a nested IRQ dipir call could still
     * have overwritten it; this is a best-effort diagnostic, never ABI
     * state. */
    uint32_t lr = slot[0];
    struct dipir_latches latches;
    uint32_t dipir1 = REG32(XBUS_DIPIR1);
    uint32_t dipir2 = REG32(XBUS_DIPIR2);

    dipir_decode(dipir1, dipir2, &latches);
    slot[1]++;
    dipir_unlock(lock);

    /* The boot log is shared state.  FIQ can preempt a service, so the FIQ
     * slot only records and never logs.  Outside FIQ, require IRQ to be
     * masked (true at every observed dipir call) so an IRQ cannot preempt
     * a log write either. */
    if ((cpsr & 0x1Fu) != 0x11u && (cpsr & 0x80u)) {
        log_str("dipir: a0=");
        log_hex(a0);
        log_str(" a1=");
        log_hex(a1);
        log_str(" a2=");
        log_hex(a2);
        log_str(" a3=");
        log_hex(a3);
        log_str(" lr=");
        log_hex(lr);
        log_str(" poll=");
        log_hex(REG32(XBUS_POLL));
        log_str(" dipir1=");
        log_hex(dipir1);
        log_str(" dipir2=");
        log_hex(dipir2);
        log_str(" current=");
        log_dec(latches.current_count);
        log_str(" before_reset=");
        log_dec(latches.before_reset_count);
        log_str("\n");
    }
    /* Runtime disc re-entry is not implemented: no caller, argument or
     * return contract for entry 0 has ever been observed (docs/DIPIR.md).
     * The latches are reported, never cleared or reset from here, and -1
     * stays the only value compatible with the unknown contract and the
     * OS's "unsupported" convention. */
    return -1;
}

/* Version/revision live at AIF header offsets 0x94/0x95. */
#define AIF_VERSION_OFFSET 0x94u
#define AIF_VERSION_SPAN   2u

uint32_t rom_disc_os_version(void)
{
    uint32_t kernel = BOOT_KERNEL_AIF;
    uint32_t dram = BOOT_DRAM_SIZE;
    uint8_t version, revision;

    {
        volatile uint32_t *slot = dipir_slot(dipir_cpsr());
        uint32_t lock = dipir_lock();
        slot[2]++;
        dipir_unlock(lock);
    }
    /* The cell is written by the boot ROM, but dipir runs after the disc OS
     * owns memory: never dereference it without both a lower and an upper
     * bound, and check the addition against the DRAM size instead of
     * wrapping (CR14-03). */
    if (kernel < 0x00010000u || (kernel & 3u) != 0)
        return 0;
    /* The size cell is private and may be stale after the OS took over:
     * only a plausible, supported DRAM size keeps the range check honest. */
    if (dram < 0x00100000u || dram > 0x00800000u)
        return 0;
    /* Reject a too-small limit before subtracting: the subtraction itself
     * would wrap in uint32_t. */
    if (dram <= AIF_VERSION_OFFSET + AIF_VERSION_SPAN)
        return 0;
    if (kernel > dram - AIF_VERSION_OFFSET - AIF_VERSION_SPAN)
        return 0;
    version = *(volatile uint8_t *)(kernel + AIF_VERSION_OFFSET);
    revision = *(volatile uint8_t *)(kernel + AIF_VERSION_OFFSET + 1);
    return ((uint32_t)version << 8) | revision;
}

void boot_main(uint32_t dram_size)
{
    uint8_t label[DISC_LABEL_SIZE];
    uint32_t label_block = 0;
    uint32_t table_block = 0;
    uint32_t first_block = 0;
    RomTag tags[64];
    uint32_t ntags = 0;
    const RomTag *os_tag = 0, *misc_tag = 0, *old_misc_tag = 0;
    const RomTag *perms_tag = 0;
    LoadSet set;
    uint32_t misc_addr = 0, kernel_addr = 0;
    uint32_t adbio, slack, i;
    uint32_t permissions = 0;
    uint8_t kernel_version, kernel_revision;
    uint32_t r6, r7;

    log_reset();
    log_str("oss-3do-bios\n");
    if (REG32(0x64) != 0) {
        log_str("fatal: unrecognized MADAM MSYS memory configuration\n");
        halt();
    }
    log_kv("dram_size", dram_size);

    install_vectors();

    /* Clear the power-on reset reason bit. */
    REG32(CLIO_CSTAT) = 0x20;

    BOOT_TIMING = detect_timing();
    log_kv("timing", BOOT_TIMING);

    timer_init();

    display_init(dram_size);
    display_logo_begin(BOOT_TIMING);
    display_draw_logo();

    adbio = REG32(CLIO_ADBIO);
    slack = REG32(CLIO_TIM_SLACK);
    log_kvhex("adbio", adbio);
    REG32(CLIO_ADBIO) = (adbio | ADBIO_OTHERROM) & ~ADBIO_ROM2SEL;
    REG32(CLIO_TIM_SLACK) = 336;

    if (xbus_attach() != 0)
        halt_stage("xbus attach");
    log_str("xbus attached\n");

    /* The DIPIR handshake inside attach can perform a CLIO reset, which may
     * clear CLIO configuration written before it.  Re-apply it rather than
     * assume it survived. */
    timer_init();
    REG32(CLIO_ADBIO) = (adbio | ADBIO_OTHERROM) & ~ADBIO_ROM2SEL;
    REG32(CLIO_TIM_SLACK) = 336;

    if (disc_wait_ready() != 0)
        halt_stage("disc not ready");
    if (disc_track_start(&first_block) != 0)
        halt_stage("disc track start");
    if (disc_find_label(first_block, label, &label_block) != 0) {
        log_str("no volume label\n");
        halt();
    }
    table_block = label_block + 1;
    mem_copy((void *)LABEL_COPY_ADDR, label, DISC_LABEL_SIZE);
    log_str("volume id: ");
    for (i = 40; i < 72 && label[i]; i++)
        log_char((char)label[i]);
    log_str("\n");

    if (disc_read_romtags(table_block, tags, 64, &ntags) != 0)
        halt_stage("RomTag table");

    for (i = 0; i < ntags; i++) {
        if (tags[i].subsystem != 0x0F)
            continue;
        switch (tags[i].type) {
        case 0x07: os_tag = &tags[i]; break;
        case 0x0F: old_misc_tag = &tags[i]; break;
        case 0x10: misc_tag = &tags[i]; break;
        case 0x17: perms_tag = &tags[i]; break;
        default: break;
        }
    }

    if (!os_tag) {
        log_str("no OS tag\n");
        halt();
    }
    if (!misc_tag && !old_misc_tag) {
        log_str("no misc tag\n");
        halt();
    }
    if (misc_tag)
        misc_tag = misc_tag;
    else
        misc_tag = old_misc_tag;

    if (perms_tag)
        permissions = perms_tag->offset; /* RSA_DEV_PERMS reserved word */

    mem_set(&set, 0, sizeof(set));

    if (component_load(table_block, misc_tag, dram_size, disc_last_block(), &set, &misc_addr) != 0)
        halt_stage("misc component load");
    if (component_load(table_block, os_tag, dram_size, disc_last_block(), &set, &kernel_addr) != 0)
        halt_stage("OS component load");
    loader_clear_gaps(&set, dram_size);

    REG32(BOOTDATA_ADDR) = 1;
    REG32(BOOTDATA_ADDR + 4) = LABEL_COPY_ADDR;
    REG32(BOOTDATA_ADDR + 8) = permissions;

    if (loader_validate_kernel(kernel_addr, &set, dram_size) != 0)
        halt_stage("kernel AIF validation");

    kernel_version = *(volatile uint8_t *)(kernel_addr + 0x94);
    kernel_revision = *(volatile uint8_t *)(kernel_addr + 0x95);
    log_kv("kernel", kernel_addr);
    log_kv("misc", misc_addr);
    log_kv("kernel_version", kernel_version);
    log_kv("kernel_revision", kernel_revision);
    log_kvhex("permissions", permissions);

    BOOT_KERNEL_AIF = kernel_addr;

    /* Quiesce CLIO interrupts before the kernel takes over. */
    REG32(CLIO_INTDIS0) = 0xFFFFFFFFu;
    REG32(CLIO_INTDIS1) = 0xFFFFFFFFu;
    REG32(CLIO_INTPEND0) = 0xFFFFFFFFu;
    REG32(CLIO_INTPEND1) = 0xFFFFFFFFu;

    REG32(CLIO_ADBIO) = adbio | ADBIO_OTHERROM;
    REG32(CLIO_TIM_SLACK) = slack;

    if (kernel_version >= 24) {
        r6 = KERNEL_ABI_NEW;
        r7 = BOOTDATA_ADDR;
    } else {
        r6 = KERNEL_ABI_OLD;
        r7 = LABEL_COPY_ADDR;
    }

    display_logo_finish();
    log_str("handoff\n");
    rom_handoff(r6, r7, misc_addr, kernel_addr);
}
