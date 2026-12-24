# Kanji ROM (ROM2) runtime compatibility: Opera / 5DO investigation (CR-08)

Status: investigation report for PR #6 (base `4359d01`, Shinonome Kanji ROM
source; generated-ROM SHA-256 re-verified unchanged at the integrated
HEAD and its successor, `19b20e8a20158c62d66d0b5e18d3b0b526803a5d43a5c7195ce424ff718a61d2`). Evidence-based classification of what runs today in emulators.
Nothing in this report is a hardware result: **real 3DO hardware was not
used (`HARDWARE_UNVERIFIED`)**, and no result below should be read as
verification on hardware.

This report supplements `KANJI.md`. It records, per test item, a verdict of
**PROVEN**, **BLOCKED(reason)**, or **NOT_ATTEMPTED(reason)**, with pointers
to local evidence logs. Evidence logs and scripts are kept outside the
repository under `/tmp/opencode/kanji-runtime/` (logs/, scripts/, runs/);
they are not part of this commit. Emulator binaries, retail media, and the
generated Kanji ROM are likewise local-only and are never committed.

## Emulator labelling (read this first)

Results from different emulator builds are **not** interchangeable, and are
labelled throughout as:

| Label | Build | Modification status |
| --- | --- | --- |
| Opera-base | `opera_libretro.so` + `opera-test-harness` from the local `opera-base` tree at `805ac21` | Upstream plus exactly one commit (`805ac21`, +13 lines in `libopera/opera_bios.c`) adding an OSS-BIOS registry entry for ROM1. The ROM2/font load path is unchanged from its parent. Called "unmodified" only in that narrow, ROM2-specific sense (same convention as `REPLAY3DO-HANDOFF.md`). |
| Opera-r13 | core + harness from the local `opera-r13` tree at `7693603` | **Modified**: trace hooks and ROM1 BIOS name/size validation on top of `805ac21`. The font/ROM2 code paths (`opera_lr_opts.c` font functions, `opera_mem.c`, `opera_clio.c`, `FONTS[]`) have no diff versus `805ac21` (verified by grep of the diff), but the binary as a whole is modified, so results are labelled modified. |
| 5DO | `~/opt/5do/FiveDo` / `FiveDo.Cli`, version 1.27.0 | **Unmodified** vendor release binary. No patching of any kind was applied. |

Any experiment that bypasses a local tool's own checks is flagged inline
where it happens. No CRC was spoofed, and no modified-emulator result is
presented as an unmodified-emulator result.

## Environment inventory (local, as found)

| Item | Found | Runnable headless? |
| --- | --- | --- |
| 5DO 1.27.0 (`FiveDo`, `FiveDo.Cli`) | `~/opt/5do/` | Yes: `FiveDo.Cli` runs `run`/`trace`/`bios` subcommands without a display (exit 0). `xvfb-run` also available. |
| Opera (r13 modified; base near-upstream) | `~/work/opera-r13/`, `~/work/opera-base/` (libretro core `.so` + test harness) | Yes: harness is headless by design (frames + PNG screenshots). |
| RetroArch | `/usr/local/bin/retroarch` | **No**: fails to start (`libjack.so.0` missing). Not used; the harness drives the same libretro core. |
| Shinonome Kanji ROM (generated, this project) | `shinonome` worktree `build/kanji-font/kanji-rom.bin` (1 MiB) | Rebuilt from `4359d01` sources during this investigation; byte-identical to the existing artifact (see item 1). |
| oss-3do-bios (this project) | `shinonome` worktree `build/oss-3do-bios.bin` (1 MiB) | Used as ROM1 in the runs below. |
| Genuine Kanji ROM (reference, local only) | Present under `~/rom/3do/` (two images, incl. an ANVIL one) | Read-only functional comparison only (item 1) and local emulator runs. Never copied into the repo; no hashes, glyphs, or strings from it appear in this report. |
| Retail game media | A Japanese retail title present locally (used read-only; paths only in `/tmp` evidence) | Booted in both emulators (items 5, 8). |
| BiosDevKit | `~/src/BiosDevKit` at `b9fa8e6` | Validation tooling only; not a 3DO application SDK (item 6). |
| ARM toolchain | `~/.local/arm-toolchain/usr/bin/arm-none-eabi-gcc` 13.2.1 | Present, but no Portfolio SDK libraries (item 6). |

## Summary table

