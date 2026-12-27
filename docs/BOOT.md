# Boot ROM design and contract

This document describes what `oss-3do-bios` implements. It is written from
public 3DO hardware documentation and black-box observation; see
`PROVENANCE.md`.

## 1. Reset and memory

The ARM60 (ARMv3, big endian) resets at address 0 with the boot ROM aliased
over low memory. The reset word jumps to the permanent ROM mapping at
`0x03000000` before anything else, then:

1. writes zero to DRAM scratch `0x3C`, which releases the ROM overlay,
2. checks the one-shot DIPIR warm-resume contract (sentinel `0x34`, CSTAT
   `0x40`, continuation at `0x40` inside the ROM mapping, SVC context). A
   match returns to the interrupted context instead of continuing the cold
   path; see section 3,
3. enters SVC mode with IRQ/FIQ masked (cold path only),
4. decodes DRAM size from MADAM `MSYS` (`0x03300004`):
   `((1 << ((v >> 4) & 6)) >> 2) + ((1 << ((v >> 2) & 6)) >> 2)` MiB,
5. clears DRAM `[0, 0x10000)`,
6. installs banked stacks (FIQ/IRQ/ABT/UND below the top, SVC at the top),
7. copies the resident dipir blob to `0x200`,
8. publishes the boot cells.

| Address | Meaning |
| --- | --- |
| `0x28` | kernel AIF address (placeholder `0x0301F000` until handoff) |
| `0x2C` | RomTag table pointer (`0x03001000`) |
| `0x30` | warm reset entry |
| `0x34` | sentinel `0xB00710AD` |
| `0x38` | timing family (0 NTSC, 1 PAL) |
| `0x3C` | overlay release scratch |
| `0x40` | pending resident reset continuation (one-shot) |
| `0x44` | expected return address for the pending resume (one-shot) |
| `0x48` | interrupted CPSR saved before the CLIO reset (one-shot) |
| `0x60` | decoded DRAM size (private) |
| `0x64` | memory configuration not recognised (non-zero means invalid) |
| `0x68` | early exception marker (`0xE00000NN`) |
| `0x6C` | early exception return address |
| `0x70` | early exception SPSR |
| `0xE0` | early vector table targets (8 words) |
| `0x100` | `BootData` for the kernel: version, label pointer, permissions |
| `0x120` | resident 132-byte volume label copy |
| `0x200` | dipir service table |
| `0x3000` | boot log (ASCII, debug) |

## 2. Display and splash

The startup VDL is at `DRAM_size + 0xB0000` and the framebuffer at
`DRAM_size + 0xC0000`, 320x240 in 16 bpp paired-line (LRFORM) order. Pixel
`(x,y)` is the halfword at `(y>>1)*640 + x*2 + (y&1)`; two vertically adjacent
pixels share one 32-bit word so all drawing uses word stores (the ARM60 has
no halfword transfers). Video DMA is enabled in the documented safe scanline
window (`10 <= VCNT < 13`), `VSCTXEN` first and `CLUTXEN` on the next field.

The splash is drawn before CD boot. The ROM starts an explicit ~1 s logo
window at the start of drawing the splash, counted as 60 VCNT wraps on NTSC
and 50 on PAL (`BOOT_TIMING`, selected at boot). The logo rectangle is
blanked when that window elapses, independent of CD/boot readiness. Before
handoff the ROM waits for both boot readiness and the logo window, then
blanks the logo rectangle and transfers control. A bounded guard prevents a
hang if VCNT does not advance. On a terminal boot failure the ROM halts
without an extra blanking step, so the logo may remain visible if it halted
before the ~1s window elapsed (existing behaviour preserved).

## 3. CD-ROM transport (XBUS/MEI)

MEI unit 0 is selected through the CLIO XBUS window at `0x03400400`.
Commands are seven bytes written to `0x580`; replies are read from `0x580`
and sector data from `0x5C0`.

The ROM commands the drive with `0x82` (status), `0x02` (spin up), `0x8B`
(disc info), `0x8D` (session info), `0x8C` (TOC) and `0x10` (read block).
For READ, bytes 1..3 are the start MSF and bytes 4..6 are a 24-bit
big-endian sector count: one sector is `00 00 01`, not `01 00 00`.  The
`XbusCommand` builders in `xbus.h` name each field so a byte position cannot
drift silently.

