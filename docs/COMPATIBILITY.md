# Compatibility

This page summarizes compatibility status based on available evidence.

This project is under active development. Compatibility is **not complete**.
Behavior may differ by emulator, emulator/core version, configuration, disc
image, and test scenario.

## Summary

| Area | Status | Notes |
| --- | --- | --- |
| ROM build (1 MiB) | Supported | Built from source with `make`. |
| CD boot flow | Verified (emulators) | CD transport, label/RomTag parsing, component loading, kernel handoff verified in emulator runs. |
| Disc OS boot (5DO) | Verified | Disc OS boots to shell in 5DO evidence. |
| Commercial-content boot verification (5DO) | Observed (limited) | Limited commercial-content boot verification observed in 5DO; not all scenarios verified. |
| Commercial-content boot/FMV verification (Opera, unmodified base core) | Observed (limited) | Limited commercial-content boot/FMV observed on an unmodified opera-libretro base core documented in STATUS.md; broader compatibility not verified. |
| RePlay3DO boot | Partial | Early OS startup progresses; a blocking issue remains around XBUS interrupt/completion behavior. |
| Multi-disc support / disc swap continuation | Owner-verified (historical); automated partial | Multi-disc game support has been verified on supported emulators, including disc swapping (Disc 1 to Disc 2, and Disc 2 standalone boot) and continued operation after an emulator reset. The reset is emulator-provided (automatic in Opera, manual in 5DO; not verified on RePlay3DO), not by the BIOS alone. Owner manual practical acceptance is recorded in [CD Boot Compatibility Phase 3](CD_BOOT_COMPAT_PHASE3.md) (CR-CD-36, HUMAN_VERIFIED). Automated evidence remains PARTIALLY_VERIFIED; not re-verified end-to-end on the current ROM in the latest round. Seamless disc swapping without a reset is not claimed; compatibility with all multi-disc titles and original hardware has not been established. |
| In-game save/load / NVRAM persistence | Owner-verified (historical); automated partial | In-game save/load and NVRAM persistence were manually verified by Owner (Phase 3 CR-CD-36, practical acceptance). Automated evidence remains PARTIALLY_VERIFIED; NVRAM persistence across emulator runs was also observed in automated runs. NVRAM content was not independently verified. No exhaustive guarantee is claimed; not re-verified end-to-end on the current ROM in the latest round. |
| Real hardware | Not verified | `HARDWARE_UNVERIFIED`. |

## Emulator details

### 5DO

**Status:** Best current evidence.

Evidence includes:

- CD command/label/RomTag parsing
- Component loading and kernel handoff
- Disc OS boot to shell
- Splash logo display
- Limited commercial-content boot verification

Known limits / verification notes:

- Menu navigation / full gameplay flows
- In-game save/load and NVRAM persistence: Owner manual practical acceptance recorded (Phase 3 CR-CD-36); automated evidence PARTIALLY_VERIFIED; not re-verified end-to-end on the current ROM in the latest round. No exhaustive guarantee is claimed.
- Multi-disc disc swap continuation: Owner manual practical acceptance recorded (Phase 3 CR-CD-36), including continued operation after an emulator-provided reset (manual reset in 5DO). Automated evidence PARTIALLY_VERIFIED; not re-verified end-to-end on the current ROM in the latest round. Seamless swap without reset is not claimed.
- Audio correctness (output observed, correctness not fully verified)
- Real hardware behavior

### Opera (opera-libretro)

**Status:** Limited verification observed.

Evidence includes (see `STATUS.md` for details):

- Disc OS boot on an unmodified opera-libretro base core (core identity documented in STATUS.md)
- Limited commercial-content boot/FMV observed on that unmodified base core

Known limits / notes:

