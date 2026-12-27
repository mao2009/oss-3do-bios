/* SPDX-License-Identifier: MIT */
/* Early 3DO video initialization and the OSS BIOS splash logo. */
#ifndef OSS3DO_DISPLAY_H
#define OSS3DO_DISPLAY_H

#include <stdint.h>

/* Program the startup VDL, clear the framebuffer and enable video DMA.
 * vram_base is the physical address of video memory
 * (dram_size + 0xB0000 for the VDL, dram_size + 0xC0000 for the bitmap). */
void display_init(uint32_t dram_size);

/* Draw the shared OSS BIOS branding logo centred on the framebuffer. */
void display_draw_logo(void);

/* Start the VCNT-wrap logo timer (timing: 0 = NTSC 60 frames, 1 = PAL 50). */
void display_logo_begin(uint32_t timing);

/* Advance the logo timer and blank the framebuffer once its window elapses. */
void display_logo_poll(void);

/* Wait for the logo window to elapse (with a broken-VCNT guard), then blank. */
void display_logo_finish(void);

#endif