Command bytes are written as 32-bit stores (one byte per store).  Status and
data FIFO reads are 32-bit loads, and each access consumes exactly one FIFO
byte on every verified model (reference behaviour, 5DO, RePlay3DO).  No data
value is inspected to infer the FIFO width, and the XBUS DMA path is not
used.

Replies are framed by their protocol length (`mei_reply.c`), not by the
number of CPU accesses.  An empty status FIFO between bytes is a delayed
reply, not the end of it: each expected byte is waited for with a bounded
timeout.  A reply that times out, is short, is longer than expected, or does
not start with its opcode is reported as an error.  Excess bytes are drained
(bounded) so the next command starts in sync.

`POLL_DATA_VALID` is level-based and stays asserted after the sector has
been consumed, so it is not used to detect an over-transfer; once data is
announced the drive supplies exactly one 2048-byte sector, followed by the
status reply.

### Transfer format contract

The MEI data stream is 2048 bytes of cooked user data: the ISO volume label
sits at offset 40 and there is no sync pattern, sector header, EDC or ECC.
Raw-sector interpretation therefore exists only behind an explicit format
switch, and nothing selects it: there is no evidence that the READ command
returns raw data.  In cooked format the driver never interprets data bytes as
a header, so user data that happens to start with a sync-like pattern is not
rejected.  Short data phases and equal-length zero fill cannot be detected
while `POLL_DATA_VALID` is level-held; the driver guarantees framing, not
content.  After an abandoned transfer a strict read has no way to prove the
stream alignment for cooked data, so it is refused and the bounded recovery
budget decides when the path is declared failed.  No transfer is retried
forever or completed with zero fill; a short data phase cannot be detected, so
the driver does not claim content correctness.

### Content-integrity limits (R17-04 / CR16-06)

These are distinct properties and only the first two are provided:

| Property | Status |
| --- | --- |
| Transfer framing (opcode, status position, error bit, bounded idle window) | guaranteed by the driver and host-tested |
| Status-reply byte count / framing | guaranteed: the expected status reply is consumed by protocol length, and an extra status byte is an over-response (FAIL) |
| Data-phase byte count | **not guaranteed**: the driver issues 2048 FIFO reads, but with level-held `POLL_DATA_VALID` it cannot prove the drive supplied 2048 real bytes. A short phase filled to length is indistinguishable (see row below) |
| Data content integrity | **not guaranteed**: the cooked stream carries no checksum |
| EDC/ECC verification | **unavailable**: the MEI READ stream is cooked user data (no sync, header, EDC or ECC) |
| Emulator POLL model | 5DO level-holds `POLL_DATA_VALID` after consumption; RePlay3DO has a different READ/FIFO behaviour (see `REPLAY3DO-HANDOFF.md`). A model difference is not a driver guarantee. |
| Real protocol guarantee range | the MEI reply gives framing, length and a status byte; there is no transfer id and no content checksum, so a short data phase filled to length, or an equal-length zero fill, is indistinguishable at this layer |

A strict read after an abandoned transfer can only prove alignment when the stream carries an address header (raw mode); for cooked data it refuses instead of guessing.  The driver therefore never zero-fills and never claims content correctness.  Whether this residual content-integrity limit is acceptable for the product is an Owner decision and is **not yet given**; it is recorded here as a known constraint, not as a fix.

### Transfer state model

The data path has one explicit state (`src/xbus.c`): `IDLE`,
`COMMAND_PENDING`, `DATA_PENDING`, `TRANSFER_ACTIVE`, `CANCELLING`,
`DRAINING`, `RECOVERING`, `RESET_REQUIRED`, `SCRUB_REQUIRED` and `FAILED`.
Only `IDLE` permits a normal command or read. A command is refused (no MMIO
write at all) in any other state, because its reply shares the status FIFO
with an unfinished sector transfer.

A transfer is complete only when the whole sector arrived, its status reply
was consumed with the right opcode, the drive reported no error, no extra
status byte followed in a bounded idle window, and the sector does not
contradict the requested address. The staged sector is copied to the caller
only then, so a failed read leaves the destination untouched.

