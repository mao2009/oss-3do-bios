/* SPDX-License-Identifier: MIT */
/* Minimal GCC-built 3DO homebrew probe (CR09-13, Round 13 v4).
 *
 * Booted as the disc OS kernel via tools/homebrew-kanji/make_disc.py
 * (format per this repo's src/loader.c + src/disc_parse.c, which are
 * the contract for the oss-BIOS loader). It:
 *   1. tries CLIO ADBIO bank-select variants and scans candidate
 *      ROM bases for a JFNT chunk at ROM offset +0x84,
 *   2. records hits, chunk field values and glyph-slot checksums to
 *      a DRAM signature page (0x00180000) for emulator inspection,
 *   3. if a JFNT chunk is found, blits the first non-blank
 *      full-width glyph (and a marker rectangle) into the BIOS
 *      splash framebuffer, so execution + ROM2 reads are visible
 *      in a screenshot. Framebuffer follows src/display.c:
 *      fb_base = dram_size + 0xC0000, LRFORM paired-line words.
 * ADBIO bits per src/hw.h: OTHERROM=0x40, ROM2SEL=0x04.
 */
typedef unsigned int u32;
typedef unsigned char u8;

#define SIGNATURE_PAGE ((volatile u32 *)0x00180000u)
#define SIGNATURE_MAGIC 0x4B414E4Au /* "KANJ" */
#define CLIO_ADBIO ((volatile u32 *)0x03400084u)
#define ADBIO_OTHERROM 0x40u
#define ADBIO_ROM2SEL 0x04u

static const u32 CANDIDATE_BASES[] = {
    0x03000000u, /* main ROM window */
    0x03800000u, /* ANVIL window */
    0x06000000u,
};
static const u32 FB_CANDIDATES[] = {
    0x00200000u + 0x000C0000u, /* 2 MiB DRAM */
    0x00100000u + 0x000C0000u, /* 1 MiB DRAM */
};

static void draw_marker(u32 word)
{
    unsigned f, x, y;
    for (f = 0; f < sizeof(FB_CANDIDATES) / sizeof(FB_CANDIDATES[0]); f++) {
        volatile u32 *fb = (volatile u32 *)FB_CANDIDATES[f];
        for (y = 88; y < 152; y += 2) {
            for (x = 120; x < 200; x++) {
                fb[((y >> 1) * 320u) + x * 2u] = word;
                fb[((y >> 1) * 320u) + x * 2u + 1u] = word;
            }
        }
    }
}

static void blit_glyph(const u8 *glyph)
{
    /* 16x16, 4bpp: 128 bytes, row-major, MSB-first nibbles.
       LRFORM word: two vertically adjacent 16bpp pixels. */
    unsigned f, x, row;
    for (f = 0; f < sizeof(FB_CANDIDATES) / sizeof(FB_CANDIDATES[0]); f++) {
        volatile u32 *fb = (volatile u32 *)FB_CANDIDATES[f];
        for (row = 0; row < 16; row += 2) {
            for (x = 0; x < 16; x++) {
                u32 hi = (glyph[row * 8 + (x >> 1)] >> ((1u - (x & 1u)) * 4)) & 0xFu;
                u32 lo = (glyph[(row + 1) * 8 + (x >> 1)] >> ((1u - (x & 1u)) * 4)) & 0xFu;
                u32 li = lo ? (lo >= 12 ? 4u : lo >= 6 ? 3u : lo >= 2 ? 2u : 1u) : 0u;
                u32 ui = hi ? (hi >= 12 ? 4u : hi >= 6 ? 3u : hi >= 2 ? 2u : 1u) : 0u;
                u32 px = li | (ui << 16);
                unsigned dx = (32u + x) * 2u, dy = 32u + row;
                fb[((dy >> 1) * 320u) + dx + (dy & 1u)] = px;
            }
        }
    }
}

