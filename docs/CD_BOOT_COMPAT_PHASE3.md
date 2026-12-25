# CD Boot Compatibility Phase 3 (Privacy-Safe Audit)

Status: audit/documentation + characterization tests only. **No product `src/` change in Phase 3.**

This note records a privacy-safe Phase 3 compatibility audit. It intentionally omits absolute paths, game/title strings, ROM/disc hashes, and personal paths.

## CR-CD-19 — AIF kernel name at `+0xC0` (32 bytes)

- `loader.c` validates the AIF header/image fields; the 32-byte name at `+0xC0` is not read or used for boot acceptance.
- Behavior is characterized as **unused / not required** for boot. Reference/spec requirement for a non-empty or NUL-terminated name is **UNKNOWN** (no spec evidence in this audit changes the contract).

## CR-CD-20 — Loader validation inventory (summary)

Summary of `src/loader.c` checks (descriptive; no line-paste/paths):

- **Structural range checks:** kernel pointer must be inside usable DRAM, 3DO + 128-byte AIF header must be representable, and the kernel must be covered by a loaded component range.
- **AIF header words:** first four 32-bit words must be ARM branch opcodes or accepted NOP/zero placeholders; NV-condition branch encoding is rejected; at least one real branch is required.
- **AIF image sizes:** read-only, read/write, and zero-init sizes are validated against overflow and usable DRAM; read-only must cover the header; read/write/zero-init expansion is bounds-checked.
- **Component overlap:** expanded in-memory image must not overlap another loaded component except the kernel's own loaded range (in-place expansion allowed).
- **Staging boundary:** decompressed/expanded image must not reach the loader staging window or stack reserve.
- **Name handling:** 32-byte AIF name at `+0xC0` may be empty; it is not used for boot.

No new loader acceptance/rejection rule was added in Phase 3.

## CR-CD-21 — New characterization tests

`tests/host/test_loader.c` (`test_kernel_aif`) adds three characterization checks after the existing empty-name case, restoring the original name after each block:

1. Max-length non-NUL-terminated 32-byte `'A'` name accepted.
2. Non-ASCII 32-byte name bytes (`0x80 + i`) accepted.
3. First-byte-zero name (`0x00` followed by `'X'` fill) accepted.

These tests characterize current behavior only; they do not assert a new spec requirement.

## CR-CD-22 — Compatibility candidates (audit only; none changed)

| Candidate | Classification | Phase 3 action | Notes |
|---|---|---|---|
| XBUS cooked `SCRUB_REQUIRED` proof refusal | SAFETY_REQUIRED | NOT changed | Deliberate safety trade-off; documented limitation; needs design before any relaxation. |
| AIF entry-branch requirement (at least one real branch in first four words) | SAFETY_REQUIRED / REFERENCE_CONFIRMED hardening intent, reference impact UNKNOWN | NOT changed | Deliberate Round 7 follow-up hardening; no evidence to relax. |
| Track 1 preemphasis reject | OSS_ASSUMPTION / UNKNOWN | NOT changed | No spec/reference evidence in this audit. |
| Track 1 four-channel reject | OSS_ASSUMPTION / UNKNOWN | NOT changed | No spec/reference evidence in this audit. |
| Multisession known-flag reject | OSS_ASSUMPTION / documented limitation | NOT changed | Known-flag handling is conservative; no widening without evidence. |
| RomTag full-sector terminator handling | OSS_ASSUMPTION / UNKNOWN | NOT changed | Characterized by existing host tests; no evidence for change. |
| Fixed label probes `{0, 225, 33011}` | OSS_ASSUMPTION / REFERENCE_CONFIRMED anchor-set (limited) | NOT changed | Fixed probe set; no new probes added without evidence. |
| Fixed max components `8` | OSS_ASSUMPTION / UNKNOWN | NOT changed | Bound is enforced; changing it needs evidence and memory-budget review. |
| Record min-len `128` / alignment constraints | OSS_ASSUMPTION / SPEC_REQUIRED (partial) | NOT changed | Conservative parse constraints; no relaxation. |
| `version == 0` reject | OSS_ASSUMPTION / SPEC_REQUIRED (partial) | NOT changed | Existing rejection kept; no evidence to accept. |

No candidate above was changed without evidence (none were changed).

## CR-CD-23 — Evidence boundary (steps)

