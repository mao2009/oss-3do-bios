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
| Disc swap continuation | Not confirmed end-to-end | A disc-change prompt was reached in tests; continuation after swap was not confirmed. |
| In-game save/load | Not verified end-to-end | Not confirmed as working in-game. |
| NVRAM image persistence across emulator runs | Observed (limited) | NVRAM image persistence across emulator runs was observed; in-game save/load behavior and NVRAM content were not verified. |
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

Known limits (not fully verified):

- Menu navigation / full gameplay flows
- In-game save/load
- Disc swap continuation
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
- Disc swap continuation and in-game save/load were not confirmed as end-to-end working in the recorded STATUS evidence.

### RePlay3DO

**Status:** Partial.

Evidence includes:

- XBUS discovery and early boot progress
- Disc OS startup reaches early stages

Known blocking issue:

- A blocking issue remains after early OS startup around XBUS interrupt/completion behavior.
  Details may evolve; see [STATUS.md](STATUS.md) and
  [REPLAY3DO-HANDOFF.md](REPLAY3DO-HANDOFF.md).

## Evidence notes

- "Observed/verified" means there is recorded evidence for a specific scenario.
- Limited verification is not a full regression pass for the current HEAD unless explicitly stated.
- Emulator-side fixes and BIOS-side fixes are different things; this page does not attribute emulator improvements to the BIOS.
- Technical verification documents may use anonymized identifiers where needed.
- Public-facing documentation does not publish commercial game titles, media identifiers, region-specific media details, file names, hashes, or save paths.

## What this project does not claim

- No claim of compatibility with all games.
- No claim of complete compatibility.
- No claim of real-hardware operation.
- No claim of disc-swap continuation or in-game save/load unless explicitly verified end-to-end.
- No claim of secure boot / RSA authentication (RSA gate is intentionally not implemented).

## Evidence

For detailed technical evidence and round-by-round notes, see:

- [STATUS.md](STATUS.md)
- [BOOT.md](BOOT.md)
- [REPLAY3DO-HANDOFF.md](REPLAY3DO-HANDOFF.md)
