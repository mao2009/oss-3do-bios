/* SPDX-License-Identifier: MIT */
/* Homebrew probe linked at its disc-load address: the oss-BIOS
   loader loads the AIF kernel image at 0x00010000 and make_disc.py
   prefixes a 256-byte AIF/3DO header area, so code starts at
   0x00010100. Absolute references (.rodata tables, string
   literals) must match thisaddress. */
OUTPUT_FORMAT("elf32-bigarm")
OUTPUT_ARCH(arm)
ENTRY(_start)
MEMORY { dram (rwx) : ORIGIN = 0x00010100, LENGTH = 2M }
SECTIONS {
    . = 0x00010100;
    .text : { *(.text.start) *(.text*) } >dram
    .rodata : { *(.rodata*) } >dram
    .data : { *(.data*) } >dram
    .bss : { *(.bss*) *(COMMON) } >dram
}