| Step | Description | Evidence status |
|---|---:|---|
| 1-8 | BIOS load, CD recognition, kernel load/validation, OS handoff, title/nickname screen, menu input | Evidenced (run logs, metrics, screenshots; no media identifiers recorded here) |
| 9 | Game start | Evidenced: the title screen is a nickname-entry screen (letter wheel). Entering a 3-letter nickname with the confirm button, rotating the wheel to its end/accept glyph (31 RIGHT steps from the initial selection in the harness used), and pressing confirm transitions to the in-game park scene. Small pixel changes earlier reported as menu response were cursor/wheel movement only. |
| 10 | Gameplay operate/draw | Evidenced: park scene renders and animates while running; START opens the in-game menu (setup/load/continue options). |
| 11 | Audio during gameplay | Evidenced as signal present: WAV capture during gameplay is non-silent stereo at the harness sample rate. Musical correctness is not claimed. |
| 12 | Save / reload / disc swap / NVRAM persistence | Manual acceptance: SAVE/LOAD/DISC_SWAP/NVRAM_PERSISTENCE = HUMAN_VERIFIED by Owner (manual operation), PRACTICAL_ACCEPTANCE accepted; this is practical acceptance, not exhaustive guarantee. Automated evidence remains PARTIALLY_VERIFIED (NVRAM hash change observed; reload-to-gameplay observed; strict isolation incomplete). |

NTSC and PAL1 both reach the gameplay scene on the fixed BIOS (PAL1 renders at its native taller resolution). JP control reaches its game scene. Long-term play beyond the opening park/menu interaction is not claimed by automated evidence (disc swap is covered by Owner manual acceptance above).

- **CR-CD-36: CLOSED_OWNER_VERIFIED.** Save/load/disc-swap/NVRAM-persistence manual acceptance is closed by Owner practical acceptance (HUMAN_VERIFIED). Automated evidence remains PARTIALLY_VERIFIED as recorded above; no exhaustive guarantee is claimed.
- **CR-CD-35 (INFO):** AIF entry-branch requirement (at least one real branch in first four words) remains a future compatibility candidate, unchanged without evidence of harm.
- **Freeze note:** No further save/load/NVRAM/disc-swap re-implementation or automated-completion work unless a concrete defect is found (O-CD-04/O-CD-05).

## CR-CD-24 — Run comparison tool

Added `tools/compare_runs.py` (stdlib-only) and `tools/test_compare_runs.py` (unittest, synthetic fixtures only).

- Compares two run dirs or `metrics.json` paths.
- Emits privacy-safe JSON: basenames only for title/BIOS fields, no absolute paths.
- Extracts milestone markers from a sibling `run.log` when present (`loaded BIOS ROM`, `oss-3do-bios`, `kernel: header valid`, `kernel: missing name`, `handoff`, `halt`, `boot failed`) with first-appearance order and counts.
- Handles missing `run.log` gracefully (`[]`).
- Exits `2` on missing/bad input with a stderr message.

## CR-CD-25 — Disc inspection tool gap

`tools/inspect_disc.py` can walk/read the filesystem label/directory records for development inspection, but it has no AIF header parser and no TOC/session parser. Its suitability for diagnosing AIF/TOC compatibility issues is **UNKNOWN / limited**.

## CR-CD-26 — Candidate follow-up (not implemented)

Candidate (design note only, not implemented upstream here): a homebrew AIF boundary case plus `compare_runs.py` output could be used as BiosDevKit/compatibility feedback material. No upstream change was made in this Phase 3.

## Scope / privacy

- No product `src/` changes.
- No absolute paths, game/title strings, ROM/disc hashes, or personal paths are recorded in this document.
- New/updated tests and tools use synthetic data only.

## Phase 4 addendum (tool hardening, CR-CD-28..34)

Product ROM unchanged. No `src/` change.

- **CR-CD-28:** `compare_runs.py` summary fields are type-validated (expected bool/int/str/list shapes); mismatched types are reported as deviations, not passed through raw.
- **CR-CD-29:** `same_bios_basename` means basename string equality only (`left.bios_basename == right.bios_basename`), NOT BIOS content identity.
- **CR-CD-30:** Log milestone extraction uses anchored marker regex with a negation guard; `both_header_valid_marker` reflects marker presence only (not validation outcome beyond the marker text).
- **CR-CD-31:** `compare_runs.py` has a Python shebang for direct execution.
- **CR-CD-32:** Error output is generic (no absolute paths or host-specific paths emitted to stderr).
- **CR-CD-33:** `log_status_left` / `log_status_right` distinguish `present`, `absent`, and `unreadable` (not collapsed into one state).
- **CR-CD-34:** Tests include a synthetic real-shape fixture (metrics/log structure mirrors a real run shape) while remaining synthetic-only (no real titles, paths, hashes, or personal data).