### Media access, DIPIR and warm resume

Acknowledging media access (`POLL_MEDIA_ACCESS`) can latch the CLIO DIPIR
CURRENT bit for the selected unit; while it is set, CLIO aborts FIFO accesses
to that unit (the first command byte raises a data abort).  Every
acknowledgement path (attach and recovery) therefore clears the latch with
the CLIO reset (`CSTAT = 0x30`: soft reset | clear DIPIR), re-selects MEI
unit 0 and re-establishes FIFO framing afterwards.

The CLIO reset asserts the ARM reset input but keeps DRAM and the interrupted
context.  `xbus_dipir_reset()` publishes its continuation at boot cell `0x40`,
the expected return address at `0x44` and the interrupted CPSR at `0x48`
(a reset does not define `SPSR`, so nothing is inferred from it), then writes
`CSTAT = 0x30`.  The reset entry resumes only when all of the following hold:

* boot cell `0x34` holds `0xB00710AD` and the CSTAT DIPIR reset reason bit
  (`0x40`) is set;
* the memory configuration was recognised (`0x64` is zero);
* the continuation is exactly the canonical `xbus_dipir_resume` label and is
  word-aligned;
* the preserved SVC stack pointer is word-aligned, at least `0x10000`, below
  the DRAM size recorded at `0x60`, that size is 1-8 MiB and it matches the
  size decoded from MADAM MSYS;
* the saved CPSR at `0x48` describes a supervisor context.

Anything else takes the cold path, which clears `0x40`/`0x44`/`0x48`.  On the
resume path `xbus_dipir_resume` pops the return address, requires it to equal
`0x44`, be word-aligned and lie inside the executable boot ROM, clears the
one-shot cells, writes `CSTAT = 0x20` (the write-0-to-clear status bits on the
reference model; `HARDWARE_UNVERIFIED`) and branches with `mov pc, r0`.  CPSR
is not restored from `SPSR_svc`: the CPU is already in SVC with IRQ/FIQ
masked (the XBUS critical-section state), and `xbus_exit()` restores the
caller's saved CPSR afterwards.  DRAM is never cleared on this path.  The
survival of registers, stack contents and the boot cells across the reset is
emulator-modeled behaviour, not an ARM architectural guarantee, and remains
`HARDWARE_UNVERIFIED`.  The warm-resume assembly is covered by emulator boot
and by `tools/test_warm_resume_source.py` (a source-contract test: every
rejection condition must still branch to the cold path, and the one-shot
cells must still be consumed only after validation).  It is not covered by an
executable host test, because the host harness has no ARM core or MMIO.  The
warm path touches only r0-r3, so r4-r11 of the interrupted context are
preserved.

#### CLIO configuration across a DIPIR reset (R17-01)

The CLIO reset above is a soft reset with the DIPIR-clear bit, not a power-on
reset.  On the reference CLIO model (opera-libretro `opera_clio.c`,
`opera_3do_dipir_reset`) it resets the ARM core and the XBUS controller and
converts each DIPIR latch record; the CLIO configuration registers
(`ADBIO` at `0x84`, the timers and `TIM_SLACK` at `0x220`) are not cleared
(`opera_clio_soft_reset(1)` touches only the DIPIR latches; the full
`opera_clio_reset()` is the power-on path).  Re-applying `ADBIO`/`TIM_SLACK`
after every recovery is therefore not required by the available evidence,
and doing it from the XBUS driver would overwrite the disc OS's own
configuration after handoff.  `boot_main` still re-applies them after
`xbus_attach()` as a cheap defence, and restores its saved values before
handoff.  Real hardware is `HARDWARE_UNVERIFIED`: if a CLIO reset there also
cleared these registers, the boot-time re-application covers attach but not a
later recovery, so this stays a recorded residual risk rather than a claimed
fix.

### Reset and abandoned transfers

