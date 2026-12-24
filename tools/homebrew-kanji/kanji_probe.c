/* SPDX-License-Identifier: MIT */
/* Minimal GCC-built 3DO homebrew probe (CR09-13).
 *
 * Purpose: when booted from a 3DO disc image, record in DRAM whether
 * a JFNT chunk (Kanji ROM2) is visible to guest code, and where.
 * This distinguishes direct ROM2 reads from Portfolio font-API
 * rendering (not attempted here: no SDK headers, by design).
 *
 * The guest-visible ROM2 base address is NOT assumed: the probe
 * scans a small candidate table and records every base whose first
 * word is "JFNT". Results are written to a fixed DRAM signature
 * page (0x00180000) for emulator-side inspection.
 *
 * Build: see build.sh (arm-none-eabi-gcc, -march=armv4, static ISA
 * check with tools/check_isa.py). Running still requires a valid
 * 3DO disc image around the produced binary (see README.md).
 */
typedef unsigned int u32;
typedef unsigned char u8;

#define SIGNATURE_PAGE ((volatile u32 *)0x00180000u)
#define SIGNATURE_MAGIC 0x4B414E4Au /* "KANJ" */

static const u32 CANDIDATE_BASES[] = {
    0x03000000u, /* main ROM window (oss-3do-bios ld/rom.ld) */
    0x03800000u,
    0x04000000u,
    0x00000084u, /* JFNT chunk offset if ROM2 aliased at zero */
};

void kanji_probe_main(void)
{
    volatile u32 *page = SIGNATURE_PAGE;
    unsigned i;
    page[0] = SIGNATURE_MAGIC;
    page[1] = 0; /* number of JFNT hits */
    for (i = 0; i < sizeof(CANDIDATE_BASES) / sizeof(CANDIDATE_BASES[0]); i++) {
        u32 base = CANDIDATE_BASES[i];
        if (*(volatile u32 *)base == 0x4A464E54u) { /* "JFNT" BE */
            page[2 + page[1]] = base;
            page[1]++;
        }
    }
    /* If a JFNT chunk was found, record chunk_size (word @+0x04)
       and a simple checksum of the first stored full glyph slot
       (value of the offsetZbitmap field stored @+0x5C, 128 bytes) so a future
       booted run can prove byte-level ROM2 reads beyond the magic. */
    if (page[1] > 0) {
        volatile unsigned char *jfnt = (volatile unsigned char *)page[2];
        unsigned sum = 0;
        unsigned i;
        page[8] = *(volatile u32 *)(jfnt + 4);
        for (i = 0; i < 128; i++) {
            sum += jfnt[0x2844 + i]; /* offsetZbitmap value: first full glyph slot */
        }
        page[9] = sum;
        /* deliberately-known-pattern slot: first half glyph of a
           Shinonome ROM is space (blank); record its byte sum too */
        sum = 0;
        for (i = 0; i < 64; i++) {
            sum += jfnt[0x84 + i];
        }
        page[10] = sum;
    }
    page[12] = 0xC0FFEE01u; /* probe completed (reserved slot) */
    for (;;) {
        /* halt in place; emulator stop/timeout ends the run */
    }
}
