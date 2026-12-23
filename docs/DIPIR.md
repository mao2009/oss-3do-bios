# DIPIR service ABI: evidence report

This is an investigation record, not a specification. It separates what was
observed on emulated hardware from what is inferred and from what is still
unknown. Nothing below extends the ABI beyond the evidence.

## 1. Scope and method

The resident blob copied to DRAM `0x200` publishes eleven words: ten ARM
branch entries and one count word. The disc OS on two commercial titles was
booted with this ROM and its loaded image was dumped and disassembled. The
questions were:

1. How does the OS reach the table?
2. Which entries does it actually call, with which arguments and returns?
3. Is entry 0 (the dipir entry) ever called?
4. In which CPU mode and on which stack do services run?
5. What can be implemented safely for entry 0 without inventing an ABI?

## 2. Reproduction

Build and reference hashes:

```
make -j4
# Hashes of the build used for this investigation (round 7, historical;
# not the current HEAD's ROM).  Re-measure for a new build.
md5sum    build/oss-3do-bios.bin   # 1c810368d1a88322b3c8c760aedd80ae
sha256sum build/oss-3do-bios.bin   # f6e3a7f3ba1dbd42d20995e1ab76860d64667359a721071b0a9d24429619fc86
# Round 8 build with the entry-0 diagnostic change of section 12:
sha256sum build/oss-3do-bios.bin   # f709e8eba73c15ff03a0459014aa81b8a458261907f746e7dbaaece6597a149c
```

Runs (5DO 1.27.0, `~/opt/5do/FiveDo.Cli`):

```
# GAME-A (Disc 1), OS 23.10
run "<cue>" --bios build/oss-3do-bios.bin --frames 15000 --nvram-dir /tmp/dipir-e/nvram2 \
    --dump-ram /tmp/dipir-e/ram_full.bin --dump-ram-offset 0 --dump-ram-length 0x48000 \
    --watch-lowmem /tmp/dipir-e/lowmem.log --kprint /tmp/dipir-e/kprint.log

# GAME-B (Disc 1), OS 24.225
run "<cue>" --bios build/oss-3do-bios.bin --frames 15000 --nvram-dir /tmp/dipir-e/nvram_pd \
    --dump-ram /tmp/dipir-e/pd_full.bin --dump-ram-offset 0 --dump-ram-length 0x48000 \
    --kprint /tmp/dipir-e/pd_kprint.log
run "<cue>" ... --dump-ram /tmp/dipir-e/pd_2mb.bin --dump-ram-offset 0 --dump-ram-length 0x200000

# Forced media change, with and without the DIPIR protection option
run "<disc 1 cue>" ... --frames 30000 --swap-at 20000 --swap-disc "<disc 2 cue>" \
    --dump-ram /tmp/dipir-e/swap_2mb.bin --dump-ram-offset 0 --dump-ram-length 0x200000
run "<disc 1 cue>" ... --frames 30000 --opera-dipir --swap-at 20000 --swap-disc "<disc 2 cue>" \
    --dump-ram /tmp/dipir-e/swap2_2mb.bin --dump-ram-offset 0 --dump-ram-length 0x200000

# Writes to the table window only
run "<disc 1 cue>" ... --frames 15000 \
    --watch-lowmem /tmp/dipir-e/watch_table15k.log --watch-start 0x200 --watch-end 0x230

# Instruction trace ending just after the Disc OS version call
trace "<disc 1 cue>" --bios build/oss-3do-bios.bin --frames 56 \
    --ring 500000 --count 500000 --out /tmp/dipir-e/trace_call56.log
```

The 5DO RAM dump stores each 32-bit word in little-endian byte order. It must
be byte-swapped per word before disassembling as big-endian ARM:

```
arm-none-eabi-objdump -D -b binary -m arm -EB --adjust-vma=0 ram.be.bin
```