| # | Item | Verdict |
| --- | --- | --- |
| 1 | Generated ROM JFNT structure vs genuine (functional fields only) | **PROVEN** |
| 2 | Opera core: ROM2 banking/mapping + loads generated ROM2 from system directory | **PROVEN** (labelled builds, see below) |
| 3 | Opera CRC/hash whitelist on Kanji ROM | **PROVEN absent in the core**; local test-harness staging **BLOCKED** generated ROM (separate gate, see below) |
| 4 | 5DO (unmodified): accepts `--bios2` generated ROM | Acceptance **PROVEN**; recognition/guest-equivalence **BLOCKED** (see below) |
| 5 | Glyph rendering from ROM2 in a retail game | **BLOCKED** (no ROM2-exercising screen found in the tested title/window) |
| 6 | Homebrew ROM2/JFNT verification program | **BLOCKED** (no usable 3DO app SDK path) |
| 7 | ANVIL ROM2 base | **NOT_ATTEMPTED** (no Anvil config run; code-level note only) |
| 8 | Target combination oss-BIOS + Shinonome ROM2 boots a disc | **PROVEN** (boot to intro video; scope limited, see item 5) |
| 9 | Real-hardware behaviour | **NOT_ATTEMPTED** — no hardware available; `HARDWARE_UNVERIFIED` |

## Item 1 — JFNT structure of the generated ROM: PROVEN

Host-side parse of the generated 1 MiB ROM (scripts
`02_parse_roms.py`, `03_jfnt_field_compare.py`; logs `02_parse_roms.txt`,
`03_jfnt_field_compare.txt`):

- Rebuilt with the `4359d01` builder (`--source shinonome`): output is
  byte-identical to the existing Shinonome artifact (`cmp` clean;
  builder reports 7,035 included glyphs, log `12_rebuild.txt`).
- `JFNT` magic at ROM offset `0x84`; chunk size, header length `0x84`,
  16x16, 4 bpp, half-width range `0x20..0xDF` (159), full-width range
  `0x8140..0xEAFC` (7148), bitmap offsets `0x108` / `0x28C8` (absolute),
  no code/width tables, no compression — all as documented in `KANJI.md`.
- **All 33 JFNT header fields are equal to the genuine reference ROM's**
  fields (both the standard and the ANVIL genuine images give the same
  header). Comparison was functional-fields-only: no glyph bytes, hashes,
  or strings of the genuine ROM were extracted or are reproduced here.
- Aggregate slot occupancy also matches the genuine images: 157/159
  half-width and 6,876/7,148 full-width slots are non-zero (the all-zero
  remainder matches: 2 half-width incl. blank/reserved, 272 full-width).
  (The builder's "7,035 included" counter counts stored glyphs including
  at least one all-zero glyph such as a blank; the non-zero-slot count
  above is a parse observation, not a builder claim.)
- Known structural difference: the 132-byte management prefix before the
  JFNT chunk is all-zero in the generated ROM, whereas the genuine ROM
  carries a non-zero management prefix (27 non-zero bytes observed in
  aggregate). Whether any retail runtime code checks those prefix bytes
  was **not** determined; see item 4 for an indirect observation. The
  copyright-area tail after the bitmaps necessarily differs (different
  font provenance string).

## Item 2 — Opera ROM2 mapping and loading: PROVEN (labelled)

Code-level findings (read-only greps scoped in the Opera trees; log
`01_opera_code_audit.txt`):

- ROM2 is a 1 MiB buffer (`ROM2_SIZE`, `libopera/opera_mem.h:47` in both
  trees). The frontend-supplied file is read into it and 32-bit
  byte-swapped on little-endian hosts
  (`opera_mem_rom2_byteswap32_if_le`, `opera_lr_opts.c` `set_font`).
  The generated builder output is big-endian word order, matching this
  expectation (JFNT magic is readable as ASCII in the file bytes).
- Bank selection: CLIO `ADBIO_OTHERROM` (`0x04`,
  `libopera/opera_clio.h:38-39`) selects ROM2 vs ROM1 for the standard
  ROM window at `0x03000000` (`opera_mem_rom_select` call in
  `opera_clio.c`, `opera_arm.c` standard-ROM decode
  `(addr ^ 0x03000000)`).
