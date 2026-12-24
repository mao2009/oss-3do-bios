/* SPDX-License-Identifier: MIT */
/* Minimal entry: set a stack in DRAM and call the probe. */
    .section .text.start, "ax"
    .global _start
_start:
    /* Match the BIOS stack placement for the decoded DRAM size. The fixed
       2 MiB address aliases/outlives the stack region on smaller configs. */
    ldr sp, =0x001FDFF0             /* safe fallback used for bad MSYS */
    ldr r0, =0x64                   /* BIOS memory-config invalid flag */
    ldr r1, [r0]
    cmp r1, #0
    bne 1f
    ldr r0, =0x60                   /* BOOT_DRAM_SIZE */
    ldr r1, [r0]
    ldr r2, =0x000FFFFF
    tst r1, r2                      /* require 1 MiB alignment */
    bne 1f
    cmp r1, #0x00100000
    blo 1f
    cmp r1, #0x00800000
    bhi 1f
    ldr r2, =0x2010
    sub sp, r1, r2                  /* original probe offset from 2 MiB top */
1:  bl kanji_probe_main
1:  b 1b