Titles used: GAME-A (Disc 1) (kernel version 23, revision 10)
and GAME-B (Disc 1) (kernel version 24, revision 225).

## 3. Hardware context: XBUS DIPIR latches

Read-only reference: opera-libretro (`libopera/opera_clio.c`). Our own
`src/hw.h` names the same registers (`XBUS_DIPIR1`/`XBUS_DIPIR2` at CLIO
`0x03400410`/`0x03400414`).

* Each 16-bit field in DIPIR1/DIPIR2 carries a device id (`0x00FF`) plus a
  state bit: `0x8000` = current, `0x4000` = before reset.
* A media access for a device not already latched stores
  `current | device` into the first free latch and raises the DIPIR FIQ.
* A CLIO soft reset with the clear-DIPIR bit rewrites each current field as
  `before-reset | device`. The device id is preserved; CLIO status bit `0x40`
  reports that the reset happened.
* CPU writes to DIPIR1/2 are ignored; media access and reset own the latches.

At boot our ROM logs `dipir1=0x00000000 dipir2=0x00004000`: a before-reset
record for device 0. This mechanism can tell a service *that* a device was
accessed before a reset, but says nothing about what the OS expects entry 0
to do about it.

## 4. The resident table at 0x200

The table is part of the 0x154-byte resident blob (`__resident_start` =
0x200, `__resident_end` = 0x354). Both OS versions leave it byte-identical
to the ROM image. Observed contents:

| Index | Address | Word | Branch target | Resident label |
| --- | --- | --- | --- | --- |
| 0 | `0x200` | `0xEA000009` | `0x22C` | `dipir_entry` |
| 1 | `0x204` | `0xEA00000C` | `0x23C` | `rsa_check` |
| 2 | `0x208` | `0xEA00000D` | `0x244` | `gen_rsa_check` |
| 3 | `0x20C` | `0xEA00000E` | `0x24C` | `query_sysinfo` |
| 4 | `0x210` | `0xEA000021` | `0x29C` | `set_sysinfo` |
| 5 | `0x214` | `0xEA000022` | `0x2A4` | `sector_ecc` |
| 6 | `0x218` | `0x0000000B` | - | entry count (11) |
| 7 | `0x21C` | `0xEA000022` | `0x2AC` | `open_romfile` |
| 8 | `0x220` | `0xEA000023` | `0x2B4` | `read_romfile` |
| 9 | `0x224` | `0xEA000024` | `0x2BC` | `close_romfile` |
| 10 | `0x228` | `0xEA000025` | `0x2C4` | `disc_os_version` |

Index 0 points at the entry stub itself:

```
22c: mov ip,#0x80
230: stm ip,{r0,r1,r2,r3}      @ arguments in 0x80..0x8C
234: str lr,[ip,#16]           @ return address in 0x90
238: ldr pc,[pc,#232]          @ -> rom_dipir_entry (0x03003B10, address specific to that build)
```

Every entry is a plain ARM branch. There is no mode switch, stack switch or
Thumb interworking at the table.

## 5. Accessor contract

Both kernels contain the same accessor, at `0x1BFCC` (OS 23.10) and
`0x1C1E4` (OS 24.225):

```
mov  r2,#0x200
ldr  r1,[r2,#12]     @ table[3]
teq  r1,#0
moveq r1,#3
beq  limit
ldr  r1,[r2,#16]     @ table[4]
teq  r1,#0
moveq r1,#4
beq  limit
ldr  r1,[r2,#20]     @ table[5]
teq  r1,#0
moveq r1,#5
beq  limit
ldr  r1,[r2,#24]     @ table[6]
teq  r1,#0
moveq r1,#6
limit:
cmp  r0,r1
addcc r0,r2,r0,lsl #2   @ return &table[index]
movcs r0,#0            @ NULL
mov  pc,lr
```

Effective contract in the normal case (`table[3..6]` all non-null):

