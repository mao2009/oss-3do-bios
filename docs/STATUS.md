# Status and checkpoint

Date: 2026-12-23 (round 16). ROM SHA-256:
`11967567aafee3b7178ee1b9e10cd69cb9fca9adbb5f2dcdf089e6bcc0060da3`
(35,696 bytes used of 1 MiB), built with the ARM toolchain from Ubuntu 24.04
(GCC 13.2.1, binutils 2.42).

The ROM is reproducible with one toolchain, not across toolchains: a newer
GCC/binutils produces a different (still valid) image, so this digest
identifies the pinned build environment, not "the" ROM. The ELF program
headers are now explicit (`PHDRS` in `ld/rom.ld`) so the segment layout does
not depend on the linker's default section-to-segment heuristics.

## Verified

| Check | Evidence |
| --- | --- |
| ROM builds and is exactly 1 MiB | `make`; `build/oss-3do-bios.bin` |
| No ARMv4+ instructions | `tools/check_isa.py` on the disassembly |
| ROM structure | `tools/check_rom.py` (reset entry, RomTag records, dipir range) |
| Host unit tests | `make test` (disc label and RomTag parsers) |
| CD commands, label, RomTag parse | boot log on 5DO and RePlay3DO |
| OS + misc component load and relocation | boot log: records `0x14000`, `0x18000`, `0x28000`, `0x38000` |
| Kernel handoff | boot log `handoff`; disc OS prints `Sherry`, `Operator`, `FileSystem` |
| Disc OS boots to the shell | 5DO: `operamath`, `graphics`, `audio`, `lmadm`, `eventbroker`, `Press STOP to quit` |
| Commercial game starts | 5DO: GAME-A-DISC-01 reaches its opening scene (round 5: title screen and intro video; round 6 re-checked the opening scene at 15,000 frames with the final ROM) |
| Input reaches the game | Round 5 only (5DO: START pauses the movie, A advances it). Not re-verified in round 6 |
| Ten minutes of continuous play | Round 5 only (5DO: 36,000 frames with scripted A presses; the game requested Disc 2). Not re-verified in round 6 |
| Audio output | 5DO: 83 s stereo 44.1 kHz WAV, 89% non-zero samples, peak 29951 (correctness not verified) |
| Splash logo | 5DO screenshot, centred; see `SPLASH.md` |

## Round 2 root cause (folio fault)

The disc OS faulted during early folio startup. The boot ROM's
`QueryROMSysInfo` dipir service was implemented as a C function. The disc OS
calls dipir services from a tightly bounded context, and the C prologue and
spilling corrupted the caller state; the OS then dispatched a folio vector
that resolved into VRAM and raised an illegal instruction.

Replacing the service with a stackless leaf ARM routine in the resident blob
(`src/resident.S`) removed the fault: the disc OS now boots fully and launches
the game on 5DO.

## Not verified / blocked

* Menu navigation, save/load and audio correctness are not yet verified.
* Disc 2 swap was not exercised (the game asks for Disc 2 at the end of the
  ten-minute run).
* RePlay3DO now passes the XBUS discovery (its controller poll no longer
  reports the drive-only POLRE bit) and the disc OS starts, but it stalls in
  the Operator startup; the remaining gap is XBUS interrupt/completion
  modelling. Tracked in RePlay3DO PR #3.
* No real hardware test: `HARDWARE_UNVERIFIED`.

## Round 3

