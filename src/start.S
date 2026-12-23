@ SPDX-License-Identifier: MIT
@
@ oss-3do-bios reset and low level entry code.
@
@ The 3DO resets the ARM60 at address zero while the boot ROM is aliased
@ over low memory.  This entry releases that overlay, sizes DRAM, installs
@ stacks, copies the resident dipir blob to DRAM 0x200 and enters C.
@
    .syntax unified
    .arm

    .section .boot, "ax"
    .global _reset
_reset:
    @ Still executing through the low ROM alias here: jump to the permanent
    @ high mapping before releasing the overlay.
    ldr     pc, =rom_launcher

    .text
    .global rom_launcher
rom_launcher:
    @ Supervisor mode, IRQ and FIQ masked.
    msr     cpsr_c, #0xD3

    @ Release the low-memory ROM overlay: the first DRAM write does it and
    @ 0x3C is reserved scratch for exactly this purpose.
    mov     r0, #0
    mov     r1, #0x3C
    str     r0, [r1]

    @ Decode DRAM size from MADAM MSYS:
    @   b0 = 1 << ((v >> 4) & 6); b1 = 1 << ((v >> 2) & 6)
    @   size = ((b0 >> 2) + (b1 >> 2)) << 20
    ldr     r1, =0x03300004
    ldr     r0, [r1]
    and     r2, r0, #0x60
    mov     r2, r2, lsr #4
    mov     r3, #1
    mov     r3, r3, lsl r2
    and     r2, r0, #0x18
    mov     r2, r2, lsr #2
    mov     r4, #1
    mov     r4, r4, lsl r2
    add     r3, r3, r4
    mov     r3, r3, lsr #2
    mov     r3, r3, lsl #20

    @ Sanity: accept 1 MiB .. 8 MiB.  An unknown configuration gets a safe
    @ stack for early diagnostics but is flagged at 0x64 and never used as
    @ a valid memory size.
    mov     r5, #0
    cmp     r3, #0x00100000
    blo     .Lbadmem
    cmp     r3, #0x00800000
    bhi     .Lbadmem
    b       .Lmemsize
.Lbadmem:
    ldr     r3, =0x00200000
    mov     r5, #1
.Lmemsize:
    mov     r4, r3

    @ Clear the resident 64 KiB page (vectors, dipir, boot cells).
    mov     r0, #0
    mov     r1, #0x10000
    mov     r2, #0
.Lclear:
    str     r2, [r0], #4
    cmp     r0, r1
    bne     .Lclear

    @ Banked stacks: FIQ, IRQ, ABT, UND below the top; SVC at the top.
    msr     cpsr_c, #0xD1          @ FIQ
    sub     sp, r4, #0x10000
    msr     cpsr_c, #0xD2          @ IRQ
    sub     sp, r4, #0x11000
    msr     cpsr_c, #0xD7          @ ABT
    sub     sp, r4, #0x13000
    msr     cpsr_c, #0xDB          @ UND
    sub     sp, r4, #0x14000
    msr     cpsr_c, #0xD3          @ SVC
    sub     sp, r4, #16

    @ Preserve the memory-configuration validity flag across the copy loop.
    ldr     r0, =0x64
    str     r5, [r0]

    @ Copy the resident blob from ROM to 0x200.
    ldr     r1, =__resident_load
    mov     r2, #0x200
    ldr     r3, =__resident_size
    add     r3, r3, r2
.Lcopy:
    cmp     r2, r3
    bhs     .Lcopydone
    ldr     r5, [r1], #4
    str     r5, [r2], #4
    b       .Lcopy
.Lcopydone:

    @ Publish the boot cells shared with the disc OS.
    ldr     r0, =0
    ldr     r1, =0x0301F000
    str     r1, [r0, #0x28]
    ldr     r1, =0x03001000
    str     r1, [r0, #0x2C]
    ldr     r1, =rom_launcher
    str     r1, [r0, #0x30]
    ldr     r1, =0xB00710AD
    str     r1, [r0, #0x34]
    str     r4, [r0, #0x60]
    mov     r1, #0
    str     r1, [r0, #0x38]
    str     r1, [r0, #0x3C]
    str     r1, [r0, #0x40]

    @ boot_main(dram_size)
    mov     r0, r4
    ldr     r1, =boot_main
    mov     lr, pc
    mov     pc, r1

    @ boot_main does not return.
.Lhalt:
    b       .Lhalt

@
@ uint32_t udivmod32(uint32_t n, uint32_t d, uint32_t *rem)
@
@ The ARM60 has no divide instruction and GCC's constant-division
@ sequences use UMULL, which the ARM60 does not implement.  Repeated
@ subtraction is fast enough for the boot loader's MSF arithmetic.
@
    .global udivmod32
    .type udivmod32, %function
udivmod32:
    mov     r3, #0
1:
    cmp     r0, r1
    bcc     2f
    sub     r0, r0, r1
    add     r3, r3, #1
    b       1b
2:
    str     r0, [r2]
    mov     r0, r3
    mov     pc, lr
    .size udivmod32, . - udivmod32

@
@ noreturn rom_handoff(r6, r7, r8, entry)
@
    .global rom_handoff
    .type rom_handoff, %function
rom_handoff:
    msr     cpsr_c, #0xD3
    mov     r6, r0
    mov     r7, r1
    mov     r8, r2
    @ The kernel expects the SVC stack exactly at the top of DRAM.
    mov     r4, #0x60
    ldr     r4, [r4]
    sub     sp, r4, #16
    mov     pc, r3
    .size rom_handoff, . - rom_handoff

    .ltorg