static void kprint_hex(unsigned v)
{
    volatile u32 *kp = (volatile u32 *)0x03300000u; /* MADAM_KPRINT */
    int sh;
    const char *d = "0123456789abcdef";
    for (sh = 28; sh >= 0; sh -= 4)
        *kp = (u32)d[(v >> sh) & 15u];
}
static void kprint_str(const char *s)
{
    volatile u32 *kp = (volatile u32 *)0x03300000u;
    while (*s) *kp = (u32)*s++;
}

void kanji_probe_main(void)
{
    volatile u32 *page = SIGNATURE_PAGE;
    unsigned v, i;

    page[0] = SIGNATURE_MAGIC;
    page[1] = 0; /* hits */
    page[8] = *CLIO_ADBIO; /* ADBIO on entry */

    /* ADBIO variants: (OTHERROM set, ROM2SEL clear), (both set),
       (OTHERROM clear, ROM2SEL set), (both clear). */
    static const u32 VARIANTS[4] = {0x40u, 0x44u, 0x04u, 0x00u};
    u32 saved = *CLIO_ADBIO;
    for (v = 0; v < 4; v++) {
        *CLIO_ADBIO = (saved & ~(ADBIO_OTHERROM | ADBIO_ROM2SEL)) | VARIANTS[v];
        for (i = 0; i < sizeof(CANDIDATE_BASES) / sizeof(CANDIDATE_BASES[0]); i++) {
            u32 base = CANDIDATE_BASES[i];
            if (*(volatile u32 *)(base + 0x84u) == 0x4A464E54u) { /* "JFNT" */
                if (page[1] < 4) {
                    page[2 + page[1]] = base;
                    page[1]++;
                }
                page[13] = VARIANTS[v];
            }
        }
        if (page[1] > 0)
            break;
    }
    /* keep winning ADBIO variant selected while reading glyphs */

    draw_marker(page[1] > 0 ? 0x04040404u : 0x11111111u);

    if (page[1] > 0) {
        volatile u8 *jfnt = (volatile u8 *)(page[2] + 0x84u);
        u32 off_h = *(volatile u32 *)(jfnt + 0x58);
        u32 off_z = *(volatile u32 *)(jfnt + 0x5C);
        u32 chunk = *(volatile u32 *)(jfnt + 0x04);
        unsigned sum = 0;
        unsigned s, k;
        page[8] = chunk;
        page[9] = off_h;
        page[10] = off_z;
        /* checksum first stored full glyph slot */
        for (k = 0; k < 128; k++)
            sum += jfnt[off_z + k];
        page[11] = sum;
        /* blit first non-blank full slot (max 200 slots searched) */
        for (s = 0; s < 200; s++) {
            unsigned z = 0;
            for (k = 0; k < 128; k++)
                z += jfnt[off_z + s * 128u + k];
            if (z) {
                page[14] = s;
                page[15] = z;
                blit_glyph(jfnt + off_z + s * 128u);
                break;
            }
        }
    }
    kprint_str("\nKANJ hits=");
    kprint_hex(page[1]);
    kprint_str(" adbio_var=");
    kprint_hex(page[13]);
    kprint_str(" chunk=");
    kprint_hex(page[8]);
    kprint_str(" offz=");
    kprint_hex(page[10]);
    kprint_str(" slot=");
    kprint_hex(page[14]);
    kprint_str(" slotsum=");
    kprint_hex(page[11]);
    kprint_str(" bases=");
    kprint_hex(page[2]);
    kprint_str(",");
    kprint_hex(page[3]);
    if (page[1] > 0) {
        volatile u8 *jf = (volatile u8 *)(page[2] + 0x84u);
        kprint_str(" jw=");
        kprint_hex(*(volatile u32 *)(jf));
        kprint_str(",");
        kprint_hex(*(volatile u32 *)(jf + 4));
        kprint_str(",");
        kprint_hex(*(volatile u32 *)(jf + 0x58));
        kprint_str(",");
        kprint_hex(*(volatile u32 *)(jf + 0x5C));
    }
    kprint_str("\n");
    *CLIO_ADBIO = saved;
    page[16] = 0xC0FFEE01u; /* completed */
    for (;;) {
        /* halt in place; emulator timeout ends the run */
    }
}
