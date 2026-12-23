@ SPDX-License-Identifier: MIT
@
@ Boot ROM RomTag table at 0x03001000.
@
@ The disc operating system scans this table through the pointer published at
@ DRAM 0x2C.  Entry format (32 bytes): subsystem, type, version, revision,
@ flags, type specific, two reserved bytes, then u32 offset, u32 size and four
@ reserved words.
@
    .syntax unified
    .arm

    .section .romtags, "a"
    .global romtag_table
romtag_table:
    @ ROM_DIPIR: subsystem 0x10, type 0x20.  The offset is relative to this
    @ table's ROM block, then size, then the DRAM destination of the
    @ resident dipir blob.
    .word   0x10200000
    .word   0
    .word   __resident_load - 0x03001000
    .word   __resident_size
    .word   0x00000200
    .word   0, 0, 0

    @ ROM_KERNEL_CD: subsystem 0x10, type 0x31.  Points at the placeholder
    @ kernel header area.
    .word   0x10310000
    .word   0
    .word   0x0001E000
    .word   0x00000100
    .word   0, 0, 0, 0

    @ Zero subsystem terminates the table.
    .word   0, 0, 0, 0, 0, 0, 0, 0