- ANVIL window: the same selected ROM buffer is also decoded at the
  ANVIL address window (`addr ^ 0x06000000`, `opera_arm.c` "ANVIL ROM"
  branches). Portfolio's ANVIL ROM2 base constant is `0x03800000`
  (research tree `ramdevice.c`); runtime ANVIL behaviour was not tested
  (item 7).
- Font selection is by **exact filename match** against the `FONTS[]`
  registry (`panafz1-kanji.bin`, `panafz1j-kanji.bin`,
  `panafz10ja-anvil-kanji.bin`; `opera_bios.c` FONTS table, and
  `opera_lr_opts_get_font` `strcmp` loop). The file must exist in the
  frontend system directory (`read_file_from_system_directory`).

Runtime runs (log `04_opera_runs_R2R5.txt`, runs under `runs/`):

- **R3 (Opera-r13, modified build)**: oss-BIOS ROM1 + generated ROM
  pre-placed in the harness system directory under the whitelisted name
  `panafz1j-kanji.bin`, selected with core option `opera_font`. Core log:
  `loaded FONT ROM - panafz1j-kanji.bin`; 10,000 frames completed,
  exit 0. (The harness `--font` staging path was deliberately not used;
  see item 3 for why, and for the labelled nature of this experiment:
  this is the same system-directory mechanism RetroArch uses, driven
  through the harness's persistent work directory.)
- **R5b (Opera-base, near-upstream)**: built-in Opera Boot ROM1 +
  generated ROM as above. Core log: `loaded FONT ROM -
  panafz1j-kanji.bin`; 3,000 frames, exit 0. This proves the load path
  on the near-upstream core; the oss-BIOS ROM1 combination specifically
  was run on the modified r13 build (R2/R3), because the opera-base
  *harness* BIOS table does not list `oss-3do-bios.bin` (its core
  registry does, via `805ac21`) — a harness-table limitation, not a
  core limitation.

## Item 3 — Opera CRC constraint: PROVEN absent in core; harness gate BLOCKED

This resolves the "Opera ROM2 CRC whitelist constraint" noted as a
backlog item in `KANJI.md`, for the builds inspected:

- The core's font load path performs **no CRC32/MD5/SHA-1 comparison**.
  The registry struct carries `crc32/md5sum/sha1sum` fields
  (`libopera/opera_bios.h:17-19`), but a scoped grep shows they are never
  compared anywhere outside the registry definitions (the only CRC use
  in `opera_lr_opts.c` is a log line printing the loaded ROM1 CRC in the
  modified r13 build). For ROM2 there is not even a size check beyond
  reading up to `ROM2_SIZE`. **Conclusion: in Opera, the gate is the
  filename whitelist (item 2), not content hashes. A generated ROM
  presented under a whitelisted filename in the system directory is
  loaded as-is.** (Whether presenting one's own generated ROM under a
  genuine product filename is acceptable to users is a separate
  product/legal question and is not decided here.)
- **Separate local gate (not the core):** the `opera-test-harness`
  `--font` staging (`_stage_rom`, `FONT_ROMS[]` with size+CRC32 per
  entry, present in both the r13 and base harness builds) rejects the
  generated ROM before the core sees it: run R1 failed immediately with
  "font ROM basename matched … but content did not match the known
  size/crc32" (size matched; CRC did not), exit 1, zero frames
  (log `03_R1.txt`). Anyone testing via harness `--font` will hit this;
  the system-directory route used in R3/R5b is the core-faithful path.
  RetroArch itself lists fonts by filename existence only
  (`set_font_values`, `libretro_core_options.c`); RetroArch could not
  be run here (missing `libjack.so.0`, inventory above), so frontend
  behaviour beyond the core is **NOT_ATTEMPTED** via RetroArch itself.

## Item 4 — 5DO (unmodified): acceptance PROVEN, equivalence BLOCKED

All runs with the unmodified 5DO 1.27.0 CLI (`FiveDo.Cli run`, headless;
logs `05_5do_cli_help.txt`, `06_5do_runs.txt`, runs `F1`–`F5`):

- `--bios2` accepts the generated ROM path with no error and completes
  10,000 frames; the run summary prints a `bios2:` MD5 line for whatever
  file was given (generated, garbage, and genuine alike). No rejection,
  warning, or CRC failure is reported for unknown content.
- `bios info` metadata, however, distinguishes sharply: the genuine
  image is recognised as a secondary Kanji font ROM; the generated ROM
  is reported as an *unrecognized* 1 MB BIOS image with metadata
  inferred from the filename (logs `07_…`, `08_…`, `10_…`; values for
  the genuine image are in the local logs only and are not reproduced
  here). Renaming the generated file to a genuine filename does not
  change its classification (run F5).
- Guest-visible behaviour on the tested Japanese disc (oss-BIOS +
  disc, 10,000 frames, deterministic on repeat): frames with the
  generated ROM2 are **identical** to frames with no `--bios2` and to
  frames with an all-zero 1 MiB `--bios2` (same frame hashes at frames
  3,000 and 10,000), whereas the genuine ROM2 produces a measurably
  different run (different frame hash; CLIO-read trace divergence
  begins around frame 99; the frame-10,000 capture differs only in
  fade-phase timing of an FMV scene, not in any text content).
  Two mechanisms could explain this and the available traces do not
  distinguish them: (a) 5DO maps `--bios2` bytes into the guest only
  for recognised images, or (b) 5DO maps the bytes but the disc OS's
  ROM2-presence/platform probing takes the "absent" path for the
  generated image (e.g. zero management prefix, item 1). Either way:
  **the generated ROM2 does not produce genuine-equivalent guest-visible
  behaviour in 5DO on this title, and ROM2 glyph rendering in 5DO is
  not proven.** No 5DO binary modification was made or attempted.

## Item 5 — Glyph rendering in a retail game: BLOCKED

- On Opera (both builds above, oss-BIOS and Opera Boot ROM1), the
  tested Japanese disc's first 10,000 frames — including a Japanese
  text screen (intro subtitle text) — are **byte-identical screenshots**
  across {no ROM2, generated ROM2, genuine ROM2}. The Japanese text
  visible in that window is therefore disc-resident (FMV-burned or
  disc-supplied font data), not ROM2-sourced. The same holds on 5DO
  (item 4): no text difference between variants.
- Precise blocker: no title/screen available locally is known to render
  text through the Portfolio Kanji font path from ROM2 within the
  tested window, so there is no observable that distinguishes
  "generated glyphs rendered" from "disc text rendered". Proving
  rendering needs either a ROM2-exercising title/screen (Owner to
  identify/provide) or item 6's homebrew. This item is **BLOCKED**, not
  failed: the load/mapping paths (items 2–4) are proven, but pixel-level
  glyph rendering from the generated ROM2 was not observed on any
  emulator.

## Item 6 — Homebrew verification program: BLOCKED

Assessed in Round 9 and not built then (log `11_homebrew_assess.txt`); a GCC probe binary was built in Round 10 (see addendum below) but disc boot remains BLOCKED:

- BiosDevKit (`b9fa8e6`) is BIOS-contract validation tooling (Rust CLI,
  synthetic JSON examples, trace comparison). It provides no 3DO
  application SDK: no Portfolio headers/libraries, no disc-image
  builder, no font/SVC font API bindings.
- The Portfolio research tree's example Kanji viewer
  (`Kanji_FontViewer`, `ktextbox.c`: JFNT header struct, `KsjisToiCode`,
  `KankToiCode`) is exactly the API a verification program would call,
  but building Portfolio components requires the original proprietary
  ARM toolchain (`/opera/arm1.61/armcc` etc. per `GNUmakefile.master`
  in that tree), which is not present. A modern `arm-none-eabi-gcc`
  (13.2.1) is installed, but without SDK folio libraries and a
  loader-compatible disc builder there is no end-to-end runnable path
  within a bounded effort. Building one is a separate project, not a
  test tweak.
- Precise unblockers: a working open 3DO homebrew SDK path (compiler +
  folio libs + disc builder), or an Owner-provided ROM2-exercising
  retail title/screen (item 5).

## Item 7 — ANVIL ROM2: NOT_ATTEMPTED

No ANVIL configuration was run (no ANVIL BIOS/title combination was
attempted). Code-level note only: Opera decodes the same selected ROM
buffer at its ANVIL window (`opera_arm.c`, item 2), and the generated
ROM's JFNT header fields equal the genuine ANVIL image's (item 1). The
ANVIL guest base (`0x03800000` in Portfolio) translation and any ANVIL
platform probing are untested. **NOT_ATTEMPTED(no Anvil run performed)**.

## Item 8 — oss-BIOS + Shinonome ROM2 combination boots: PROVEN (limited scope)

- Opera-r13 (modified): oss-BIOS + generated ROM2 (R3) boots the
  Japanese disc to its intro video and reaches frame 10,000, exit 0;
  identical frames to the no-ROM2 and genuine-ROM2 runs (item 5).
  oss-BIOS alone (R2) also boots identically, i.e. the combination does
  not regress boot on this title.
- 5DO (unmodified): oss-BIOS + generated `--bios2` boots the same disc
  to frame 10,000, exit 0 (F1).
- Scope limit: "boots to intro" only. Gameplay beyond the intro window,
  ROM2-sourced text, save/NVRAM interaction, and Japanese UI screens
  that might use ROM2 were not reached or not distinguishable
  (item 5 BLOCKED). The oss-BIOS itself never reads ROM2 (it is a boot
  ROM; ROM2 is consumed by disc-resident Portfolio code), which is why
  boot succeeds with or without a font ROM present.

## Item 9 — Real hardware: NOT_ATTEMPTED

No 3DO hardware was available or used. All results above are emulator
results (labelled per build) plus host-side file parsing. In
particular: CLIO bank-switch behaviour, ROM2 electrical/timing
behaviour, ANVIL addressing, and glyph rendering by retail software on
hardware remain entirely unverified. **Hardware verification must not
be inferred from this report.**

## Conclusions

1. **CRC constraint (Opera):** resolved at code level for the inspected
   builds — the core has no content-hash gate for ROM2; the filename
   whitelist in the system directory is the only gate. The CRC gate
   that bites in practice is in the local test harness's `--font`
   staging, not in the core and not (by code inspection) in
   RetroArch's font listing. 5DO likewise accepts an unrecognized
   `--bios2` file without error at the CLI level, but its guest-visible
   equivalence to a genuine ROM2 was not achieved on the tested title
   (item 4).
2. **Structure:** the generated ROM's JFNT header is field-for-field
   equal to the genuine reference header (functional comparison), and
   the artifact rebuilds byte-identically from `4359d01` sources.
3. **Runtime:** loading/banking paths are proven on Opera (both
   labelled builds) and CLI acceptance is proven on unmodified 5DO.
   **Glyph rendering from ROM2 inside running software is not proven
   anywhere yet** — the tested title does not exercise that path in
   the tested window, and no bootable homebrew disc path exists locally (items 5–6, Round-10 addendum).

## Round 10 addendum (CR09-12)

### Compatibility matrix status

Load = emulator accepts/maps the ROM2 image; Rendering = ROM2 glyphs
proven on screen. Genuine media were used read-only and are never
reproduced here.

| Combination | Load | Rendering |
|---|---|---|
| Opera (r13, modified) x genuine BIOS x genuine Kanji ROM | PROVEN (prior R4) | BLOCKED (disc text disc-resident, item 5) |
| Opera (r13, modified) x genuine BIOS x Shinonome ROM | NOT_ATTEMPTED this round | BLOCKED (same observable absent) |
| Opera (r13, modified) x oss-BIOS x genuine Kanji ROM | NOT_ATTEMPTED this round | BLOCKED (same observable absent) |
| Opera (r13, modified) x oss-BIOS x Shinonome ROM | PROVEN (prior R3) | BLOCKED (item 5) |
| Opera (opera-base, near-upstream) x built-in Opera Boot ROM1 x Shinonome ROM | PROVEN load (prior R5b; ROM1 is the built-in Boot ROM, **not** oss-BIOS — corrected Round 11) | BLOCKED (item 5) |
| 5DO 1.27.0 (unmodified) x oss-BIOS x genuine Kanji ROM | PROVEN mapped+consumed (trace divergence, item 4) | BLOCKED (no text difference; disc-resident) |
| 5DO 1.27.0 (unmodified) x oss-BIOS x Shinonome ROM | CLI-accepted; guest effect BLOCKED (item 4) | BLOCKED |
| 5DO x ROM2 absent (negative control) | n/a | identical frames to Shinonome case (item 4) |

### 5DO root-cause hypothesis evaluation

| Hypothesis | Verdict | Evidence |
|---|---|---|
| CLI arg not propagated to load path | REFUTED | genuine `--bios2` changes CLIO trace + frame hash (item 4); run summary prints the supplied file's MD5 |
| ROM2 mapping globally invalid in 5DO | REFUTED for genuine images | genuine image is mapped and consumed (trace divergence ~frame 99) |
| Disc title never uses ROM2 in tested window | REFUTED as sole cause | genuine ROM2 measurably changes the run; but its visible text is still disc-resident (no text diff) |
| Content-based recognition gate (5DO and/or guest probing of the ROM management prefix) | SUPPORTED, exact byte condition undetermined | `bios info` classifies the generated image "unrecognized" (filename rename does not help, F5); generated prefix before the JFNT chunk is zero-filled by construction, unlike a retail management prefix. Identifying the exact recognised bytes would require analysing genuine ROM prefix bytes, which are not reproduced in this repository by policy |
| Byte-order mismatch | NOT SUPPORTED | same generated bytes load and parse correctly in Opera (items 1-3); 5DO `bios info` size/kanji classification works |

### Homebrew (CR09-13, Round 10)

A GCC-built (arm-none-eabi-gcc 13.2.1, `-march=armv4`) freestanding
probe now exists in `tools/homebrew-kanji/`: it builds to a 152-byte
flat binary and passes `tools/check_isa.py` (no ARMv4-only
instructions). Booting it remains BLOCKED at the 3DO disc-image /
Portfolio executable step (no SDK or disc builder available; see
that directory's README). No emulator result is claimed for it.

## Round 11 addendum (CR10-05/06): evidence binding, state separation, 5DO root cause

### Per-run evidence binding (CR10-05)

Each prior run is bound to its exact configuration; evidence from one
configuration is never reused for another. Disc media ID is anonymised
as DISC-A (the same read-only retail disc in all runs below);
full paths/commands live only in the local evidence logs.

| Run | Emulator (build) | Modified? | ROM1 | ROM2 | Frames | Exit | Observed |
|---|---|---|---|---|---|---|---|
| R1 | Opera r13 core+harness | yes | oss-BIOS | generated via harness `--font` | 0 (rejected at staging) | 1 | harness CRC staging gate rejects generated ROM |
| R2 | Opera r13 | yes | oss-BIOS | absent | 10,000 | 0 | boots; baseline |
| R3 | Opera r13 | yes | oss-BIOS | generated (system-dir placement + core option) | 10,000 | 0 | core logs FONT ROM load; boot to intro |
| R4 | Opera r13 | yes | oss-BIOS | genuine | 10,000 | 0 | loads via harness staging |
| R5b | Opera-base (near-upstream) | ROM2 path unmodified | **built-in Opera Boot ROM1** | generated (system-dir) | 3,000 | 0 | FONT ROM load proven on near-upstream core; oss-BIOS ROM1 combo NOT run here (harness table limitation) |
| F1 | 5DO 1.27.0 (unmodified) | no | oss-BIOS | generated (`--bios2`) | 10,000 | 0 | CLI accepts; frames identical to F2 |
| F2 | 5DO 1.27.0 | no | oss-BIOS | absent | 10,000 | 0 | negative control |
| F3 | 5DO 1.27.0 | no | oss-BIOS | genuine (`--bios2`) | 10,000 | 0 | frames/trace diverge from F1/F2 (genuine consumed) |
| F5 | 5DO 1.27.0 | no | oss-BIOS | generated renamed to genuine filename | 10,000 | 0 | still "unrecognized" — filename is not the gate |
| R11-V1 | 5DO 1.27.0 | no | oss-BIOS | generated + synthesized minimal management header (local experiment, not a product artifact) | 10,000 | 0 | frame@10000 hash equals F3 (genuine), differs from F1/F2 |

### State separation (CR10-06)

States below are tracked independently; no state implies the next.

| Combination | FILE_ACCEPTED | METADATA_RECOGNIZED | GUEST_MAPPED | GUEST_READ_VERIFIED | GLYPH_DECODED | GLYPH_RENDERED | GAMEPLAY_VERIFIED |
|---|---|---|---|---|---|---|---|
| Opera x oss-BIOS x Shinonome | yes | n/a (core filename whitelist) | yes (load log) | indirect (boot) | no | no | no |
| Opera-base x Boot ROM1 x Shinonome | yes | n/a | yes | indirect | no | no | no |
| 5DO x oss-BIOS x Shinonome (official) | yes (CLI) | **no** ("unrecognized 1MB BIOS") | no evidence | no | no | no | no |
| 5DO x oss-BIOS x Shinonome+mgmt-header (experimental) | yes | **yes** (Secondary, "volume-header signature") | yes (guest divergence matches genuine) | indirect (frame equivalence on tested title) | no | no | no |
| 5DO x oss-BIOS x genuine | yes | yes | yes | indirect | no | no (text disc-resident) | no |

### 5DO root cause (Round 11, CR10-06)

Structural comparison of the 132-byte prefix before the JFNT chunk
(offsets/field sizes only; no genuine data reproduced): the genuine
images carry a sparse management/volume header — sync-pattern words
at 0x00/0x04, an ASCII `rom2` tag at 0x28, and a few size/flag words —
while the generated image has an all-zero prefix. Experiment
(R11-V1, local only): adding just the two sync words and the `rom2`
tag (all other prefix bytes zero, JFNT/glyph bytes unchanged) makes
5DO classify the image as a secondary Kanji ROM ("volume-header
signature") and makes guest frame@10000 identical to the genuine-ROM
run (truncated capture SHA-256 `a6b3ec2128939714…`, vs `03eda8cf…` for
the headerless generated ROM; frame@3000 identical in all runs).
Conclusion: **the missing management-header signature was the
recognition gate**; 5DO and/or the guest platform probe maps ROM2
only for signature-carrying images. Exact remaining prefix-field
semantics (size/flag words beyond the signature) were not needed for
recognition in this experiment and remain undetermined.

Adoption note: the builder gained an experimental, default-off
`--management-header` flag writing exactly that minimal signature
(sync words + `rom2`, own values only). Enabling it for the official
image changes pre-JFNT bytes and thus the ROM SHA-256, so it requires
the hash-change record and Owner adjudication (CR09-01); it is not
enabled in the official Makefile path. This is format interop
(same status as the JFNT magic), not a claim of genuine identity:
the image remains recognisably "unrecognized" as a specific retail
image in 5DO metadata, and no genuine hash/name/data is copied.

## Round 12 addendum (CR11-11/12): Opera regression + 5DO guest-read search

- **Opera (r13, modified) x oss-BIOS x management-header ROM:**
  loads (`loaded FONT ROM`), 10,000 frames, final frame hash
  identical to the headerless generated-ROM run R3 — no Opera
  regression from the prefix bytes (JFNT chunk unchanged).
- **5DO guest-read search (negative):** VRAM dumps (2 MiB at guest
  `0x04000000`, 10,000 frames) from runs with the management-header
  ROM and with the genuine ROM were searched for ROM glyph patterns
  (4bpp slot bitmaps from both ROMs). Neither dump contains glyph
  patterns from either ROM (sampled slots), i.e. in the tested
  window the disc does not copy ROM2 glyphs into VRAM — consistent
  with disc-resident text. `GUEST_READ_PROVEN` therefore remains
  unachieved by direct pattern evidence; the Round-11 frame-
  equivalence result (headered generated ROM matching the genuine
  run) remains the strongest indirect evidence that the guest
  platform probe path is taken. No rendering claim is made.

## What would unblock the remaining items

- Item 5: a retail title/screen known to render via the Portfolio
  Kanji font (ROM2) path, identified by the Owner, run read-only in
  Opera/5DO with A/B captures (no ROM2 vs generated vs genuine). Or a
  longer scripted session of the current title reaching any
  ROM2-rendered UI text, if such screens exist.
- Item 6: a buildable open 3DO homebrew path (SDK + disc builder), or
  acceptance of a larger bare-metal verification-disc project.
- Item 7: an ANVIL BIOS/title configuration to run.
- Item 9: physical hardware (outside emulator scope).

## Evidence index (local only, not committed)

Under `/tmp/opencode/kanji-runtime/`:

- `logs/00_inventory.txt` — environment inventory
- `logs/01_opera_code_audit.txt` — scoped Opera greps (both trees)
- `logs/02_parse_roms.txt`, `03_jfnt_field_compare.txt` — ROM parses (item 1)
- `logs/03_R1.txt`, `04_opera_runs_R2R5.txt` — Opera harness runs R1–R5b
- `logs/05_5do_cli_help.txt`, `06_5do_runs.txt`, `07_…10_…` — 5DO runs F1–F5 and `bios info`
- `logs/11_homebrew_assess.txt` — BiosDevKit/Portfolio assessment (item 6)
- `logs/12_rebuild.txt` — builder rebuild at `4359d01`, byte-identical
- `scripts/` — the scripts named above; `runs/` — per-run logs/metrics/screenshots

Emulator-vs-hardware separation: every runtime claim above names its
emulator build (modified or not). No hardware claim is made anywhere in
this report.
