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

#endif