`POLL_RESET` clears both FIFOs, but it does not stop the drive and there is
no completion flag or transfer ID in the protocol (checked against the
documented register set; no such field is assumed). A quiet FIFO window is
therefore evidence, not proof. After an abandoned transfer the driver
resets the FIFOs, requires both FIFOs to stay quiet for an idle window, and
then leaves the state at `SCRUB_REQUIRED` rather than pretending the path is
clean. The next sector read runs in strict mode: the mode-1 sector header
(12-byte sync, MSF at offset 12..14) must identify the requested block before
anything is committed. A stream shifted by stale bytes fails that test even
when its byte count and status happen to line up. If the proof fails, the
read is refused and a bounded recovery budget ends in `FAILED`; once the
budget is exhausted, no device reset or command is issued until an explicit
device reset succeeds.  In the production boot path `FAILED` is terminal: the
boot flow stops with a diagnostic (the disc OS owns recovery after handoff),
and `xbus_reset()` is only used by the host tests.

`xbus_attach()` never forces `IDLE` and never clears that budget: a
re-attach (for example after a disc change) goes through the same recovery
path as any other fault.

## 4. Disc discovery and OS selection

1. Poll drive status until door closed, disc present and no error; spin up
   if needed.
2. Check disc shape (`DiscId`, first track 1, no multisession, track 1 is
   digital data without audio preemphasis or four-channel flags).
3. Derive the first physical frame from track 1's TOC MSF
   (`minute*4500 + second*75 + frame`); it must not lie beyond the disc end
   reported by the disc information reply.
4. Probe for a valid volume label at `first + 0`, `+225`, `+33011`.  Each
   probe is bounds-checked against the disc end before reading.
5. Read the RomTag table from the next sector (32-byte entries, zero
   subsystem terminates).
6. Select the disc OS (`subsystem 0x0F`, type `0x07`), modern misc
   (`0x10`, or old misc `0x0F`), optional splash (`0x14`) and permissions
   (`0x17`).

Tag offsets are sectors relative to the RomTag block.

## 5. Component loading

Each component is read into staging at `0xA0000` with sector-rounded reads,
then parsed as an 8-byte prelude followed by word-aligned records:

```
u32 destination, u32 byte_size, byte payload[byte_size]
... more records ...
u32 zero_destination
```

Every header, payload and the terminator must fit inside the declared
component length. Destinations must be word aligned, inside
`[0x10000, DRAM_top)`, must not overlap staging or an earlier component, and
at most eight components are retained. Gaps between components are cleared
in ascending address order before handoff.

The first record of the OS list is the kernel. Its 3DO header follows the
128-byte AIF header; the major version at AIF `+0x94` selects the handoff
ABI.

## 6. Kernel handoff

| Kernel major version | `r6` | `r7` | `r8` |
| --- | --- | --- | --- |
| < 24 | `0x100` | pointer to the resident label | misc component address |
| >= 24 | `0x101` | pointer to `BootData` | misc component address |

Before the jump the ROM publishes the kernel at `[0x28]`, clears CLIO
interrupt enables and pending bits, restores the saved timer slack and
ADBIO (`saved | 0x40`), sets the SVC stack to `DRAM_top - 16`, and jumps to
the start of the kernel AIF image.

## 7. Dipir services at 0x200

The 11-word table is part of the resident blob:

| Offset | Service | Current behaviour |
| --- | --- | --- |
| `+00` | dipir entry | returns -1 (runtime disc re-entry not implemented) |
| `+04` | RSACheck | 1 (no signature verification; not authentication) |
| `+08` | GenRSACheck | 1 (no signature verification; not authentication) |
| `+0C` | QueryROMSysInfo | timing queries `0x10001`, `0x20004`; else -2 |
| `+10` | SetROMSysInfo | -2 |
| `+14` | SectorECC | 0 |
| `+18` | entry count | 11 |
| `+1C` | OpenRomFile | NULL |
| `+20` | ReadRomFile | 0 |
| `+24` | CloseRomFile | 0 |
| `+28` | Disc OS version | `(major << 8) | revision` from the kernel header |

The RSA services are deliberate stubs: they always report success and
perform no signature check. The boot ROM therefore provides no
authentication of disc content; do not describe it as a secure or
verified boot. ROM-file services return NULL/0, ECC returns 0,
SetROMSysInfo returns -2, and runtime disc re-entry returns -1.

## 8. RomTag table at 0x03001000

Two records are published, matching the documented boot ROM contract:

