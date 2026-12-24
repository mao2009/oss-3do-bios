/* SPDX-License-Identifier: MIT */
/* Homebrew probe linked at DRAM base (guest code area). */
OUTPUT_FORMAT("elf32-bigarm")
OUTPUT_ARCH(arm)
ENTRY(_start)
MEMORY { dram (rwx) : ORIGIN = 0x00000000, LENGTH = 2M }
SECTIONS {
    . = 0x00000000;
    .text : { *(.text.start) *(.text*) } >dram
    .rodata : { *(.rodata*) } >dram
    .data : { *(.data*) } >dram
    .bss : { *(.bss*) *(COMMON) } >dram
}