* unsigned `index < table[6]` (11) returns `&table[index]`, else `NULL`;
* index 6 returns the address of the count word itself (a non-callable
  value); indices 7..10 are accepted;
* if an earlier word among 3..6 is null, the limit degrades to that index.
  The accessor uses the count word as both data and bound.

The accessor address never appears as data in the GAME-B 2 MiB
image, and there are exactly two direct `bl` call sites in each kernel, both
listed below.

## 6. Observed callers and services

GAME-B (OS 24.225) addresses; the OS 23.10 layout is analogous
(accessor 0x1BFCC, wrappers 0x1C01C and 0x1C054).

| Index | How reached | Evidence |
| --- | --- | --- |
| 1 RSACheck | direct read of `0x204`, `mov pc,r6` | `0x23D14`; args r0,r1; return truncated to signed byte |
| 3 QueryROMSysInfo | direct read of `0x20C`, call if non-null | `0x24FB8`; -1/-2 mean unsupported |
| 4 SetROMSysInfo | direct read of `0x20C`/`0x210`, call `0x210` | `0x2503C`, `0x25044`; also from FIQ, see below |
| 5 SectorECC | accessor(5), wrapper `0x1C234` | `bl 0x1C1E4` at `0x1C250` |
| 10 Disc OS version | accessor(10), wrapper `0x1C26C` | `bl 0x1C1E4` at `0x1C2B0` |

The wrappers are also installed as function pointers in kernel tables (for
example `0x1C234` at `0x266F0` and `0x26D60`, `0x1C26C` at `0x265F4` and
`0x26C64`), so the accessor is reached indirectly as well, but always with
the same two indices.

### Index 10 return contract (proven)