| Subsystem | Type | Offset (relative) | Size | Extra |
| --- | --- | --- | --- | --- |
| `0x10` | `0x20` (ROM_DIPIR) | resident blob | resident size | DRAM destination `0x200` |
| `0x10` | `0x31` (ROM_KERNEL_CD) | `0x1E000` (`0x1F000` absolute) | `0x100` | placeholder header |

A zero subsystem terminates the table.

## 9. Dipir service inventory

| Service | State | Classification |
| --- | --- | --- |
| `+00` dipir entry | returns -1; runtime disc re-entry not implemented | REQUIRED_UNIMPLEMENTED |
| `+04` RSACheck | returns 1, no verification | INTENTIONAL_POLICY (O-02) |
| `+08` GenRSACheck | returns 1, no verification | INTENTIONAL_POLICY (O-02) |
| `+0C` QueryROMSysInfo | field frequency and display support; other tags -2 | COMPATIBILITY_STUB |
| `+10` SetROMSysInfo | -2 | COMPATIBILITY_STUB (reference also -2) |
| `+14` SectorECC | returns 0; the ECC ABI is not established | SPECIFICATION_UNKNOWN |
| `+18` entry count | literal 11 | IMPLEMENTED |
| `+1C` OpenRomFile | NULL | COMPATIBILITY_STUB |
| `+20` ReadRomFile | 0 | COMPATIBILITY_STUB |
| `+24` CloseRomFile | 0 | COMPATIBILITY_STUB |
| `+28` Disc OS version | reads the kernel header | IMPLEMENTED |

The boot ROM does **not** authenticate disc content. RSA stubs are a policy
choice, not evidence of secure boot.

## 10. Known gaps

* The disc OS starts but crashes during early folio startup on 5DO; see
  `STATUS.md`.
* Runtime disc re-entry is not implemented.
* General warm reset is not implemented.  The DIPIR media-access resume is
  implemented for XBUS media-access acknowledgements; a pending disc swap
  still does not continue the running game.
* Old-misc resident replacement at `0xC000` is not implemented.
* Splash artwork from the disc is not displayed (the OSS logo is used).
* A CLIO-DIPIR reset with a published continuation at `0x40` resumes that
  continuation (see the media-access section); any other warm reset has no
  continuation and takes the cold path.  A pending disc swap does not continue
  the running game.
* Old-misc discs are not supported (the 0xC000 resident replacement is
  absent).

## 11. BiosDevKit validation gate

`make test-biosdevkit` runs the 3DO profile of BiosDevKit (structural
ROM/ELF validation, not emulation or hardware compatibility):

```sh
biosdevkit validate-3do --rom build/oss-3do-bios.bin \
    --elf build/oss-3do-bios.elf --json
```

The gate lives in `tools/biosdevkit_gate.py`; its mock-validator tests live in
`tools/test_biosdevkit_gate.py` and run as `make test-biosdevkit-gate` (part
of `make test`).

### Pin and provenance

The pin is `1dacf1af85e782e0456934d6ba350e195eb39b9d`
(`mao2009/3do-platform` merged with `main`) and version `0.1.0`. A binary
digest depends on OS, toolchain and Cargo features, so it is not assumed to
be universal: an environment that wants to pin its own build sets
`BIOSDEVKIT_BINARY_SHA256`, otherwise the digest that ran is recorded. A
constant in the gate is not proof that the installed validator is that
build, so the gate checks the artifact it actually runs:

* the binary's version (and its SHA-256 when the environment pins one);
* `biosdevkit --version` reports the pinned version (a `-dirty` suffix
  fails);
* when a source checkout is selected, its `HEAD` is the pin and its worktree
  is clean. If the repository's main checkout has moved, another worktree
  checked out at the pin is accepted and reported; with no checkout at the
  pin the gate fails.

Any mismatch fails. There is no silent fallback.

### Binary precedence

