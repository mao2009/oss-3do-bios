/* SPDX-License-Identifier: MIT */
/* Early 3DO video initialization and splash drawing.
 *
 * The 3DO framebuffer is 16 bit per pixel and stored in paired-line (LRFORM)
 * order: pixel (x,y) is the halfword at index (y>>1)*640 + x*2 + (y&1).  Two
 * vertically adjacent pixels therefore share one 32-bit word, which lets all
 * drawing code use word stores only (the ARM60 has no halfword transfers).
 *
 * The VDL (display list) is the same structure the reference startup code
 * uses: one entry that loads the palette and the background/display control
 * words, one entry that displays 240 bitmap lines, and one entry that loops
 * the list.
 */
#include "display.h"
#include "hw.h"
#include "log.h"
#include "logo_data.h"

#define SCREEN_W 320u
#define SCREEN_H 240u
#define WORDS_PER_PAIR 320u

static uint32_t fb_base;
static uint32_t vdl_base;

static uint32_t vcnt(void)
{
    return REG32(CLIO_VCNT) & 0x7FFu;
}

static void wait_lines(uint32_t lines)
{
    uint32_t last = vcnt();
    uint32_t seen = 0;
    uint32_t guard = 0x01000000;

    while (seen < lines && guard--) {
        uint32_t v = vcnt();
        if (v != last)
            seen++;
        last = v;
    }
}

static void wait_safe_window(void)
{
    uint32_t guard = 0x01000000;

    while (guard--) {
        uint32_t v = vcnt();
        if (v >= 10 && v < 13)
            return;
    }
}

static uint32_t clut_index(uint32_t i)
{
    /* One palette entry selected by all three channel indices. */
    return (i << 10) | (i << 5) | i;
}

void display_init(uint32_t dram_size)
{
    uint32_t i;
    volatile uint32_t *vdl;

    fb_base = dram_size + 0xC0000u;
    vdl_base = dram_size + 0xB0000u;
    vdl = (volatile uint32_t *)vdl_base;

    log_kvhex("fb", fb_base);
    log_kvhex("vdl", vdl_base);

    /* Clear the whole 320x240 bitmap (paired lines, 32-bit words). */
    for (i = 0; i < SCREEN_W * SCREEN_H / 2; i++)
        ((volatile uint32_t *)fb_base)[i] = 0;

    /* Entry A: 34 control words - 32 CLUT entries, background, display. */
    vdl[0] = 0x00004410u;      /* persist 16, 34 control words */
    vdl[1] = fb_base;
    vdl[2] = fb_base;
    vdl[3] = vdl_base + 0x98;
    for (i = 0; i < 32; i++) {
        uint32_t r = 0, g = 0, b = 0;
        if (i == 0) {
            r = g = b = 0;
        } else if (i <= 4) {
            uint32_t rgb = logo_palette[i - 1];
            r = (rgb >> 16) & 0xFF;
            g = (rgb >> 8) & 0xFF;
            b = rgb & 0xFF;
        }
        vdl[4 + i] = (i << 24) | (r << 16) | (g << 8) | b;
    }
    vdl[36] = 0xE0000000u;     /* background: black */
    vdl[37] = 0xC001002Cu;     /* display control */

    /* Entry B: display 240 bitmap lines from fb_base. */
    vdl[38] = 0x002182F0u;     /* persist 240, 1 ctrl word, FBA, video DMA */
    vdl[39] = fb_base;
    vdl[40] = fb_base;
    vdl[41] = vdl_base + 0xAC;
    vdl[42] = 0xE0000000u;

    /* Entry C: one blank line, then loop. */
    vdl[43] = 0x00000200u;
    vdl[44] = fb_base;
    vdl[45] = fb_base;
    vdl[46] = vdl_base;
    vdl[47] = 0xE0000000u;

    REG32(MADAM_VDLHEAD) = vdl_base;

    /* Enable video DMA in the documented safe scanline window. */
    wait_safe_window();
    REG32(MADAM_MCTL) |= MCTL_VSCTXEN;
    wait_lines(263);
    wait_safe_window();
    REG32(MADAM_MCTL) |= MCTL_CLUTXEN;

    log_str("display enabled\n");
}

void display_draw_logo(void)
{
    const uint32_t x0 = (SCREEN_W - 128u) / 2u;
    const uint32_t y0 = (SCREEN_H - 128u) / 2u;
    uint32_t py, x;

    for (py = 0; py < 128u / 2u; py++) {
        uint32_t *pair = (uint32_t *)(fb_base + (y0 / 2u + py) * WORDS_PER_PAIR * 4u);
        for (x = 0; x < 128u; x++) {
            uint32_t row = (py * 2u) * 64u + (x >> 1);
            uint32_t byte = logo_pixels[row];
            uint32_t even = (x & 1u) ? (byte & 0xFu) : (byte >> 4);
            row = (py * 2u + 1u) * 64u + (x >> 1);
            byte = logo_pixels[row];
            uint32_t odd = (x & 1u) ? (byte & 0xFu) : (byte >> 4);
            uint32_t ce = clut_index(even + 1);
            uint32_t co = clut_index(odd + 1);
            pair[x0 + x] = (ce << 16) | co;
        }
    }
    log_str("splash drawn\n");
}
