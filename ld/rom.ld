/* SPDX-License-Identifier: MIT */
/* oss-3do-bios ROM linker script.
 *
 * The 3DO maps the boot ROM at 0x03000000 (1 MiB).  On reset the ROM is also
 * aliased at address zero until the first DRAM write releases the overlay.
 *
 * ROM image layout:
 *   0x00000  reset entry (executed through the low alias at reset)
 *   0x01000  RomTag table (subsystem 0x10)
 *   0x02000  boot code
 *   ...
 *   0x1F000  placeholder kernel header (zero version), referenced by a
 *            ROM_KERNEL_CD tag
 *   ...
 *
 * The resident dipir blob is position dependent: it is linked to run at
 * DRAM 0x200 and copied there by the reset code, but stored in the ROM.
 */

OUTPUT_FORMAT("elf32-bigarm")
OUTPUT_ARCH(arm)
ENTRY(_reset)

MEMORY
{
  rom (rx)  : ORIGIN = 0x03000000, LENGTH = 1M
  dram (rwx): ORIGIN = 0x00000000, LENGTH = 2M
}

PHDRS
{
  rom      PT_LOAD FLAGS(5);   /* read + execute */
  resident PT_LOAD FLAGS(5);
  kernel   PT_LOAD FLAGS(4);   /* read only */
  ram      PT_LOAD FLAGS(6);   /* read + write, no file contents */
}

SECTIONS
{
  .boot 0x03000000 :
  {
    KEEP(*(.boot))
    . = ALIGN(4);
  } > rom :rom

  .romtags 0x03001000 :
  {
    KEEP(*(.romtags))
    . = ALIGN(4);
  } > rom :rom

  .text 0x03002000 :
  {
    *(.text*)
    *(.rodata*)
    . = ALIGN(4);
  } > rom :rom

  .data :
  {
    *(.data*)
    . = ALIGN(4);
  } > rom :rom

  /* .bss lives in the resident low page, away from the vector page and
   * the dipir blob.  It is not part of the ROM image. */
  .bss 0x00005000 (NOLOAD) : AT(0x00005000)
  {
    *(.bss*)
    *(COMMON)
    . = ALIGN(4);
  } :ram

  /* Resident blob: runs at 0x200, stored in ROM. */
  .resident 0x200 : AT(LOADADDR(.data) + SIZEOF(.data))
  {
    __resident_start = .;
    KEEP(*(.resident))
    . = ALIGN(4);
    __resident_end = .;
  } :resident

  __resident_load = LOADADDR(.resident);
  __resident_size = __resident_end - __resident_start;

  /* Placeholder kernel header area in ROM.  Must stay inside the image. */
  .kernel_placeholder 0x0301F000 :
  {
    KEEP(*(.kernel_placeholder))
    . = ALIGN(4);
  } > rom :kernel

  ASSERT(__resident_end <= 0x00003000, "resident blob overlaps the boot log")
  ASSERT(0x00004000 <= 0x00005000, "boot log overlaps .bss")
  ASSERT(__resident_load + __resident_size <= 0x0301F000,
         "resident image overlaps the kernel placeholder")

  /DISCARD/ :
  {
    *(.ARM.exidx*)
    *(.ARM.attributes)
    *(.comment)
    *(.note*)
  }
}
