/* SPDX-License-Identifier: MIT */
/* Minimal entry: set a stack in DRAM and call the probe. */
    .section .text.start, "ax"
    .global _start
_start:
    ldr sp, =0x001FDFF0
    bl kanji_probe_main
1:  b 1b
