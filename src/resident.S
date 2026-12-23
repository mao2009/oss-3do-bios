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

@ Record the return address in a per-mode diagnostic slot for the C
@ handler.  r0-r3 are left in place: the handler takes them as parameters,
@ so they are never spilled to fixed cells.  FIQ can preempt a service and
@ FIQ has its own slot, so the two entries cannot overwrite each other.
dipir_entry:
    mrs     r12, cpsr
    and     r12, r12, #0x1F
    cmp     r12, #0x11          @ FIQ mode
    adr     r12, dipir_diag
    addeq   r12, r12, #12      @ FIQ slot
    str     lr, [r12]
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

@ Per-mode diagnostics for the dipir services, inside the resident blob
@ that the ROM_DIPIR RomTag record declares (three words per mode):
@   +0  return address (dipir entry)   +4  entry count   +8  version count
@ The first group is for every mode except FIQ; the second is FIQ's own.
@ docs/DIPIR.md records the evidence that the disc OS leaves this area alone.
    .balign 4
    .global dipir_diag
dipir_diag:
    .word   0, 0, 0
    .word   0, 0, 0

    .ltorg
