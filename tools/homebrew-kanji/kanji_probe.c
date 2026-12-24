/* SPDX-License-Identifier: MIT */
/* Minimal GCC-built 3DO homebrew probe (CR09-13, CR13-03/04, Round 14 v5).
 *
 * Booted as the disc OS kernel via tools/homebrew-kanji/make_disc.py
 * (format per this repo's src/loader.c + src/disc_parse.c, which are
 * the contract for the oss-BIOS loader). It:
 *   1. tries CLIO ADBIO bank-select variants and scans candidate
 *      ROM bases for a JFNT chunk at ROM offset +0x84,
 *   2. records hits, chunk field values and glyph-slot checksums to
 *      a zero-initialized DRAM signature page (0x00180000) for
 *      emulator inspection,
 *   3. if a JFNT chunk is found and its chunk/offset/read bounds are
 *      valid, blits the first non-blank full-width glyph (and a
 *      marker rectangle) into the BIOS splash framebuffer, so
 *      execution + ROM2 reads are visible in a screenshot.
 *      Framebuffer follows src/display.c: fb_base = dram_size +
 *      0xC0000, LRFORM paired-line words.
 * ADBIO bits per src/hw.h: OTHERROM=0x40, ROM2SEL=0x04.
 *
 * Signature page layout (32 u32 words, zeroed before first use;
 * ADBIO and JFNT outputs occupy distinct words):
 *   [0]  "KANJ" magic            [1]  hit count (0..4)
 *   [2..5] hit ROM bases         [7]  JFNT bounds status
 *                                     (0=ok/no chunk, 1=bad chunk_size,
 *                                      2=bad offsetHbitmap, 3=bad offsetZbitmap)
 *   [8]  ADBIO on entry          [9]  offsetHbitmap (+0x58)
 *   [10] offsetZbitmap (+0x5C)   [11] slot-0 checksum
 *   [12] JFNT chunk size (+0x04) [13] winning ADBIO variant
 *   [14] first non-blank slot    [15] that slot's checksum
 *   [16] completion marker (0xC0FFEE01)
 */
typedef unsigned int u32;
typedef unsigned char u8;

#define SIGNATURE_PAGE ((volatile u32 *)0x00180000u)
#define SIGNATURE_MAGIC 0x4B414E4Au /* "KANJ" */
#define CLIO_ADBIO ((volatile u32 *)0x03400084u)
#define ADBIO_OTHERROM 0x40u
#define ADBIO_ROM2SEL 0x04u
#define JFNT_OFFSET 0x84u     /* JFNT magic at ROM base + 0x84 */
#define JFNT_HEADER_LEN 0x84u /* headerLength field @JFNT+0x0C */
#define ROM2_SIZE 0x100000u   /* 1 MiB Kanji ROM2 window */
#define FULL_GLYPH_BYTES 128u /* 16x16, 4bpp */
#define MAX_FULL_SLOTS 200u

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

static void blit_glyph(const volatile u8 *glyph)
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

    for (i = 0; i < 32u; i++)
        page[i] = 0u;
    page[0] = SIGNATURE_MAGIC;
    page[8] = *CLIO_ADBIO; /* ADBIO on entry (never overwritten by JFNT data) */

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
        volatile u8 *jfnt = (volatile u8 *)(page[2] + JFNT_OFFSET);
        u32 off_h = *(volatile u32 *)(jfnt + 0x58);
        u32 off_z = *(volatile u32 *)(jfnt + 0x5C);
        u32 chunk = *(volatile u32 *)(jfnt + 0x04);
        unsigned sum = 0;
        unsigned s, k, max_slots;
        int valid = 1;
        page[9] = off_h;
        page[10] = off_z;
        page[12] = chunk;
        /* Validate chunk-relative offsets before deriving any read address.
           chunk_size <= ROM2_SIZE - JFNT_OFFSET keeps every bounded
           jfnt[off_z + s*128 + k] inside the 1 MiB ROM2 window with no
           32-bit pointer wrap. */
        if (chunk <= JFNT_HEADER_LEN || chunk > ROM2_SIZE - JFNT_OFFSET) {
            page[7] = 1u; /* chunk size outside ROM2 window */
            valid = 0;
        } else if (off_h >= chunk) {
            page[7] = 2u; /* offsetHbitmap outside chunk */
            valid = 0;
        } else if (off_z >= chunk || (chunk - off_z) < FULL_GLYPH_BYTES) {
            page[7] = 3u; /* offsetZbitmap leaves no full glyph slot */
            valid = 0;
        }
        if (valid) {
            /* checksum first stored full glyph slot */
            for (k = 0; k < FULL_GLYPH_BYTES; k++)
                sum += jfnt[off_z + k];
            page[11] = sum;
            /* blit first non-blank full slot (bounded by chunk and slot cap) */
            max_slots = (chunk - off_z) / FULL_GLYPH_BYTES;
            if (max_slots > MAX_FULL_SLOTS)
                max_slots = MAX_FULL_SLOTS;
            for (s = 0; s < max_slots; s++) {
                unsigned z = 0;
                for (k = 0; k < FULL_GLYPH_BYTES; k++)
                    z += jfnt[off_z + s * FULL_GLYPH_BYTES + k];
                if (z) {
                    page[14] = s;
                    page[15] = z;
                    blit_glyph(jfnt + off_z + s * FULL_GLYPH_BYTES);
                    break;
                }
            }
        }
    }
    kprint_str("\nKANJ hits=");
    kprint_hex(page[1]);
    kprint_str(" adbio_var=");
    kprint_hex(page[13]);
    kprint_str(" chunk=");
    kprint_hex(page[12]);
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
