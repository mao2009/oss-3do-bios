# Compatibility

This page summarizes compatibility status based on available evidence.

This project is under active development. Compatibility is **not complete**.
Behavior may differ by emulator version, configuration, disc image, and test
scenario.

## Summary

| Area | Status | Notes |
| --- | --- | --- |
| ROM build (1 MiB) | Supported | Built from source with `make`. |
| CD boot flow | Verified (emulators) | CD transport, label/RomTag parsing, component loading, kernel handoff verified in emulator runs. |
| Disc OS boot (5DO) | Verified | Disc OS boots to shell in 5DO evidence. |
| Commercial game boot verification (5DO) | Observed (limited) | Commercial content booted in 5DO test runs; scope is limited and not all scenarios are verified. |
| RePlay3DO boot | Partial | OS startup progresses, but a known blocking issue remains after early startup. |
| Disc swap continuation | Not verified | Multi-disc continuation is not confirmed end-to-end. |
| In-game save/load | Not verified | Not confirmed as working end-to-end. |
| NVRAM persistence/content | Not verified end-to-end | No complete in-game NVRAM content verification. |
| Real hardware | Not verified | `HARDWARE_UNVERIFIED`. |

## Emulator details

### 5DO

**Status:** Best current support.

Evidence includes:

- CD command/label/RomTag parsing
- Component loading and kernel handoff
- Disc OS boot to shell
- Splash logo display
- Commercial game boot verification (limited)

Known limits (not fully verified):

- Menu navigation / full gameplay flows
- In-game save/load
- Disc swap continuation
- Audio correctness (output observed, correctness not fully verified)
- Real hardware behavior

### RePlay3DO

**Status:** Partial.

Evidence includes:

- XBUS discovery and early boot progress
- Disc OS startup reaches early stages

Known blocking issue:

- Stalls after early OS startup due to an XBUS interrupt/completion-model gap
  (tracked outside this repository; see [STATUS.md](STATUS.md) /
  [REPLAY3DO-HANDOFF.md](REPLAY3DO-HANDOFF.md)).

## What this project does not claim

- No claim of compatibility with all games.
- No claim of complete compatibility.
- No claim of real-hardware operation.
- No claim of save/load or disc-swap completion unless explicitly verified.
- No claim of secure boot / RSA authentication (RSA gate is intentionally not
  implemented).

## Evidence

For detailed technical evidence and round-by-round notes, see:

- [STATUS.md](STATUS.md)
- [BOOT.md](BOOT.md)
- [REPLAY3DO-HANDOFF.md](REPLAY3DO-HANDOFF.md)

Technical verification documents may use anonymized identifiers for test media.
Public-facing documentation does not publish commercial game titles or media
identifiers.
