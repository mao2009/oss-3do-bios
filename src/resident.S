@ SPDX-License-Identifier: MIT
@
@ Resident dipir services, linked to run from DRAM 0x200.
@
@ The disc operating system expects the 11-word service table at 0x200 and
@ exception vectors that can branch to code below 0x10000.  This blob is
@ copied from the boot ROM to 0x200 by the reset code.
@
    .syntax unified
    .arm

    .section .resident, "ax"
    .global resident_start
resident_start:
    @ 0x200: dipir service table (11 words).
    b       dipir_entry
    b       rsa_check
    b       gen_rsa_check
    b       query_sysinfo
    b       set_sysinfo
    b       sector_ecc
    .word   11
    b       open_romfile
    b       read_romfile
    b       close_romfile
    b       disc_os_version

@ Record the call arguments and return address in scratch cells so the C
@ handler can log them (r0-r3 and lr are otherwise clobbered by its prologue).
dipir_entry:
    ldr     r12, =0x80
    stmia   r12, {r0-r3}
    str     lr, [r12, #16]
    ldr     pc, =rom_dipir_entry
@ RSA services report success unconditionally.  This boot ROM performs no
@ signature verification and must not be described as authenticated boot.
rsa_check:
    mov     r0, #1
    mov     pc, lr
gen_rsa_check:
    mov     r0, #1
    mov     pc, lr
@ QueryROMSysInfo(tag, info, size) -> scalar in r0.
@ Leaf implementation: no stack use, as dipir runs on the caller's stack.
query_sysinfo:
    ldr     r3, =0x00010001
    cmp     r0, r3
    bne     1f
    mov     r3, #0x38
    ldr     r0, [r3]
    cmp     r0, #0
    moveq   r0, #50
    movne   r0, #60
    mov     pc, lr
1:
    ldr     r3, =0x00020004
    cmp     r0, r3
    bne     2f
    mov     r3, #0x38
    ldr     r3, [r3]
    cmp     r3, #0
    ldreq   r0, =0x00010101
    ldrne   r0, =0x00020202
    mov     pc, lr
2:
    mvn     r0, #1                @ -2, unsupported
    mov     pc, lr
set_sysinfo:
    mvn     r0, #1                @ -2
    mov     pc, lr
sector_ecc:
    mov     r0, #0
    mov     pc, lr
open_romfile:
    mov     r0, #0
    mov     pc, lr
read_romfile:
    mov     r0, #0
    mov     pc, lr
close_romfile:
    mov     r0, #0
    mov     pc, lr
disc_os_version:
    ldr     pc, =rom_disc_os_version

@ Exception entry points (targets of the vector table installed by C).
    .global vec_reset
vec_reset:
    ldr     pc, =rom_launcher
    .global vec_undef
vec_undef:
    b       trap_undef
    .global vec_swi
vec_swi:
    movs    pc, lr
    .global vec_pabt
vec_pabt:
    b       trap_pabt
    .global vec_dabt
vec_dabt:
    b       trap_dabt
    .global vec_addr
vec_addr:
    b       trap_addr
    .global vec_irq
vec_irq:
    subs    pc, lr, #4
    .global vec_fiq
vec_fiq:
    subs    pc, lr, #4

trap_undef:
    mov     r0, #0x3000
    ldr     r1, =0xDEAD0001
    str     r1, [r0]
    b       .
trap_pabt:
    mov     r0, #0x3000
    ldr     r1, =0xDEAD0002
    str     r1, [r0]
    b       .
trap_dabt:
    mov     r0, #0x3000
    ldr     r1, =0xDEAD0003
    str     r1, [r0]
    b       .
trap_addr:
    mov     r0, #0x3000
    ldr     r1, =0xDEAD0004
    str     r1, [r0]
    b       .

    .ltorg