| Item | Result |
| --- | --- |
| XBUS FIFO width | decided from the FIFO fill level after 512 word reads, never from data values |
| XBUS replies | drained by protocol length, residue drained, incomplete replies reported as errors |
| RomTag parser | exact-capacity terminator accepted; overflow and missing terminator rejected; boundary tests |
| Build | `make test` works from a clean tree; `-MMD -MP` header dependencies |
| Privacy | current files use `GAME-A` identifiers and no personal paths; `tools/privacy_check.py` in `make test` |
| RePlay3DO | after fixing missing MEI commands (0x02/0x85/0x09, unknown-command error reply) the disc OS now boots through eventbroker; next blocker is multi-sector CD data consistency (the OS's volume metadata is repaired, not shell/game startup) |
| Disc swap | 5DO swapped to Disc 2 at frame 33500; the game stayed at the insert-disc prompt, consistent with the still-unimplemented dipir runtime re-entry |

## Round 4

| Item | Result |
| --- | --- |
| R-08 spin-up | command result checked, re-polled, explicit error/door/no-disc states, bounded retries |
| R-09 MSF/TOC | track number, MSF ranges, disc end MSF and reply lengths validated |
| R-10 label/RomTag base | RomTag block is the validated label block + 1 (track start kept separate) |
| R-11 build | toolchain from PATH by default (`TOOLCHAIN`/`CROSS` override), ISA script tracked as a dependency, reproducible ROM verified |
| R-12 reply length | packed replies bounded to the 16-byte canonical buffer; length never exceeds stored bytes |
| R-13 FIFO width | fill-level based; 1-byte model verified on 5DO and RePlay3DO, 4-byte model implemented but not re-verified this round |
| R-14 memory map | loader rejects destinations in the banked-stack reserve; gap clearing stops at it; linker ASSERTs for resident/log/BSS/placeholder |
| R-15 kernel header | AIF SWI word, 3DO version, name and loaded-range coverage validated before handoff |
| R-16 DRAM size | unrecognized MSYS now halts with a diagnostic instead of silently assuming 2 MiB |
| R-18 NTSC/PAL | detect_timing and QueryROMSysInfo share the cached value; 60/50 Hz and display-support tags |
| R-19 SectorECC | ABI still unknown; remains a documented stub returning 0 (not claimed as ECC) |
| R-20 docs | README policy (MIT, no RSA gate, Homebrew, real hardware), boot contract and stub inventory updated |
| ASan/UBSan + fuzz | `make test-sanitize`: unit tests and 200k random sectors pass |

RePlay3DO: the disc OS now reaches eventbroker with this ROM. The next blocker is
after eventbroker: the CPU ends at the IRQ vector with millions of unmapped reads,
so the remaining defect is in the interrupt/device path, not the CD data path.
Disc swap continuation and save/load remain unverified (dipir runtime re-entry is
not implemented).

## Round 5

| Item | Result |
| --- | --- |
| R-21 staging bounds | staging capacity excludes the stack reserve; checked add/round; staging-vs-loaded overlap; two-pass load plan |
| R-22 reply length | over-response detected, bounded residue drain, explicit errors |
| R-23 FIFO model | data-value detection removed; one byte per CPU access is the verified model (reference source, 5DO, RePlay3DO); DMA path noted as different |
| R-24 address overflow | disc end recorded from 0x8B, component sector ranges checked with wrapping-safe adds |
| R-25 ready state | one shared readiness predicate for the first poll and the re-poll |
| R-26 kernel format | AIF SWI word, 3DO version/name, RO/RW size overflow against usable DRAM |
| R-27 RomTag base | track start, label block and table block are separate; component reads use the table block |
| R-28 status extraction | formal reply framing in `mei_reply.c` with host tests; status byte by protocol position, zero status valid |
| R-29 partial update | all records are validated into a plan before any destination is written |
| Regression | 5DO disc OS + GAME-A-DISC-01 still boot (movie pause screen reached) |
| ASan/UBSan/fuzz | pass |

RePlay3DO: the disc OS reaches eventbroker. The first unmapped access is a wild
pointer dereference at PC `0x1cd3c` (reads `0xea0000b0`); the run then ends at the
IRQ vector. This is a corrupted OS data structure, not a CD data path failure.

## Round 6

| Item | Result |
| --- | --- |
| R-30 LoadSet bound | `component_load` rejects an existing `count > LOADER_MAX_COMPONENTS` before touching memory, and rejects `plan_count > MAX - set->count` before the copy pass. Host test `tests/host/test_loader.c` covers below/at/over the limit, misc+OS accumulation, an invalid existing count, an unknown disc end, and that a rejected plan leaves the destinations and the LoadSet unchanged; it runs under ASan/UBSan |
| R-31 FIFO delay | status replies are framed by protocol length: each expected byte is waited for with a bounded timeout, so an empty FIFO mid-reply is not treated as completion |
| R-32 packed guess | the length-derived packed model is removed; one byte per CPU access is the single status model |
| R-33/R-34 disc range | track start, disc end and media validity are tracked; label probes, RomTag reads and component sector ranges are checked against the disc end; an unknown end is rejected instead of skipped; a new inquiry invalidates the previous media information |
| R-35 drive status | the status byte is checked for disc information and TOC (error bit 0x10); a session-information error is logged |
| R-36 resync | excess status bytes are drained in a bounded loop; no automatic device reset is issued |
| R-38 AIF | the four header words must be ARM branches, RO/RW/ZI are overflow-checked against usable DRAM, and RO must cover the headers; verified against the AIF of a commercial disc OS kernel; host test covers acceptance plus the non-branch word, SWI word, short RO, RO/ZI overflow and out-of-component rejections (the address, alignment, 3DO header and name checks are exercised by emulator boot only) |
| R-39 RomTag probes | the duplicate `0` probe is removed; every probe is bounds-checked |
| Documentation | `docs/BOOT.md` FIFO and disc-probe text updated to the actual implementation |
| 5DO regression | the final ROM boots the disc OS and reaches GAME-A-DISC-01's opening scene (15,000 frames, captured frame) |
| Quality gates | clean build, ISA check, 1 MiB ROM check, host tests, privacy check, ASan/UBSan, 200k fuzz, reproducible build: pass |
| Independent review | separate reviewer session on the round-6 change set: 0 CRITICAL, 0 MAJOR, 1 MEDIUM, 2 MINOR, 0 MERGE_BLOCKER. The MEDIUM (no AIF host test) and both MINORs (mid-reply timeout residue, zero disc-end convention) were fixed and re-tested |

Not done in round 6: dipir runtime re-entry, warm reset, disc-swap continuation,
save/load/NVRAM, SectorECC, ROM file service, biosdevkit 3DO support. Input-driven
progress past the opening scene was not re-verified (no input script format is
documented for the CLI).

## Round 7

| Item | Result |
| --- | --- |
| R-40 XBUS resync | FIFO synchronisation state added: an abnormal reply marks the bus for resync, a bounded drain (64 bytes) is checked for a really empty FIFO, and later commands are refused (-8) until recovery succeeds. No automatic device reset. Host test: not added (MMIO); emulator boot re-checked |
| R-41 AIF expansion | the decompressed RO/RW/ZI range is checked against every other component and the staging window; the kernel's own loaded range is excluded so in-place expansion is accepted. Host tests |
| R-43 MSF limit | `xbus_read_block` rejects an address beyond 99:59:74 and verifies each MSF field before any FIFO write |
| R-44 track lower bound | range checks now require the block to be at or after track 1's start, not just below the disc end |
| R-45 session info | a failed command or drive error leaves the multisession flag unknown; the payload is not interpreted as flags and the single-session assumption is logged |
| R-46 AIF header | per-word NOP/zero accepted; foreign/NV words rejected; at least one real branch required (Round 7 follow-up hardening) |
| R-48 comments | `checked_add` return contract and `loader_clear_gaps` in-place sort documented |
| R-42, R-47 | not addressed this round |
| dipir ABI | the OS kernel was dumped from 5DO and disassembled. Its only dipir table accessor (kernel `0x1bfcc`) validates indices 3..6 and returns `table[index]`; the kernel calls index 5 (SectorECC) and index 10 (Disc OS version). Index 0 (runtime entry) was not called during 120,000 frames of play or after a media swap, so its argument contract is still unknown. `rom_dipir_entry` remains unimplemented |
| 5DO regression | the final ROM boots the disc OS (handoff reached, no XBUS refusal) |

## Round 8

Five parallel subagent worktrees were integrated (XBUS, loader/disc, analysis
tooling, BiosDevKit profile, dipir evidence).

| Item | Result |
| --- | --- |
| XBUS host tests (Lane A/B) | new `tests/host/test_xbus.c` with an mmap'd fake MMIO page: normal/empty/short/delayed/over replies, bad opcode, residue, drain limit, resync success/failure, refusal before recovery, invalid MSF with no MMIO access. `make test`, `make test-sanitize` pass |
| CR7-01/02/03/04/07 | refused commands and sector reads in the failed state, enum state, no "empty FIFO = resynced", attach cannot succeed with residue, drain results not discarded, MSF checked before any MMIO access |
| CR7-05 | one pure `disc_range_valid()` shared by disc.c and loader.c with boundary tests |
| CR7-06 | AIF entry words: NV-condition branches rejected; NOP, zero and normal branches accepted |
| Loader re-review | LoadSet bounds, wrapped ranges, pairwise overlaps and staging/stack limits checked; regression tests |
| Analysis support (Lane J) | `tools/bios_inspect.py` (ELF32/ROM parser, RomTag, dipir, vectors, memory map, JSON, `--diff`, `--selftest`) and `docs/ANALYSIS.md` |
| dipir evidence (Lane E) | `docs/DIPIR.md`: table layout and accessor semantics from a RAM dump; index 0 has no observed caller, so no ABI is claimed and `rom_dipir_entry` stays a stub |
| BiosDevKit (Lane H) | 3DO platform profile implemented on a separate branch (see PR); 26 new tests, existing tests pass, validated against this ROM and ELF |
| 5DO regression | the integrated ROM boots the disc OS (`handoff`) |
| Real-game play | 300,000 frames (~15 min emulated) of GAME-A-DISC-01 with scripted A presses stayed in story sequences; no Disc 2 request was reached, so no swap/continuation evidence this round |
| Independent review | separate reviewer session on `ee6ea8e`: 0 CRITICAL, 0 MAJOR, 2 MEDIUM, 5 MINOR, 0 MERGE_BLOCKER. The MEDIUMs (no production caller of `xbus_recover`, game titles in `docs/DIPIR.md`) and the MINORs (resync drain bound, idle-window assumption documented, doubled timeout, entry-vector reporting, historical hashes labelled) were fixed after the review; the fixed HEAD was not re-reviewed |

## Round 9

| Item | Result |
| --- | --- |
| CR8-01..04, CR8-07 (XBUS) | resync needs the independent idle window after the drain bound; reset re-establishes framing and preserves unit selection; recovery retries are budgeted and stop with a diagnostic; a timed-out read marks the data FIFO dirty and the next read discards it. New host tests: drain boundary, late byte, permanent failure, reset with in-flight reply, next read after timeout, simultaneous data+status |
| CR8-06 (FIQ) | the old fixed cells `0x70`/`0x80..0x93` were not FIQ-nest-safe (non-atomic RMW, FIQ can preempt SVC dipir); diagnostics moved to per-mode slots in the resident blob. No disc OS use of the old cells was observed in two OS versions (4000 frames), which is not proof for all versions |
| CR8-05 | `bios_inspect` now reports `unknown` (None) instead of address 0 when the entry is unknown, since 0 is a valid reset entry |
| BiosDevKit (PR #53) | independent review found 2 High panics on malformed ROM/ELF input, one wrong RomTag base check, a vector-table false failure, an ISA scan underflow and a test gap; fixed at `c173950` and pushed |
| license-analyzer-rs (Issue #5) | root fix: no Cargo manifest -> dependency analysis `NOT_APPLICABLE` with INFO `LIC025`, no `LIC020`/`LIC021` blockers; Rust behaviour unchanged; `cargo test --workspace` passes. Branch `mao2009/issue-5-non-rust-deps` (`1a43d65`), base is another branch, so no PR was opened |
| Multi-disc | GAME-B reaches a genuine in-game `INSERT DISC 2` prompt at frame 58,850. A forced swap at the prompt (and just after the last read) did not make the game continue; a boot-time swap control proved the media change itself works. Continuation is therefore **not** achieved and the cause is not yet attributed |
| 5DO regression | the merged ROM boots the disc OS (`handoff`) |
| Independent review | not run on this round's final HEAD |

## Round 10

| Item | Result |
| --- | --- |
| CR9-01 late data | a read completes only when its status reply is consumed; a timeout leaves an explicit cancel state and the next read resets the FIFO and requires a quiet window, otherwise it refuses (-8). Regression tests for late data before/after cancellation |
| CR9-03 re-entrancy | assumptions documented; a busy guard rejects same-mode re-entry; IRQ/FIQ callers remain unsupported |
| CR9-04 reset | `xbus_reset()` returns a result derived from `xbus_resync()`, checks status framing and data quiet separately, and preserves `XBUS_SEL` (tested) |
| CR9-02 dipir | not implemented; no ABI claimed. A reset-based disc-continuation path is preferred per O-18 |
| CR9-05 media change | investigated: opera-libretro PR #21 detects a different disc path, resets at the next frame boundary and saves/restores NVRAM |
| Multi-disc | the Disc 2 prompt is game-requested (frame ~58,850). A hot swap without reset makes the game show "WRONG DISH"; in-session console reset is not available in the 5DO CLI. NVRAM is preserved by the emulator across runs |
| BiosDevKit (PR #53) | verified all prior fixes with revert-based regression checks, added the missing ISA-clamp test and a 12,000-case panic hunt; 89 tests pass, fmt/clippy clean; the real ROM/ELF give PASS (28 pass, 0 fail, 1 warn) |
| Quality gates | clean build, ISA, ROM structure, host tests, ASan/UBSan, fuzz and privacy pass; 5DO reaches handoff |

## Round 13

| Item | Result |
| --- | --- |
| CR12-01 reset/cancel | After an abandoned transfer, completion is no longer inferred from a quiet FIFO window. The data path tracks whether bytes may still arrive; a device reset that started from an unclean state ends in `SCRUB_REQUIRED`, and the next read must prove itself (exact sector count, matching status, and the mode-1 sector address header) before anything is committed. A stream shifted by stale bytes fails that proof even when its byte count and status line up. Host tests cover shifted streams, wrong sector addresses, unverifiable sectors and late data during the reset window |
| CR12-02 command gating | Normal commands are allowed only in `IDLE`. In every other state the command is refused before any MMIO write (tested). Recovery-only operations are `xbus_recover`/`xbus_reset`; media change is handled by attach/recovery, not by a normal command |
| CR12-03 attach | `xbus_attach()` no longer forces `IDLE` or clears the recovery budget. A re-attach goes through the same bounded recovery as any fault (host test: late data during attach leaves the path unproven and does not reset the budget) |
| CR12-04 late status | A complete reply is followed by a bounded idle window; an extra status byte arriving after it is an over-response (`-3`, resync needed), not a success. Test: delayed late byte |
| CR12-05 product recovery | `disc_wait_ready()` escalates: one XBUS recovery, then one real sector read to prove the data path, then stop. Every boot failure now logs a stage name before halting. No unbounded retry |
| CR11-08 initial vectors | The ROM starts with a full eight-entry exception table (reset to `rom_launcher`, the other seven to recorded traps) and `start.S` installs the DRAM equivalent before anything else can fault. Traps record marker/LR/SPSR at `0x68`/`0x6C`/`0x70` without a stack. The validator reports no `rom.vector_table` warning for this image |
| CR12-06 JSON types | Check statuses are type-checked before being used as keys (array/object/null/number no longer raise), `checks` entries of every type are reported, invalid and duplicate IDs, invalid summaries and invalid WARN display are clean FAILs. Eight new test groups |
| CR12-07 WARN scope | Approvals are structured (`WarnApproval`: exact detail, reason, validator version, ROM digest, scope). Same ID with different detail fails. `--allow-warn CHECK_ID=EXACT_DETAIL` is refused in CI and strict mode. No warning is approved for the current image |
| CR12-08 timeouts | Non-finite (NaN/±inf), zero, negative and absurd timeouts/caps are rejected; `run_bounded` refuses a non-finite deadline itself |
| CR12-09 input limits | ROM must be exactly 1 MiB, ELF at most 16 MiB, only regular files (a FIFO is rejected without opening), bounded reads, change-during-read detection. The validator runs on a private copy of the exact bytes that were hashed |
| CR12-10 caches | Tracked `__pycache__/*.pyc` removed; `.gitignore` covers `__pycache__/` and `*.py[cod]`. Privacy check passes again |
| CR12-11 CI strict | `BIOSDEVKIT_MODE` defaults to `strict` when `CI` is set; a GitHub Actions workflow builds the pinned BiosDevKit from source and runs `make test` plus sanitizers. The binary digest is environment-specific and no longer assumed universal (optional `BIOSDEVKIT_BINARY_SHA256`) |
| BiosDevKit PR #53 | `main` merged into the 3DO lane (`1dacf1a`); fmt/clippy/all tests pass; the real ROM/ELF validate with 29 pass, 0 fail, 0 warn. The macOS CI job is cancelled by the 15-minute runner limit (infrastructure, not a test failure) |
| license-analyzer-rs PR #8 | Contract-change job fixed by the branch (`2df55ed`, fail-closed manifest handling and a CI fetch order fix); the macOS CI job still hits the same 15-minute runner limit |
| 5DO real games | Final ROM: Psychic Detective (Disc 1) and D no Shokutaku (Disc 1) both boot the disc OS and reach in-game video at 20,000 frames. NVRAM is kept across runs by the emulator; in-game save/load and disc swap are not verified |
| Quality gates | Clean build, ISA check, 1 MiB ROM structure, host tests (XBUS, disc, MEI, loader), ASan/UBSan/fuzz, privacy, gate self-tests (64), and the BiosDevKit strict gate pass |

Not done: dipir runtime re-entry, warm reset, in-game save/load and NVRAM contents, multi-disc continuation, SectorECC, ROM file service.

## Round 14

Comparison-investigation results were integrated into the current XBUS state
machine (the investigation itself was done at `07bc02e`).

| Item | Result |
| --- | --- |
| CR13A-01 READ count | MEI commands are built as named seven-byte packets. The READ sector count is the last byte; the old `1 << 24` asked for 65536 sectors. Host tests assert the exact bytes written and every MSF field boundary (frame/second/minute carry, maximum 99:59:74) |
| CR13A-02 DIPIR handshake | A media-access acknowledgement can latch DIPIR CURRENT, which makes CLIO abort FIFO accesses. The latch is cleared with the CLIO reset (`CSTAT = 0x30`) on every acknowledgement path (attach and recovery); unit selection and framing are re-established afterwards. The reset entry implements the warm-resume contract (continuation at `0x40`, magic `0x34`, CSTAT reason, ROM-range and SVC-context validation) so DRAM and the interrupted context survive |
| CR13A-03 state gate | Every transfer passes an explicit IDLE/SCRUB_REQUIRED check before the command write; other states refuse without MMIO (test) |
| CR13A-04 budget | Explicit `xbus_reset()` re-arms the bounded budget; internal automatic resets never do; a proven transfer clears it |
| CR13A-05/06 integrity | The MEI stream is cooked user data: no header, EDC or ECC is available. A strict read after a fault is refused rather than guessed, and short data phases are documented as undetectable while DATA_VALID is level-held. SectorEDC/ECC is therefore not implementable from this stream; the dipir SectorECC ABI remains unknown |
| CR13A-07 attach resync | Attach uses the common resynchronisation and falls back to the bounded device reset; the bespoke drain is gone |
| CR13A-08 over-response | A byte observed at the final POLL now yields an over-response error and the sync-needed transition, instead of success |
| CR13A-09 timeout | A shared poll budget bounds a whole command/transfer in addition to per-byte waits; a slow but progressing drive is tested to pass |
| CR13A-10 states | DATA_PENDING and TRANSFER_ACTIVE now describe the actual drain (observed through a read hook) |
| CR13A-11 re-entrancy | The busy guard masks IRQ/FIQ around check-and-set (CPSR saved/restored) instead of claiming atomicity; nested calls are refused. dipir runtime re-entry is still not implemented |
| CR13A-12 MSF | Command MSF (binary, absolute block) is documented separately from the sector header MSF (absent in cooked data); boundary tests added |
| Real games | Unmodified Opera (base core `805ac21`, without the Opera-side DIPIR fix) boots the disc OS and reaches Psychic Detective FMV at 4000 frames. 5DO keeps booting the disc OS and game. D no Shokutaku reaches in-game video on 5DO |
| Not advanced | dipir runtime entry (no ABI evidence), full warm-reset UX, multi-disc continuation, in-game save/load and NVRAM contents |

## Round 15

| Item | Result |
| --- | --- |
| CR14-01 cooked/raw | The data stream is a cooked 2048-byte contract. Raw header interpretation is behind an explicit switch that nothing selects (no evidence for raw). A cooked sector with a sync-like prefix and a different MSF is accepted (regression test); the same bytes in raw format are rejected |
| CR14-02 warm resume | The reset entry resumes only the canonical continuation label, requires word alignment, an SVC mode field (heuristic: a reset does not define SPSR), an SVC stack inside the DRAM size cell and the CSTAT reason bit; stale resume information is cleared on the cold path. r4-r11 are untouched by the warm path |
| CR14-03 OS version | `rom_disc_os_version` checks the lower bound and the DRAM upper bound (no wrap) before reading the AIF version bytes |
| CR14-04 IRQ/FIQ | The CPSR mask/restore assembly carries memory clobbers; the GCC 13 disassembly shows the guarded accesses inside the masked region. The guard is safe from any privileged mode and refuses nested calls. Runtime dipir re-entry is still not implemented |
| CR14-05/06 recovery | Cooked strict reads are refused (no content proof exists), never zero-filled or reported as success; recovery is bounded and ends in a diagnostic halt. Automatic restart is not implemented |
| CR14-07 documentation | xbus.h states what is implemented (interrupt-masked guard) and what is not (runtime dipir re-entry) |
| Multi-disc | Reached the real `INSERT DISH 2` prompt at ~60,000 frames (Psychic Detective Disc 1, no input). A 5DO CLI swap to Disc 2 (`--swap-at`) did not continue: the game stays on `WRONG DISH`, the OS issues no READ afterwards (only 0x83 persona polls), no dipir entry-0 call is observed, and the XBUS POLL trace never shows the media bit. Not achieved |
| NVRAM / save / load | Not verified in-game. The NVRAM image is written and kept across runs by the emulator; game save/load and content checks were not exercised |
| DIPIR runtime | Not implemented: no observed index-0 caller, so no ABI is claimed |
| Warm reset | Low-level resume contract implemented and exercised on Opera; a user-facing warm reset is not implemented |
| Unmodified Opera | Core `805ac21` = upstream base `ad9d717` + one commit that adds an OSS BIOS entry (13 lines in `libopera/opera_bios.c`, no XBUS/DIPIR change). It does not contain the Opera-side DIPIR fix. Core SHA-256 `4b197091c5ae026332c40ba7dd1f79087133dd826dfcdaec161908b04138854c` |
| Game verification | Psychic Detective Disc 1: disc OS and FMV on Opera and 5DO. Multi-disc continuation, save/load, 10-minute scripted play and audio correctness are not verified |

## Round 16 (quality convergence)

| ID | Verdict | Evidence |
| --- | --- | --- |
| CR16-01 | FIXED | The warm path rejects a flagged memory configuration (`0x64`), requires a word-aligned SVC stack, bounds it by the recorded DRAM size (1-8 MiB) and cross-checks that size against MADAM MSYS before resuming |
| CR16-02 | FIXED | The interrupted CPSR is saved explicitly at `0x48` before the reset; `SPSR_svc` is no longer consulted (a reset does not define it) |
| CR16-03 | FIXED | `rom_disc_os_version` requires a word-aligned AIF pointer, a plausible DRAM size, rejects a too-small limit before subtracting, and checks the whole 2-byte read range |
| CR16-04 | FIXED | The return address popped after the resume must equal the value published at `0x44`, be word-aligned and lie in the executable ROM; otherwise the safe cold path runs |
| CR16-05 | FIXED | The `0x64` "memory configuration not recognised" flag refuses a warm resume |
| CR16-06 | UNRESOLVED (content integrity) | Short data phases and equal-length zero fill cannot be detected while `POLL_DATA_VALID` is level-held; the driver guarantees framing only and never claims content correctness. The MEI stream is cooked user data, so EDC/ECC are unavailable |
| CR16-07 | NOT_APPLICABLE (safety) | The existing recovery is bounded (budget), never reports success on failure, never zero-fills, and `FAILED` has no invalid transition (host tests). Full automatic recovery is out of scope and stays in the backlog |
| CR16-08 | FIXED (diagnostic best effort) | The dipir diagnostic counters are incremented with IRQ masked and CPSR restored; the return-address cell is written by the resident entry before the lock, so it remains best-effort. FIQ has its own slot group |
| CR16-09 | FIXED | `udivmod32` has a defined, terminating zero-divisor contract (quotient 0, remainder n) documented in `xbus.h` |
| CR16-10 | FIXED | The stale "restores CPSR from SPSR" text was removed from `start.S` and `BOOT.md`; the resume description now matches the implementation |

Residual risk recorded by the review: `0x28`/`0x60` are OS-owned cells, so the
runtime Disc-OS-version range check is only as good as their contents; `FAILED`
is terminal in the production boot path. Both are documented, not silently
accepted as fixed.

No new feature was implemented. Regression: 5DO disc OS + game boot, Opera (base core) disc OS + game, host tests, sanitizers, fuzz, BiosDevKit strict.

## Next steps

1. Drive the game through menus and confirm sustained gameplay, audio and
   NVRAM save/load.
2. Fix RePlay3DO's XBUS discovery so both emulators can boot the game.
3. Implement runtime disc re-entry and warm reset in dipir.
4. Improve the splash presentation and error screens.

## Reproduce

```sh
make
# 5DO
~/opt/5do/FiveDo.Cli run "GAME.cue" --bios build/oss-3do-bios.bin \
    --frames 4000 --kprint /tmp/kp.txt
# RePlay3DO
replay3do run --bios build/oss-3do-bios.bin --disc GAME.cue --frames 400 --json
```