1. `--biosdevkit PATH`
2. `$BIOSDEVKIT`
3. `$HOME/src/BiosDevKit/target/release/biosdevkit` (the gate's default)

An explicitly selected binary (option or environment) that is missing, not
a regular file, not executable, or the wrong version fails. Only the
default path may be absent, and only optional mode turns that into SKIP.

### Modes

| Mode | Tool absent | Use |
| --- | --- | --- |
| `optional` | SKIP, exit 0 | a developer explicitly asking to skip |
| `required` (default) | FAIL | `make test`, CI, release |
| `strict` | FAIL | required plus a verified source checkout |

SKIP is never counted as PASS. When `CI`, `GITHUB_ACTIONS`, `GITLAB_CI`,
`BUILDKITE` or `JENKINS_URL` is set, optional mode is upgraded to required.

```sh
make test-biosdevkit                         # required
make test-biosdevkit BIOSDEVKIT_MODE=optional  # explicit local skip
make test-biosdevkit-strict                  # source checkout required
```

`BIOSDEVKIT_SOURCE` selects the source checkout (default in strict mode:
`$HOME/src/BiosDevKit`). `BIOSDEVKIT_TIMEOUT` overrides the 60 second limit.

### JSON report policy

The report is parsed strictly: only a JSON object is accepted; duplicate
keys, `NaN`/`Infinity`, invalid UTF-8, invalid JSON, an empty report, more
than 4 MiB, or nesting deeper than 32 levels fail with a diagnostic instead
of an exception. When the validator emits `schema_version` it must be a
supported version, and a `tool` object must agree with the pin.

A report passes only when all of the following hold:

* `platform` is `3do`, `status` is `pass`, and the validator exited zero;
* `summary` has non-negative integer `pass`/`fail`/`warn`/`skip` counts (not
  booleans) that match the `checks` array, the counts add up, and there are
  no unknown count keys;
* no check has status `fail` or `skip` (a skipped check is not a pass);
* every required ROM check is present (and every ELF/cross check when an ELF
  is passed), with no unknown check status or duplicate id;
* the `rom.sha256` and `rom.size` check details match the ROM bytes, as do
  any top-level `rom_sha256`/`artifacts.rom` identity fields;
* `status: fail`, `summary.fail >= 1`, a non-zero exit, or a zero exit with
a failing status all fail the gate.

The pinned validator does not yet emit an ELF digest. When an `elf.sha256`
check (or `artifacts.elf.sha256`) appears, the gate binds it to the ELF it
passed; until then the ELF is covered by the required ELF and cross checks.

### WARN policy

A warning is tolerated only when it is approved and documented. An approval
is a `WarnApproval` record: check ID, exact warning detail, reason, validator
version, and the ROM digest (scope) it applies to. A warning with the same ID
but a different detail fails. No warning is currently approved for the
pinned image. `--allow-warn CHECK_ID=EXACT_DETAIL` exists for local runs
only; it is refused in CI and in strict mode, so a bare command-line switch
can never accept an arbitrary warning in the formal gate.

### Resource limits

The validator runs with a deadline and streaming output caps (4 MiB stdout,
1 MiB stderr by default; `--timeout`, `--max-stdout`, `--max-stderr`,
`--max-json`). The timeout must be finite, positive and at most one hour:
NaN or infinity is rejected instead of removing the bound. Exceeding a cap or
the deadline kills the whole process group, so a hung child cannot keep the
gate alive. Inputs are bounded before they are read: the ROM must be exactly
1 MiB, the ELF at most 16 MiB, and only regular files are accepted (a FIFO
or device is rejected without opening it). The gate validates a private copy
of the exact bytes it hashed, so a file replaced mid-run cannot be validated
with one identity and reported with another. An `OSError` (unreadable
or unexecutable binary), invalid UTF-8, and a truncated stream are reported
as failures with diagnostics, never as tracebacks.

### Reset vectors

The ROM starts with an eight-entry exception table (`ldr pc, [pc, #0x18]`
with targets at `0x20..0x3C`): reset jumps to `rom_launcher`, and undefined
instruction, SWI, prefetch abort, data abort, address exception, IRQ and FIQ
stop in recorded traps. Once the low-memory overlay is released, `start.S`
installs an equivalent table in DRAM (`ldr pc, [pc, #0xD8]`, targets at
`0xE0..0xFC`) before anything else can fault. The traps record a marker,
the return address and the interrupted CPSR at `0x68`, `0x6C` and `0x70`
without using a stack, then halt. Later, `install_vectors()` replaces the
DRAM table with the resident `vec_*` handlers.

The validator now reports no `rom.vector_table` warning for this image
(29 pass, 0 fail, 0 warn).