- Evidence is limited to specific recorded scenarios; broad compatibility is not verified.
- Results may depend on emulator/core version and emulator-side behavior.
- Multi-disc disc swap continuation and in-game save/load have Owner manual practical acceptance in the Phase 3 record (CR-CD-36); automated evidence is PARTIALLY_VERIFIED and current-ROM end-to-end re-verification is pending (see the summary table above). Continued operation after disc swap was observed after an emulator-provided automatic reset on media change (Opera); this reset is emulator behavior, not BIOS behavior. Seamless swap without reset is not claimed.

### RePlay3DO

**Status:** Partial.

Evidence includes:

- XBUS discovery and early boot progress
- Disc OS startup reaches early stages

Known blocking issue:

- A blocking issue remains after early OS startup around XBUS interrupt/completion behavior.
  Details may evolve; see [STATUS.md](STATUS.md) and
  [REPLAY3DO-HANDOFF.md](REPLAY3DO-HANDOFF.md).

Multi-disc support is not verified on RePlay3DO.

## Multi-disc support

**Status:** Owner-verified (historical); automated evidence PARTIALLY_VERIFIED.

Multi-disc game support has been verified on supported emulators, including disc swapping (Disc 1 to Disc 2, and Disc 2 standalone boot) and continued operation after an emulator reset. Persistent NVRAM and in-game save/load have also been verified.

**Verification record (Owner manual practical acceptance, Phase 3 CR-CD-36, HUMAN_VERIFIED):**

- Disc 1 boot, Disc 2 standalone boot, and Disc 1 to Disc 2 swap.
- Continued operation after an emulator reset following disc swap.
- In-game save/load manually verified.
- NVRAM persistence confirmed.

**Per-emulator reset difference (emulator-provided, not BIOS):**

- Opera (opera-libretro): automatic emulator reset on media change.
- 5DO: manual emulator reset after swap.
- RePlay3DO: not verified for multi-disc.

The reset is provided by the emulator, not by the BIOS alone. Seamless disc swapping without a reset is not claimed or guaranteed.

**Verification scope and known limits:**

- Automated evidence remains PARTIALLY_VERIFIED; Owner manual practical acceptance is HUMAN_VERIFIED (Phase 3 CR-CD-36). This is practical acceptance, not an exhaustive guarantee.
- Hot swap without a reset did not continue in recorded evidence (the title stayed at an insert-disc prompt); continuation after swap was observed only after an emulator reset.
- Not re-verified end-to-end on the current ROM in the latest verification round.
- Disc swapping behavior may depend on the emulator.
- Compatibility with all multi-disc titles and original hardware has not been established (`HARDWARE_UNVERIFIED`).

## Evidence notes

- "Observed/verified" means there is recorded evidence for a specific scenario.
- Limited verification is not a full regression pass for the current HEAD unless explicitly stated.
- Emulator-side fixes and BIOS-side fixes are different things; this page does not attribute emulator improvements to the BIOS.
- Technical verification documents may use anonymized identifiers where needed.
- Public-facing documentation does not publish commercial game titles, media identifiers, region-specific media details, file names, hashes, or save paths.

## What this project does not claim

- No claim of compatibility with all games or all multi-disc titles.
- No claim of complete compatibility.
- No claim of real-hardware operation.
- No claim of seamless disc swapping without a reset. Continued operation after disc swap was observed only with an emulator-provided reset (automatic in Opera, manual in 5DO; not verified on RePlay3DO), not by the BIOS alone.
- No claim of disc-swap continuation or in-game save/load beyond the recorded evidence: Owner manual practical acceptance (Phase 3, CR-CD-36) with automated evidence PARTIALLY_VERIFIED; no exhaustive guarantee is claimed.
- No claim of secure boot / RSA authentication (RSA gate is intentionally not implemented).

## Evidence

For detailed technical evidence and round-by-round notes, see:

- [STATUS.md](STATUS.md)
- [BOOT.md](BOOT.md)
- [REPLAY3DO-HANDOFF.md](REPLAY3DO-HANDOFF.md)
