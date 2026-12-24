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
    @ Low-alias exception table.  Until the overlay is released the ROM is
    @ mapped at zero, so these eight words are the CPU's vectors; the reset
    @ entry jumps to the permanent high mapping and every other exception
    @ stops in a recorded trap instead of running into the reset code.
    @ Each entry loads its target from the literal pool at 0x20..0x3C
    @ (PC is the entry address + 8, so the offset is 0x18 for all eight).
    ldr     pc, [pc, #0x18]      @ reset
    ldr     pc, [pc, #0x18]      @ undefined instruction
    ldr     pc, [pc, #0x18]      @ software interrupt
    ldr     pc, [pc, #0x18]      @ prefetch abort
    ldr     pc, [pc, #0x18]      @ data abort
    ldr     pc, [pc, #0x18]      @ address exception
    ldr     pc, [pc, #0x18]      @ IRQ
    ldr     pc, [pc, #0x18]      @ FIQ
    .word   rom_launcher
    .word   early_trap_undef
    .word   early_trap_swi
    .word   early_trap_pabt
    .word   early_trap_dabt
    .word   early_trap_addr
    .word   early_trap_irq
    .word   early_trap_fiq

    .text
    .global rom_launcher
rom_launcher:
    @ Release the low-memory ROM overlay first: the first DRAM write does it
    @ and 0x3C is reserved scratch for exactly this purpose.  The warm-resume
    @ cells are only readable once DRAM is visible.
    mov     r0, #0
    mov     r1, #0x3C
    str     r0, [r1]

    @ Warm resume.  A CLIO DIPIR reset asserts the ARM reset input while the
    @ interrupted context (registers, stack) stays in the CPU and DRAM is
    @ retained.  SPSR_svc is NOT defined by a reset and is therefore not
    @ restored here (HARDWARE_UNVERIFIED: actual SPSR behaviour on reset is
    @ not confirmed on hardware; the code assumes it is undefined).  xbus_dipir_reset()
    @ publishes its continuation at 0x40; resume it instead of repeating the
    @ cold boot.
    ldr     r0, =0x34
    ldr     r1, [r0]
    ldr     r2, =0xB00710AD
    cmp     r1, r2
    bne     .Lcold_boot
    ldr     r0, =0x03400028
    ldr     r1, [r0]
    tst     r1, #0x40
    beq     .Lcold_boot
    @ An earlier boot flagged an unrecognised memory configuration.
    ldr     r0, =0x64
    ldr     r1, [r0]
    cmp     r1, #0
    bne     .Lcold_boot
    @ Validity: only the canonical continuation label, word-aligned.
    ldr     r0, =0x40
    ldr     r1, [r0]
    ldr     r2, =xbus_dipir_resume
    cmp     r1, r2
    bne     .Lcold_boot
    tst     r1, #3
    bne     .Lcold_boot
    mov     r12, r1
    @ Validity: the preserved SVC stack must be aligned and inside the DRAM
    @ that the previous boot recorded (0x60) and that the hardware reports.
    mov     r2, sp
    tst     r2, #3
    bne     .Lcold_boot
    ldr     r3, =0x00010000
    cmp     r2, r3
    blo     .Lcold_boot
    ldr     r3, =0x60
    ldr     r3, [r3]
    cmp     r3, r2
    bls     .Lcold_boot
    cmp     r3, #0x00100000
    blo     .Lcold_boot
    cmp     r3, #0x00800000
    bhi     .Lcold_boot
    @ Cross-check the recorded size against MADAM MSYS (the cold path's
    @ decode, using only r0-r3).
    ldr     r0, =0x03300004
    ldr     r0, [r0]
    and     r1, r0, #0x60
    mov     r1, r1, lsr #4
    mov     r2, #1
    mov     r2, r2, lsl r1
    and     r1, r0, #0x18
    mov     r1, r1, lsr #2
    mov     r3, #1
    mov     r3, r3, lsl r1
    add     r2, r2, r3
    mov     r2, r2, lsr #2
    mov     r2, r2, lsl #20
    ldr     r3, =0x60
    ldr     r3, [r3]
    cmp     r3, r2
    bne     .Lcold_boot
    @ Validity: the interrupted context was SVC.  This is recorded explicitly
    @ before the reset (0x48); SPSR is not defined by a reset.
    ldr     r3, =0x48
    ldr     r3, [r3]
    and     r3, r3, #0x1F
    cmp     r3, #0x13
    bne     .Lcold_boot
    @ Consume the one-shot information.
    ldr     r0, =0x40
    mov     r1, #0
    str     r1, [r0]
    mov     r3, #1
    mov     pc, r12

.Lcold_boot:
    @ Never leave stale resume information behind.
    ldr     r0, =0x40
    mov     r1, #0
    str     r1, [r0]
    str     r1, [r0, #4]         @ 0x44 expected return address
    str     r1, [r0, #8]         @ 0x48 interrupted CPSR
    @ Supervisor mode, IRQ and FIQ masked.
    msr     cpsr_c, #0xD3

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

    @ The overlay is gone, so the ROM vectors above are no longer mapped at
    @ zero.  Install an equivalent table in DRAM before anything else can
    @ fault: every entry is "ldr pc, [pc, #0xD8]", with the targets in the
    @ literals at 0xE0..0xFC (outside the boot cells at 0x28..0x40).
    mov     r0, #0
    ldr     r2, =0xE59FF0D8
    ldr     r3, =0xE0
    ldr     r1, =rom_launcher
    str     r1, [r3], #4
    ldr     r1, =early_trap_undef
    str     r1, [r3], #4
    ldr     r1, =early_trap_swi
    str     r1, [r3], #4
    ldr     r1, =early_trap_pabt
    str     r1, [r3], #4
    ldr     r1, =early_trap_dabt
    str     r1, [r3], #4
    ldr     r1, =early_trap_addr
    str     r1, [r3], #4
    ldr     r1, =early_trap_irq
    str     r1, [r3], #4
    ldr     r1, =early_trap_fiq
    str     r1, [r3], #4
1:  str     r2, [r0], #4
    cmp     r0, #0x20
    bne     1b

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
@ void xbus_dipir_reset(void)
@
@ Clear the XBUS DIPIR CURRENT latches through the CLIO reset (soft reset +
@ clear DIPIR), then continue at xbus_dipir_resume.  The reset asserts the ARM
@ reset input; the reset entry recognises the published continuation at 0x40
@ and returns here with r3 = 1.  An emulator that does not model the reset
@ input simply falls through with r3 = 0.
@
@ The reset does not define SPSR, so the interrupted CPSR, the expected return
@ address and the DRAM size are published explicitly in boot cells 0x44/0x48
@ (and 0x60 from the cold boot) and validated on the way back.
@
@ Only SVC context is supported.  r4-r11 are untouched (callee-saved), r0-r3
@ are caller-clobbered.
@
    .global xbus_dipir_reset
    .type xbus_dipir_reset, %function
xbus_dipir_reset:
    push    {lr}
    mov     r3, #0
    ldr     r0, =0x40
    ldr     r1, =xbus_dipir_resume
    str     r1, [r0]
    ldr     r0, =0x44
    str     lr, [r0]               @ expected return address
    mrs     r1, cpsr
    ldr     r0, =0x48
    str     r1, [r0]               @ interrupted CPSR (explicit, not SPSR)
    ldr     r0, =0x03400028
    mov     r1, #0x30              @ soft reset | clear DIPIR
    str     r1, [r0]
1:
    .global xbus_dipir_resume
xbus_dipir_resume:
    ldr     r0, =0x40
    mov     r1, #0
    str     r1, [r0]
    @ Clear the status bits left by the CLIO reset.  Writing 0x20 to CSTAT
    @ clears the write-0-to-clear status bits on the reference CLIO model
    @ (HARDWARE_UNVERIFIED).
    ldr     r0, =0x03400028
    mov     r1, #0x20
    str     r1, [r0]
    cmp     r3, #0
    beq     2f
    pop     {r0}
    @ The restored return address must be the one published before the reset,
    @ word-aligned and inside the executable boot ROM.  A corrupted stack can
    @ therefore not branch anywhere else; a mismatch falls back to the safe
    @ cold boot.
    ldr     r1, =0x44
    ldr     r1, [r1]
    cmp     r0, r1
    bne     .Lcold_boot
    tst     r0, #3
    bne     .Lcold_boot
    ldr     r1, =0x03000000
    cmp     r0, r1
    blo     .Lcold_boot
    ldr     r1, =0x0301F000
    cmp     r0, r1
    bhs     .Lcold_boot
    @ Clear the one-shot context.
    ldr     r1, =0x44
    mov     r2, #0
    str     r2, [r1]
    str     r2, [r1, #4]
    @ Return to the continuation.  A reset is not an exception entry and does
    @ not define SPSR_svc's content, so CPSR is not restored from it here: the
    @ CPU is already in SVC with IRQ/FIQ masked (the XBUS critical-section
    @ state), and xbus_exit() restores the caller's saved CPSR afterwards.
    mov     pc, r0
2:
    pop     {pc}

@
@ Early exception traps (targets of the vector tables installed before C).
@ They record a marker, the fault return address and the interrupted CPSR in
@ fixed cells, then stop.  They never use a stack: at this stage the banked
@ stack of the faulting mode may not be valid.
@
@  0x68 marker (0xE00000NN, NN = vector number)
@  0x6C LR of the faulting mode
@  0x70 SPSR (CPSR of the interrupted code)
@
    .macro  EARLY_TRAP num
    ldr     r12, =0x68
    ldr     r0, =0xE0000000 + \num
    str     r0, [r12]
    str     lr, [r12, #4]
    mrs     r1, spsr
    str     r1, [r12, #8]
1:  b       1b
    .endm

    .global early_trap_undef
early_trap_undef:
    EARLY_TRAP 1
    .global early_trap_swi
early_trap_swi:
    EARLY_TRAP 2
    .global early_trap_pabt
early_trap_pabt:
    EARLY_TRAP 3
    .global early_trap_dabt
early_trap_dabt:
    EARLY_TRAP 4
    .global early_trap_addr
early_trap_addr:
    EARLY_TRAP 5
    .global early_trap_irq
early_trap_irq:
    EARLY_TRAP 6
    .global early_trap_fiq
early_trap_fiq:
    EARLY_TRAP 7
    .ltorg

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
    @ Defined contract for a zero divisor: quotient 0, remainder n.
    @ Without this the repeated-subtraction loop below never terminates.
    cmp     r1, #0
    bne     3f
    cmp     r2, #0
    strne   r0, [r2]
    mov     r0, #0
    mov     pc, lr
3:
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
