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
| Multi-disc support / disc swap continuation | Owner-verified (historical); Owner manual report (latest, conditions not recorded); automated partial; limited re-verify on latest main BIOS (7bf65d6) | Multi-disc behavior is mixed by emulator/core. On 5DO 1.27.0 (CLI), swapping the disc without reset left the title at the disc-change prompt (no continuation). A segmented 5DO process restart with preserved NVRAM (not an in-session manual reset; 5DO CLI has no in-session reset command) showed continuation-like behavior. On the `mao2009/opera-libretro` fork (ff400465, PR #21), auto-reset on disc change was observed, but continuation after auto-reset was not observed in this run; the same segmented test with 5DO-captured NVRAM did show continuation-like behavior in that fork. Upstream `libretro/opera-libretro` (ad9d717) does not contain that auto-reset and the tested upstream build did not expose the disc-control swap path used here. Order: swap disc first, then emulator reset, then continuation/resume. Seamless swap without reset is not claimed. Separate Owner manual test report (latest, conditions not recorded): no issues within the tested scope; procedure/emulator/version/reset involvement/title count not recorded (not automated; not a per-environment claim). |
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
- Multi-disc disc swap continuation: Owner manual practical acceptance recorded (Phase 3 CR-CD-36). Latest-main-OSS-BIOS (7bf65d6) limited re-verification (5DO 1.27.0 CLI): swap without reset stayed at disc-change prompt (no continuation). Segmented process restart with preserved NVRAM showed continuation-like behavior; this is not an in-session manual reset (5DO CLI has no in-session reset command). Seamless swap without reset is not claimed.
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
- Multi-disc disc swap continuation and in-game save/load have Owner manual practical acceptance in the Phase 3 record (CR-CD-36); automated evidence is PARTIALLY_VERIFIED. Latest-main-OSS-BIOS (7bf65d6) limited re-verification: on `mao2009/opera-libretro` fork (ff400465, PR #21) auto-reset on disc change was observed (reset is emulator/core behavior, not BIOS). Continuation after that auto-reset was not observed in this run; a segmented restart using 5DO-captured D1-prompt NVRAM did show continuation-like behavior in the fork. Upstream `libretro/opera-libretro` (ad9d717) does not contain PR #21 auto-reset and the tested upstream build did not expose the disc-control swap path used here. Seamless swap without reset is not claimed.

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

**Status:** Owner-verified (historical); automated evidence PARTIALLY_VERIFIED; limited re-verification on latest main OSS BIOS (7bf65d6).

Multi-disc behavior depends on emulator/core and on the swap+reset sequence. Order: swap disc first, then perform an emulator-provided reset, then observe continuation/resume. Seamless disc swapping without reset is not claimed.

**Owner manual test report (latest, conditions UNKNOWN):** The Owner manually tested multi-disc disc swapping and reported no issues within the tested scope. Procedure, emulator/version, reset involvement, and title count were not recorded in the report; this is recorded as Owner manual practical testing, separate from the automated/limited re-verification results and the historical Phase 3 record in this section, and does not supersede the per-environment observations or establish compatibility for any specific emulator configuration.

**Latest-main-OSS-BIOS (7bf65d6) limited re-verification (this round):**

- 5DO 1.27.0 (CLI): Disc 1 booted to title. Disc 2 standalone booted only to the title's disc-check screen with fresh NVRAM (DISC2_BOOT_ONLY, not standalone progress). Swapping Disc 1 -> Disc 2 at the in-game disc-change prompt (without reset) was observed as a drive replacement; no auto-reset occurred and the title remained at the disc-change prompt (no continuation). NVRAM before/after swap remained unchanged.
- 5DO 1.27.0 segmented process restart (not an in-session manual reset; 5DO CLI has no in-session reset command): restarting with Disc 2 and preserved D1-prompt NVRAM showed continuation-like behavior (screen content diverged from the fresh-NVRAM Disc 2 wrong-disc screen). GUI/manual in-session reset was not verified in this round.
- `mao2009/opera-libretro` fork (ff400465, includes PR #15 stateful media swap + PR #21 disc auto-reset): auto-reset on disc change was observed (`[Opera]: resetting after disc change`; code path `retro_reset_core(RETRO_RESET_FLAG_SAVE_NVRAM)`). Continuation after that auto-reset was **not observed** in this run (Disc 2 booted to the same wrong-disc/static screen as standalone Disc 2). A segmented restart in the same fork using 5DO-captured D1-prompt NVRAM **did** show continuation-like behavior. Root cause for the non-continuation in the auto-reset run is UNKNOWN (no BIOS/emulator blame assigned).
- Upstream `libretro/opera-libretro` (ad9d717): no PR #21 auto-reset and no PR #15 stateful media-swap disc-control path in the tested build; disc-swap continuation not verified on upstream.

**Verification record (Owner manual practical acceptance, Phase 3 CR-CD-36, HUMAN_VERIFIED, historical):**

- Disc 1 boot, Disc 2 standalone boot, and Disc 1 to Disc 2 swap.
- Continued operation after an emulator-provided reset following disc swap (order: swap, then reset).
- In-game save/load manually verified.
- NVRAM persistence confirmed.

**Per-emulator reset difference (emulator-provided, not BIOS):**

- `mao2009/opera-libretro` fork (PR #21, ff400465): automatic emulator reset on disc change (OBSERVED in this round). Not an upstream Opera/libretro feature.
- Upstream `libretro/opera-libretro` (ad9d717): no auto-reset on disc change (code absence; NOT observed).
- 5DO 1.27.0 CLI: no auto-reset on swap (OBSERVED); no in-session manual reset CLI command (OBSERVED). Segmented process restart with preserved NVRAM showed continuation-like behavior (OBSERVED). GUI manual reset NOT_VERIFIED.
- RePlay3DO: not verified for multi-disc.

**Verification scope and known limits:**

- Automated evidence remains PARTIALLY_VERIFIED; Owner manual practical acceptance is HUMAN_VERIFIED (Phase 3 CR-CD-36). This is practical acceptance, not an exhaustive guarantee.
- This round re-verified limited scenarios on latest main OSS BIOS (7bf65d6); it did not re-verify all historical scenarios end-to-end.
- Disc swapping behavior may depend on emulator/core version and BIOS.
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
- No claim of seamless disc swapping without a reset. Order for any observed continuation is: swap disc first, then emulator-provided reset, then continuation/resume. Auto-reset on disc change is not an Opera/libretro-general feature; it was observed only in `mao2009/opera-libretro` fork (PR #21, ff400465), not in upstream `libretro/opera-libretro` ad9d717. 5DO 1.27.0 CLI had no in-session manual reset command; only a segmented process restart with preserved NVRAM was observed in this round.
- No claim of disc-swap continuation or in-game save/load beyond the recorded evidence: Owner manual practical acceptance (Phase 3, CR-CD-36), a separate Owner manual test report (latest, conditions not recorded; no issues within the tested scope), with automated evidence PARTIALLY_VERIFIED and this round's limited latest-main-BIOS re-verification; no exhaustive guarantee is claimed. Continuation after auto-reset was not observed in the Opera fork run on latest main OSS BIOS (7bf65d6) in this round.
- No claim of secure boot / RSA authentication (RSA gate is intentionally not implemented).

## Evidence

For detailed technical evidence and round-by-round notes, see:

- [STATUS.md](STATUS.md)
- [BOOT.md](BOOT.md)
- [REPLAY3DO-HANDOFF.md](REPLAY3DO-HANDOFF.md)