At the call site the wrapper has `r0 = &table[10]` (the accessor's return),
sets `lr` to the following instruction and jumps through the pointer. The
service returns in `r0`; the wrapper caches it.

* GAME-B cache cell `0x264F4` holds `0x18E1` = (24 << 8) | 225.
* GAME-A cache cell `0x24CB4` holds `0x170A` = (23 << 8) | 10.

Those match the AIF header bytes at `kernel + 0x94/+0x95`, which is exactly
where `rom_disc_os_version` reads. OS 24.225's own fallback when `table[10]`
is null reads the same two header bytes at `0x18094/0x18095`, independently
confirming the expected value. This is the only service whose argument and
return contract is established.

### Index 5

The wrapper preserves the caller's `r0`, calls the accessor, and tail-jumps
to the returned pointer. The resident ECC stub returns 0. The ECC argument
ABI remains unknown; no caller arguments were captured.

## 7. Index 0: what is observed

Static evidence:

* In the full 2 MiB GAME-B image, the only instruction that sets
  a register to the table base `0x200` and then reads from it is the
  accessor at `0x1C1E4`. Every other `#0x200` immediate is unrelated
  (stack adjustment, MADAM/CLIO offsets, comparisons, and so on).
* No PC-relative computation and no literal load produces an address in
  `0x1F0..0x240`.
* There are no other `bl` call sites to the accessor, and the accessor
  address is not stored as data.
* No code reads table entry 0 (`0x200`) directly.

Dynamic evidence (counters are the ROM's own cells, written by the resident
stubs):

| Run | `[0x70]` entry-0 count | `[0x78]` version-service count |
| --- | --- | --- |
| GAME-A, 15000 frames | 0 | 2 |
| GAME-B, 15000 frames | 0 | 1 |
| Forced disc swap at frame 20000, 30000 frames | 0 | 1 |
| Forced disc swap with `--opera-dipir` | 0 | 1 |

The argument scratch cells `0x80..0x90` were also zero at the end of every
run. A write watch over `0x200..0x230` for 15000 frames recorded only the
initial clear and the resident copy in frame 1: the OS never wrote the table.
The resident blob at `0x200..0x354` was byte-identical to the ROM image in all
dumped runs.

Conclusion: in these two OS versions, entry 0 has no caller - not at boot, not
during normal operation, and not on a forced mid-session media change. This
is evidence about these titles and this 15000-frame window, not a claim about
all 3DO software or all OS versions.

## 8. CPU mode and stack observations

ROM addresses below are specific to the build noted above.

Instruction trace at the table entry (GAME-A, OS 23.10):

* Index 10, `0x228`: `cpsr=0x00000093` - SVC mode, IRQ masked, FIQ enabled.
  Caller: `0x1C0A0 mov pc,r0`; return via `0x03003BD8 mov pc,lr` to `0x1C0A4`.
* Index 4, `0x210`: `cpsr=0xA00000D1` - FIQ mode, IRQ and FIQ masked.
  Caller: `0x23CFC mov pc,r3`; return via `0x2A0 mov pc,lr` to `0x23D00`.

So a service can be entered in FIQ, not only SVC, and the entry stub makes no
mode or stack change: services run on the caller's mode and stack. A FIQ can
also preempt an SVC service (FIQ was enabled at the index-10 entry), which
matters for any shared scratch state.

Observed `sp` at index-10 calls (from the write log of `[0x78]`):

| OS | `sp` at call | `lr` |
| --- | --- | --- |
| 23.10 | `0x37F88` | `0x1C0A4` |
| 23.10 | `0x1FF78C` | `0x1C0A4` |
| 24.225 | `0x1FF754` | `0x1C2E0` |

These are OS-managed DRAM stacks, not the ROM's early stack. The OS also runs
User mode elsewhere (trace of a kernel loop at `0x284E8` showed
`cpsr=0x00000010`), but the observed dipir calls are from privileged modes.

The round-7 entry stub stored `r0-r3` and `lr` into fixed cells
`0x80..0x90`. That was not nest-safe: a FIQ entry-0 call during an SVC entry-0
call would overwrite the arguments of the outer call.  Section 12 records the
round-8 fix.

## 9. Proven, inferred, unknown

Proven:

* table address, layout, values, count word and the accessor contract above;
* the accessor is the only path that computes `0x200` as a table base in the
  examined images, and it is called with indices 5 and 10 only;
* indices 1, 3 and 4 are also read directly by the kernel, including from FIQ;
* entry 10 returns `(major << 8) | revision` and the OS caches it;
* entry 0 was not executed in the examined runs, and the OS did not modify
  the resident blob;
* services run in the caller's CPU mode on the caller's stack.

Inferred, not proven:

* the `sp` values at index-10 calls correspond to SVC-mode stacks (the trace
  proves SVC for one call; the others are consistent but not mode-traced);
* the OS treats a null table entry as "absent" and -1/-2 as "unsupported"
  (observed for indices 3 and 4; plausible but not observed for index 0).

Unknown:

* the purpose, arguments, return values and side effects of a real entry-0
  call;
* who would call it, in which mode, with which stack, and whether it returns;
* whether it expects a prior CLIO reset with DIPIR cleared, and whether it is
  supposed to re-enter the disc OS, resume it, or reboot;
* what "preserving OS state" would concretely mean to the caller;
* whether other OS versions or later-loaded overlays use it.

## 10. Proposal: safe partial implementation of entry 0

Do not guess the ABI. The only safe partial implementation is a diagnostic,
read-only, media-change-aware stub that keeps today's return value and never
tears down the OS.

Behaviour:

1. Record `r0-r3`, `lr`, `XBUS_DIPIR1`, `XBUS_DIPIR2`, `XBUS_POLL` and the CD
   status in diagnostics. Do this in a nest-safe way (save/restore the old
   scratch, or use a per-mode slot); the current fixed `0x80..0x90` cells are
   not safe against FIQ preemption.
2. Decode the DIPIR latches (current vs before-reset fields, device ids) and
   the door/disc-present bits. Read only; never write CLIO or DIPIR.
3. If no media change is latched, return `-1` exactly as today.
4. If a media change is latched, record that fact and still return `-1`.
   `-1` is the only return value that is compatible with the current, unknown
   contract and with the OS's "unsupported" convention.
5. Never reset the machine, clear DIPIR, reload the OS, switch mode or stack,
   or write outside the diagnostic cells. Do not touch the `0x40` continuation
   cell: since Round 14 the reset entry reads it for the DIPIR media-access
   warm resume, so a diagnostic must leave it alone.

Sketch (proposal only; no source change in this investigation):

```c
/* Entry 0 stays "not supported"; it only reports what it can see. */
int32_t rom_dipir_entry(uint32_t a0, uint32_t a1, uint32_t a2, uint32_t a3)
{
    uint32_t dipir1 = REG32(XBUS_DIPIR1);
    uint32_t dipir2 = REG32(XBUS_DIPIR2);
    uint32_t poll   = REG32(XBUS_POLL);

    diag_record_nest_safe(a0, a1, a2, a3, dipir1, dipir2, poll);

    if (media_change_latched(dipir1, dipir2))
        diag_mark_media_change();   /* no state is changed */
    return -1;
}
```

Constraints on any future implementation:

* stay a leaf or bounded-stack AAPCS function; preserve `r4-r11`;
* no `msr cpsr`, no SWI, no assumption of SVC;
* be reentrant with respect to FIQ;
* do not extend the resident blob past `0x354` without evidence that the OS
  does not use that memory.

What would unlock more: capturing a real entry-0 call on hardware or another
OS, with its registers, mode, stack, return address and the caller's
disassembly. Until then, the table entry should remain a documented stub.

## 11. Open questions

* Does any 3DO OS ever call entry 0? A multi-disc title at its "insert disc"
  prompt would be the natural test, but forcing a swap mid-read did not reach
  that path.
* Is the entry-0 service expected to perform the CLIO reset with DIPIR clear,
  or to consume the latches left by someone else?
* Is the return value checked at all, or is the call expected not to return?
* Why does the accessor accept index 6 (the count word) as a service?

## 12. CR8-05/06: scratch cells and diagnostics (round 8)

### Is the old scratch safe?

The round-7 entry stub wrote `r0-r3` and `lr` to `0x80..0x90`, and the
resident stubs incremented counters at `0x70` and `0x78`.

Not safe against FIQ nesting.  The trace in section 8 shows the version
service entered in SVC with FIQ enabled, and the SetROMSysInfo service
entered in FIQ.  FIQ can therefore preempt an SVC dipir call; a nested entry-0
call would overwrite the outer call's saved arguments, and the `0x70`/`0x78`
increments are non-atomic read-modify-write pairs.

No evidence of disc OS use was found, but it is not proven for every OS:

* 5DO 1.27.0, 4000 frames, OS 24.225 (Psychic Detective Disc 1) and OS 23.10
  (D no Shokutaku Disc 1), write watch over `0x60..0x400`: after the ROM's own
  frame-1 copy there were no disc OS writes.  The only later writes were the
  ROM's own counters.
* 2 MiB RAM dumps at frame 4000: `0x70` and `0x80..0x93` are zero, and
  `0x378..0x400` is zero; `0x354..0x378` contains only the ROM's own resident
  blob (the new literal pool and diagnostic words).
* Static scan of the extracted `System` files (kernel, folios, tasks, shell,
  drivers): no PC-relative literal load of a value below `0x1000`, and no
  `mov` of `0x70`, `0x78` or `0x80..0x93` that is then used as a base
  address.  This does not prove that no code ever reads those cells.

So the cells are unsafe for FIQ reasons even though no OS writer appeared in
the examined runs.

### Change

`src/resident.S` and `src/main.c`:

* `r0-r3` stay in registers and are taken as C parameters; the stub no longer
  spills arguments.  Only `lr` is recorded, in `dipir_diag`.
* `dipir_diag` lives in the resident blob declared by the `ROM_DIPIR` RomTag
  record, with three words per mode group: `+0` return address, `+4` entry
  count, `+8` version-service count.  Group 0 is every mode except FIQ, group
  1 is FIQ's own bank.  This is justified by ARM exception masking: FIQ is
  the only preemptor seen at a dipir call (the SVC call had IRQ masked), and
  FIQ masks FIQ, so the two groups cannot nest inside each other.  A
  User/System-mode call with IRQ enabled could in principle be preempted by
  an IRQ-mode call and share group 0; no such call was observed.
* Logging happens only outside FIQ and only with IRQ masked (true at every
  observed dipir call).  The FIQ path records without logging, so a nested FIQ
  cannot interleave with an outer log write.
* `0x70`, `0x78` and `0x80..0x90` are no longer written.

The resident blob now ends at `0x378` (was `0x354`).  Evidence for the
extension is the write watch and RAM dump above, plus the fact that the
resident size is declared in the RomTag table and the OS left the blob
byte-identical in the earlier 15000-frame runs (section 7).  Residual risk:
an OS version or later overlay outside the examined window could still use
`0x354..0x378`; the declared RomTag size is the only contract against that.

### CR8-05: `tools/bios_inspect.py` entry point

`effective_entry()` returns `0` when `vectors[0]` has no decoded target.
Address 0 is a real ARM address (the reset vector), so `0` is ambiguous: it
can be a genuine entry point.  The tool should return an explicit unknown
(JSON `null`, rendered as "unknown") and keep `0` as a real value when it is
one.  Relatedly, the ELF input reports `e_entry` (`0x03000000` here) while the
ROM input follows `vector[0]` to `0x03004be4`; the entry source is displayed
but the two paths disagree about what "entry point" means.  `tools/` is owned
by another task in this round, so this is reported, not edited.

## 13. Round 16: runtime entry 0 and warm reset

No new caller evidence appeared, so the entry-0 ABI is still not invented.
What changed is what the stub can safely report and what was fixed around it:

* Entry 0 now decodes both DIPIR registers through `dipir_decode()`
  (`src/dipir.c`) and logs, outside FIQ only, the CURRENT and BEFORE_RESET
  field counts in addition to the arguments, return address and POLL word.
  It still returns `-1` and never writes CLIO, DIPIR or the `0x40` cell.
  The latch decode is host-tested by `tests/host/test_dipir.c`.
* The XBUS media acknowledgement now tolerates a re-latched CURRENT field.
  The acknowledgement after the first CLIO reset is itself a POLL write and
  can latch media access again while the drive asserts it; a bounded second
  reset clears it, followed by a final reset without another
  acknowledgement. The host test `test_media_ack_relatch_is_cleared()` fails
  against the previous single-reset code and passes now.
* A general warm reset can resume a non-SVC interrupted context (section 3
  of `docs/BOOT.md`). SVC stays continuation-only because the emulator's
  reset stores the interrupted PC in `R14_svc`, destroying that context's
  LR. This is the remaining blocker for a game-driven warm reset, not an ABI
  guess: without a caller-visible way to resume SVC, runtime disc re-entry
  still cannot be claimed.

Still unknown and unchanged: who calls entry 0, with which arguments and
stack, whether it returns, and what it should do about the latches.

## 14. References

* `src/resident.S` - table and stubs.
* `src/main.c` - `rom_dipir_entry`, `rom_disc_os_version`.
* `src/hw.h` - `XBUS_DIPIR1`/`XBUS_DIPIR2` register names.
* `docs/BOOT.md` sections 7 and 9 - table description and inventory.
* opera-libretro `libopera/opera_clio.c`, `libopera/opera_3do.c`,
  `libopera/opera_xbus.c` - read-only hardware reference for DIPIR latches
  and reset semantics.
