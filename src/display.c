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
#include "display_timing.h"

#define SCREEN_W 320u
#define SCREEN_H 240u
#define WORDS_PER_PAIR 320u
#define LOGO_W 128u
#define LOGO_H 128u
#define LOGO_X0 ((SCREEN_W - LOGO_W) / 2u)
#define LOGO_Y0 ((SCREEN_H - LOGO_H) / 2u)

static uint32_t fb_base;
static uint32_t vdl_base;
static LogoTiming logo_timing;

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

static void fb_clear(void)
{
    uint32_t i;

    for (i = 0; i < SCREEN_W * SCREEN_H / 2; i++)
        ((volatile uint32_t *)fb_base)[i] = 0;
}

static void logo_clear_rect(void)
{
    uint32_t py, x;

    for (py = 0; py < LOGO_H / 2u; py++) {
        volatile uint32_t *pair =
            (volatile uint32_t *)(fb_base + (LOGO_Y0 / 2u + py) * WORDS_PER_PAIR * 4u);
        for (x = 0; x < LOGO_W; x++)
            pair[LOGO_X0 + x] = 0;
    }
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
    fb_clear();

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
    uint32_t clut[16];
    uint32_t i, py;

    for (i = 0; i < 16; i++)
        clut[i] = clut_index(i + 1);

    for (py = 0; py < LOGO_H / 2u; py++) {
        /* Count VCNT wraps during the draw (slow on some emulators) but do not
         * blank mid-draw; expiry blanking stays in display_logo_poll/finish. */
        (void)logo_timing_poll(&logo_timing, vcnt());

        volatile uint32_t *pair =
            (volatile uint32_t *)(fb_base + (LOGO_Y0 / 2u + py) * WORDS_PER_PAIR * 4u) +
            LOGO_X0;
        const uint8_t *src_even = logo_pixels + (py * 2u) * (LOGO_W / 2u);
        const uint8_t *src_odd = logo_pixels + (py * 2u + 1u) * (LOGO_W / 2u);
        uint32_t bx;

        for (bx = 0; bx < LOGO_W / 2u; bx++) {
            uint32_t be = *src_even++;
            uint32_t bo = *src_odd++;

            /* Left pixel (even x): high nibble of each row byte. */
            *pair++ = (clut[be >> 4] << 16) | clut[bo >> 4];
            /* Right pixel (odd x): low nibble of each row byte. */
            *pair++ = (clut[be & 0xFu] << 16) | clut[bo & 0xFu];
        }
    }
    log_str("splash drawn\n");
}

void display_logo_begin(uint32_t timing)
{
    logo_timing_begin(&logo_timing, vcnt(), timing != 0);
}

void display_logo_poll(void)
{
    if (!logo_timing.started || logo_timing.expired)
        return;
    if (logo_timing_poll(&logo_timing, vcnt())) {
        logo_clear_rect();
        logo_timing_mark_expired(&logo_timing);
    }
}

void display_logo_finish(void)
{
    uint32_t guard = 0x02000000u;

    if (!logo_timing.started)
        return;
    while (!logo_timing.expired && guard--)
        display_logo_poll();
    if (!logo_timing.expired) {
        logo_clear_rect();
        logo_timing_mark_expired(&logo_timing);
    }
}
