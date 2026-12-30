# Kanji ROM (ROM2) runtime compatibility: Opera / 5DO investigation (CR-08)

## Phase 5 current status (READ FIRST)

The current product ROM is the standard-tree file, SHA-256
`87b8aa3a44a6503a2d8ca71985a2d5007e3158e32e4e16090446a8e0f3910c58`,
1 MiB. It byte-compares identical to the exact standard-tree candidate
used in Phase 4 BVR. It has a DiscLabel + generic ROM2 volume ID,
1-byte blocks, four 128-byte tail pages for public example
System/Graphics/Fonts/Kanji16.4, final file avatar at JFNT 0x84; the
JFNT chunk `[0x84, 0x84+0xE1E7F)` (925,311 bytes) is unchanged from
the previous product.

The statements below that describe an "official headerless" ROM are
**historical / pre-tree** artifacts. They are not reinterpreted as
results on the new artifact; they describe the earlier headerless image.

Current scoped verdicts (no full-game claim):

- Opera unit-5 mount and target open: fail/succeed/fail
  (Baseline/Variant/Reversal).
- 5DO `KLoadFont Failed` counts: 1129→0→1129; variant frame exactly
  matches the stock-control frame.
- These support mount/open/font loading and the tested display only.
- Direct `ReadDiskStream` return/seek/size/JFNT header-arrival and
  M9/M10 continued gameplay remain **unverified**.
- Full game compatibility: **NOT_ESTABLISHED**.
- Real hardware: not attempted (`HARDWARE_UNVERIFIED`).

Status: investigation report for PR #6 (base `4359d01`, Shinonome Kanji ROM
source; generated-ROM SHA-256 re-verified unchanged at the integrated
HEAD and its successor, `19b20e8a20158c62d66d0b5e18d3b0b526803a5d43a5c7195ce424ff718a61d2`). Evidence-based classification of what runs today in emulators.
Nothing in this report is a hardware result: **real 3DO hardware was not
used (`HARDWARE_UNVERIFIED`)**, and no result below should be read as
verification on hardware.

This report supplements `KANJI.md`. It records, per test item, a verdict of
**PROVEN**, **BLOCKED(reason)**, or **NOT_ATTEMPTED(reason)**, with pointers
to local evidence logs. Evidence logs and scripts are kept outside the
repository in a local evidence directory outside the repo (logs/, scripts/, runs/);
they are not part of this commit. Emulator binaries, retail media, and the
generated Kanji ROM are likewise local-only and are never committed.

## Emulator labelling (read this first)

Results from different emulator builds are **not** interchangeable, and are
labelled throughout as:

| Label | Build | Modification status |
| --- | --- | --- |
| Opera-base | `opera_libretro.so` + `opera-test-harness` from the local `opera-base` tree at `805ac21` | Upstream plus exactly one commit (`805ac21`, +13 lines in `libopera/opera_bios.c`) adding an OSS-BIOS registry entry for ROM1. The ROM2/font load path is unchanged from its parent. Called "unmodified" only in that narrow, ROM2-specific sense (same convention as `REPLAY3DO-HANDOFF.md`). |
| Opera-r13 | core + harness from the local `opera-r13` tree at `7693603` | **Modified**: trace hooks and ROM1 BIOS name/size validation on top of `805ac21`. The font/ROM2 code paths (`opera_lr_opts.c` font functions, `opera_mem.c`, `opera_clio.c`, `FONTS[]`) have no diff versus `805ac21` (verified by grep of the diff), but the binary as a whole is modified, so results are labelled modified. |
| 5DO | `FiveDo` / `FiveDo.Cli` (local 5DO installation), version 1.27.0 | **Unmodified** vendor release binary. No patching of any kind was applied. |

Any experiment that bypasses a local tool's own checks is flagged inline
where it happens. No CRC was spoofed, and no modified-emulator result is
presented as an unmodified-emulator result.

## Environment inventory (local, as found)

| Item | Found | Runnable headless? |
| --- | --- | --- |
| 5DO 1.27.0 (`FiveDo`, `FiveDo.Cli`) | local 5DO installation | Yes: `FiveDo.Cli` runs `run`/`trace`/`bios` subcommands without a display (exit 0). `xvfb-run` also available. |
| Opera (r13 modified; base near-upstream) | local Opera work trees (libretro core `.so` + test harness) | Yes: harness is headless by design (frames + PNG screenshots). |
| RetroArch | `/usr/local/bin/retroarch` | **No**: fails to start (`libjack.so.0` missing). Not used; the harness drives the same libretro core. |
| Shinonome Kanji ROM (generated, this project) | `shinonome` worktree `build/kanji-font/kanji-rom.bin` (1 MiB) | Rebuilt from `4359d01` sources during this investigation; byte-identical to the existing artifact (see item 1). |
| oss-3do-bios (this project) | `shinonome` worktree `build/oss-3do-bios.bin` (1 MiB) | Used as ROM1 in the runs below. |
| Anonymous stock/reference control Kanji ROM (local only) | Two stock images present locally; no identifiers, hashes or paths recorded here | Read-only functional comparison only (item 1) and local emulator runs. Never copied into the repo; no hashes, glyphs, or strings from it appear in this report. |
| Retail game media | Japanese retail title, anonymised as MEDIA-C (used read-only; no title or path recorded here) | Booted in both emulators (items 5, 8). |
| BiosDevKit | local BiosDevKit checkout at `b9fa8e6` | Validation tooling only; not a 3DO application SDK (item 6). |
| ARM toolchain | `arm-none-eabi-gcc` 13.2.1 (locally installed toolchain) | Present, but no Portfolio SDK libraries (item 6). |

## Summary table

| # | Item | Verdict |
| --- | --- | --- |
| 1 | Official headerless ROM JFNT structure vs anonymous stock/reference control (functional fields only) | **PROVEN** |
| 2 | Opera core: ROM2 banking/mapping + loads generated ROM2 from system directory | **PROVEN** (labelled builds, see below) |
| 3 | Opera CRC/hash whitelist on Kanji ROM | **PROVEN absent in the core**; local test-harness staging **BLOCKED** generated ROM (separate gate, see below) |
| 4 | 5DO (unmodified): accepts `--bios2` generated ROM | Acceptance **PROVEN**; recognition/guest-equivalence **BLOCKED** (see below) |
| 5 | Glyph rendering from ROM2 in a retail game | **BLOCKED** (no ROM2-exercising screen found in the tested title/window) |
| 6 | Homebrew ROM2/JFNT verification program | Direct-read **PROVEN** on modified Opera r13 and unmodified 5DO 1.27.0 (Round 13/14 v5); Portfolio font API **BLOCKED** (no usable SDK path) |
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
- **All 33 JFNT header fields are equal to the anonymous
  stock/reference control's** fields (both control images give the same
  header). Comparison was functional-fields-only: no glyph bytes, hashes,
  or strings of the control were extracted or are reproduced here.
- Aggregate slot occupancy also matches the control images: 157/159
  half-width and 6,876/7,148 full-width slots are non-zero (the all-zero
  remainder matches: 2 half-width incl. blank/reserved, 272 full-width).
  (The builder's "7,035 included" counter counts stored glyphs including
  at least one all-zero glyph such as a blank; the non-zero-slot count
  above is a parse observation, not a builder claim.)
- Known structural difference: the 132-byte management prefix before the
  JFNT chunk is all-zero in the official headerless ROM, whereas the
  anonymous stock/reference control carries a non-zero management prefix
  (27 non-zero bytes observed in aggregate). Whether any retail runtime
  code checks those prefix bytes was **not** determined; see item 4 for
  an indirect observation. The copyright-area tail after the bitmaps
  necessarily differs (different font provenance string).
- Scope: this is host-side JFNT structure equality only; it is not a
  management-header signature result and not proof of guest JFNT reads
  or glyph rendering (see Round 13 addendum).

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
  registry (three retail font filenames withheld here; `opera_bios.c`
  FONTS table, and `opera_lr_opts_get_font` `strcmp` loop). The file
  must exist in the frontend system directory
  (`read_file_from_system_directory`).

Runtime runs (log `04_opera_runs_R2R5.txt`, runs under `runs/`):

- **R3 (Opera-r13, modified build)**: oss-BIOS ROM1 + official
  headerless ROM pre-placed in the harness system directory under a
  whitelisted filename (withheld here), selected with core option
  `opera_font`. Core log: `loaded FONT ROM`; 10,000 frames completed,
  exit 0. (The harness `--font` staging path was deliberately not used;
  see item 3 for why, and for the labelled nature of this experiment:
  this is the same system-directory mechanism RetroArch uses, driven
  through the harness's persistent work directory.)
- **R5b (Opera-base, near-upstream)**: built-in Opera Boot ROM1 +
  official headerless ROM as above. Core log: `loaded FONT ROM`;
  3,000 frames, exit 0. This proves the load path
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
  whitelisted retail filename is acceptable to users is a separate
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

- `--bios2` accepts the official headerless ROM path with no error and
  completes 10,000 frames; the run summary prints a `bios2:` MD5 line
  for whatever file was given (generated, garbage, and anonymous
  stock/reference control alike). No rejection, warning, or CRC failure
  is reported for unknown content.
- `bios info` metadata, however, distinguishes sharply: the anonymous
  stock/reference control image is recognised as a secondary Kanji font
  ROM; the official headerless ROM is reported as an *unrecognized* 1 MB
  BIOS image with metadata inferred from the filename (logs `07_…`,
  `08_…`, `10_…`; control values are in the local logs only and are not
  reproduced here). Renaming the generated file to a stock filename
  (withheld) does not change its classification (run F5). **"Secondary"
  here is 5DO's management-header volume classification (Round-11/13
  ablation in `KANJI_RUNTIME_ROUND13.md`), not proof that guest code
  parsed the JFNT chunk or read/rendered a glyph.**
- Guest-visible behaviour on the tested Japanese disc (oss-BIOS +
  disc, 10,000 frames, deterministic on repeat): frames with the
  official headerless ROM2 are **identical** to frames with no `--bios2`
  and to frames with an all-zero 1 MiB `--bios2` (same frame hashes at
  frames 3,000 and 10,000), whereas the anonymous stock/reference
  control produces a measurably different run (different frame hash;
  CLIO-read trace divergence begins around frame 99; the frame-10,000
  capture differs only in fade-phase timing of an FMV scene, not in any
  text content). Two mechanisms could explain this and the available
  traces do not distinguish them: (a) 5DO maps `--bios2` bytes into the
  guest only for recognised images, or (b) 5DO maps the bytes but the
  disc OS's ROM2-presence/platform probing takes the "absent" path for
  the headerless image (e.g. zero management prefix, item 1). Either
  way: **the official headerless ROM2 does not produce
  stock-equivalent guest-visible behaviour in 5DO on this title, and
  ROM2 JFNT read/glyph rendering in 5DO is not proven.** No 5DO binary
  modification was made or attempted.

## Item 5 — Glyph rendering in a retail game: BLOCKED

- On Opera (both builds above, oss-BIOS and Opera Boot ROM1), the
  tested Japanese disc's first 10,000 frames — including a Japanese
  text screen (intro subtitle text) — are **byte-identical screenshots**
  across {no-ROM2, official headerless ROM2, anonymous
  stock/reference control}. The Japanese text visible in that window
  is therefore disc-resident (FMV-burned or disc-supplied font data),
  not ROM2-sourced. The same holds on 5DO (item 4): no text difference
  between variants.
- Precise blocker: no title/screen available locally is known to render
  text through the Portfolio Kanji font path from ROM2 within the
  tested window, so there is no observable that distinguishes
  "generated glyphs rendered" from "disc text rendered". Proving
  rendering via the Portfolio API needs either a ROM2-exercising
  title/screen (Owner to identify/provide) or item 6's homebrew. This
  item is **BLOCKED**, not failed: the load/mapping paths (items 2–4)
  are proven, but pixel-level glyph rendering via the Portfolio font
  API was not observed on any emulator. The Round-13/14 causal proof is
  a separate **direct-read** homebrew result on modified Opera r13
  and unmodified 5DO 1.27.0 (`KANJI_RUNTIME_ROUND13.md`,
  `tools/homebrew-kanji/README.md`), not a retail-title or
  Portfolio-API result.

## Item 6 — Homebrew verification program: direct-read PROVEN; Portfolio API BLOCKED

Assessed in Round 9 and not built then (log `11_homebrew_assess.txt`);
a GCC probe binary was built in Round 10 (see addendum below). The
CR13-03/04 hardened v5 probe subsequently booted on modified Opera r13
(Round 13) and unmodified 5DO 1.27.0 (Round 14) via direct ROM2 reads
with the official headerless ROM; the Portfolio SDK/API path remains
BLOCKED:

- BiosDevKit (`b9fa8e6`) is BIOS-contract validation tooling (Rust CLI,
  synthetic JSON examples, trace comparison). It provides no 3DO
  application SDK: no Portfolio headers/libraries, no disc-image
  builder, no font/SVC font API bindings.
- The Portfolio research tree's example Kanji viewer
  (`Kanji_FontViewer`, `ktextbox.c`: JFNT header struct, `KsjisToiCode`,
  `KankToiCode`) is an application-side JFNT example rather than an OS
  folio API (see below), and building Portfolio components requires the
  original proprietary ARM toolchain (`/opera/arm1.61/armcc` etc. per `GNUmakefile.master`
  in that tree), which is not present. A modern `arm-none-eabi-gcc`
  (13.2.1) is installed, but without SDK folio libraries and a
  loader-compatible disc builder there is no end-to-end runnable path
  within a bounded effort. Building one is a separate project, not a
  test tweak.
- Portfolio API blocker detail (worker report, code-level): the
  Graphics folio default font is **not** a JFNT ROM2 font, and the
  `lib3DO` font path consumes disc-resident `.font` data; `KTextBox`
  is an application-side example using JFNT, not an OS folio. The ROM2
  device is exposed as a `/rom2` volume only if DiscLabel/root metadata
  mounts: the official headerless ROM has no valid volume prefix, while
  the experimental minimal management header lacks block/root/file
  records and still cannot expose `Kanji16.4`. This is a concrete
  Portfolio-path blocker, distinct from the v5 probe's proven direct
  ADBIO/JFNT reads, which bypass `/rom2` and the folios entirely.
- Portfolio font API status from evidence present: **BLOCKED /
  NOT_ATTEMPTED** (no Portfolio headers/folio libraries or SDK build
  path); the v5 homebrew probe bypasses the Portfolio API and performs
  direct ROM2 reads on both labelled emulators. No Portfolio API run is
  claimed. No header adoption or ROM hash change follows from this.
- Precise unblockers: a working open 3DO homebrew SDK path (compiler +
  folio libs + disc builder), or an Owner-provided ROM2-exercising
  retail title/screen (item 5).

## Item 7 — ANVIL ROM2: NOT_ATTEMPTED

No ANVIL configuration was run (no ANVIL BIOS/title combination was
attempted). Code-level note only: Opera decodes the same selected ROM
buffer at its ANVIL window (`opera_arm.c`, item 2), and the generated
ROM's JFNT header fields equal those of the anonymous
stock/reference control (item 1). The ANVIL guest base
(`0x03800000` in Portfolio) translation and any ANVIL
platform probing are untested. **NOT_ATTEMPTED(no Anvil run performed)**.

## Item 8 — oss-BIOS + Shinonome ROM2 combination boots: PROVEN (limited scope)

- Opera-r13 (modified): oss-BIOS + official headerless ROM2 (R3) boots
  the Japanese disc to its intro video and reaches frame 10,000, exit 0;
  identical frames to the no-ROM2 and anonymous stock/reference control
  runs (item 5).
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
   equivalence to an anonymous stock/reference control ROM2 was not
   achieved on the tested title (item 4).
2. **Structure:** the official headerless ROM's JFNT header is
   field-for-field equal to the anonymous stock/reference control's
   (functional comparison), and the artifact rebuilds byte-identically
   from `4359d01` sources. This is JFNT structure only, not
   management-header signature equivalence or guest read proof.
3. **Runtime:** loading/banking paths are proven on Opera (both
   labelled builds) and CLI acceptance is proven on unmodified 5DO.
   **Glyph rendering from ROM2 via the Portfolio font API in retail
   software is not proven** — the tested title does not exercise that
   path in the tested window and no Portfolio SDK path exists locally
   (items 5–6, Round-10 addendum). Direct-read rendering by homebrew
   guest code is proven separately on modified Opera r13 and unmodified
   5DO 1.27.0 (Round-13/14 addenda and `KANJI_RUNTIME_ROUND13.md`);
   5DO "Secondary" on retail media remains management-header
   classification only.

## Round 10 addendum (CR09-12)

### Compatibility matrix status

Load = emulator accepts/maps the ROM2 image; Rendering = ROM2 glyphs
proven on screen in a retail title via the Portfolio font API. Stock
controls were used read-only and are anonymised (no identifiers,
hashes, paths or title names reproduced here).

| Combination | Load | Rendering |
|---|---|---|
| Opera (r13, modified) x stock/reference BIOS x anonymous stock/reference control ROM | PROVEN (prior R4) | BLOCKED (disc text disc-resident, item 5) |
| Opera (r13, modified) x stock/reference BIOS x official headerless ROM | NOT_ATTEMPTED this round | BLOCKED (same observable absent) |
| Opera (r13, modified) x oss-BIOS x anonymous stock/reference control ROM | NOT_ATTEMPTED this round | BLOCKED (same observable absent) |
| Opera (r13, modified) x oss-BIOS x official headerless ROM | PROVEN (prior R3) | BLOCKED (item 5) |
| Opera (opera-base, near-upstream) x built-in Opera Boot ROM1 x official headerless ROM | PROVEN load (prior R5b; ROM1 is the built-in Boot ROM, **not** oss-BIOS — corrected Round 11) | BLOCKED (item 5) |
| 5DO 1.27.0 (unmodified) x oss-BIOS x anonymous stock/reference control ROM | PROVEN mapped+consumed (trace divergence, item 4) | BLOCKED (no text difference; disc-resident) |
| 5DO 1.27.0 (unmodified) x oss-BIOS x official headerless ROM | CLI-accepted; guest effect BLOCKED (item 4) | BLOCKED |
| 5DO x ROM2 absent (negative control) | n/a | identical frames to official headerless case (item 4) |

### 5DO root-cause hypothesis evaluation

| Hypothesis | Verdict | Evidence |
|---|---|---|
| CLI arg not propagated to load path | REFUTED | anonymous stock/reference control `--bios2` changes CLIO trace + frame hash (item 4); run summary prints the supplied file's MD5 |
| ROM2 mapping globally invalid in 5DO | REFUTED for stock/reference control images | control image is mapped and consumed (trace divergence ~frame 99) |
| Disc title never uses ROM2 in tested window | REFUTED as sole cause | anonymous stock/reference control measurably changes the run; but its visible text is still disc-resident (no text diff) |
| Content-based recognition gate (5DO volume-header classification and/or guest probing of the ROM management prefix) | SUPPORTED, exact byte condition undetermined | `bios info` classifies the official headerless ROM "unrecognized" (filename rename does not help, F5); its prefix before the JFNT chunk is zero-filled by construction, unlike a stock management prefix. Identifying the exact recognised bytes would require analysing control prefix bytes, which are not reproduced in this repository by policy |
| Byte-order mismatch | NOT SUPPORTED | same generated bytes load and parse correctly in Opera (items 1-3); 5DO `bios info` size/kanji classification works |

### Homebrew (CR09-13, Round 10)

A GCC-built (arm-none-eabi-gcc 13.2.1, `-march=armv4`) freestanding
probe now exists in `tools/homebrew-kanji/`: it builds to a 152-byte
flat binary and passes `tools/check_isa.py` (no ARMv4-only
instructions). At Round 10 its boot remained BLOCKED at the 3DO
disc-image / Portfolio executable step; that historical status is
superseded by the Round-13 Opera and Round-14 5DO v5 direct-read boot
proofs (see Round 13 addendum and `KANJI_RUNTIME_ROUND13.md`).

## Round 11 addendum (CR10-05/06): evidence binding, state separation, 5DO root cause

### Per-run evidence binding (CR10-05)

Each prior run is bound to its exact configuration; evidence from one
configuration is never reused for another. Disc media ID is anonymised
as MEDIA-C (the same read-only retail disc in all runs below);
full paths/commands live only in the local evidence logs.

| Run | Emulator (build) | Modified? | ROM1 | ROM2 | Frames | Exit | Observed |
|---|---|---|---|---|---|---|---|
ROM2 roles: "official headerless" = (c), "management-header candidate"
= (d), "no-ROM2" = (a), and "control" = (f) (anonymous stock/reference
control); see `KANJI_RUNTIME_ROUND13.md`.

| Run | Emulator (build) | Modified? | ROM1 | ROM2 | Frames | Exit | Observed |
|---|---|---|---|---|---|---|---|
| R1 | Opera r13 core+harness | yes | oss-BIOS | official headerless via harness `--font` | 0 (rejected at staging) | 1 | harness CRC staging gate rejects generated ROM |
| R2 | Opera r13 | yes | oss-BIOS | no-ROM2 | 10,000 | 0 | boots; baseline |
| R3 | Opera r13 | yes | oss-BIOS | official headerless (system-dir placement + core option) | 10,000 | 0 | core logs FONT ROM load; boot to intro |
| R4 | Opera r13 | yes | oss-BIOS | anonymous stock/reference control | 10,000 | 0 | loads via harness staging |
| R5b | Opera-base (near-upstream) | ROM2 path unmodified | **built-in Opera Boot ROM1** | official headerless (system-dir) | 3,000 | 0 | FONT ROM load proven on near-upstream core; oss-BIOS ROM1 combo NOT run here (harness table limitation) |
| F1 | 5DO 1.27.0 (unmodified) | no | oss-BIOS | official headerless (`--bios2`) | 10,000 | 0 | CLI accepts; frames identical to F2 |
| F2 | 5DO 1.27.0 | no | oss-BIOS | no-ROM2 | 10,000 | 0 | negative control |
| F3 | 5DO 1.27.0 | no | oss-BIOS | anonymous stock/reference control (`--bios2`) | 10,000 | 0 | frames/trace diverge from F1/F2 (control consumed) |
| F5 | 5DO 1.27.0 | no | oss-BIOS | official headerless renamed to a stock filename (withheld) | 10,000 | 0 | still "unrecognized" — filename is not the gate |
| R11-V1 | 5DO 1.27.0 | no | oss-BIOS | management-header experimental candidate (local experiment, not a product artifact) | 10,000 | 0 | frame@10000 hash equals F3 (anonymous stock/reference control), differs from F1/F2 |

### State separation (CR10-06)

States below are tracked independently; no state implies the next.

| Combination | FILE_ACCEPTED | METADATA_RECOGNIZED | GUEST_MAPPED | GUEST_READ_VERIFIED | GLYPH_DECODED | GLYPH_RENDERED | GAMEPLAY_VERIFIED |
|---|---|---|---|---|---|---|---|
| Opera x oss-BIOS x Shinonome | yes | n/a (core filename whitelist) | yes (load log) | indirect (boot) | no | no | no |
| Opera-base x Boot ROM1 x Shinonome | yes | n/a | yes | indirect | no | no | no |
| 5DO x oss-BIOS x official headerless ROM | yes (CLI) | **no** ("unrecognized 1MB BIOS") | no evidence | no | no | no | no |
| 5DO x oss-BIOS x management-header experimental candidate | yes | **yes** (Secondary, "volume-header signature" — management-header classification only, not JFNT proof) | indirect (guest divergence matches anonymous stock/reference control) | indirect (frame equivalence on tested title) | no | no | no |
| 5DO x oss-BIOS x anonymous stock/reference control | yes | yes (Secondary; management-header classification) | yes | indirect | no | no (text disc-resident) | no |

### 5DO root cause (Round 11, CR10-06)

Structural comparison of the 132-byte prefix before the JFNT chunk
(offsets/field sizes only; no control data reproduced): the anonymous
stock/reference controls carry a sparse management/volume header —
sync-pattern words at 0x00/0x04, an ASCII `rom2` tag at 0x28, and a
few size/flag words — while the official headerless ROM has an
all-zero prefix. Experiment (R11-V1, local only): adding just the two
sync words and the `rom2` tag (all other prefix bytes zero,
JFNT/glyph bytes unchanged) makes 5DO classify the image as a
secondary Kanji ROM ("volume-header signature") and makes guest
frame@10000 identical to the anonymous stock/reference control run
(truncated capture SHA-256 `a6b3ec2128939714…`, vs `03eda8cf…` for
the official headerless ROM; frame@3000 identical in all runs).
Conclusion: **the missing management-header signature was 5DO's
volume-header classification gate**, with indirect guest-visible path
divergence on MEDIA-C. Exact remaining prefix-field semantics
(size/flag words beyond the signature) were not needed for
classification in this experiment and remain undetermined. This is
**not** JFNT structure, guest JFNT read, or glyph rendering proof:
JFNT equality is a host-side parse (item 1), 5DO "Secondary" is
metadata classification (Round-13 ablation in
`KANJI_RUNTIME_ROUND13.md`), and guest JFNT read/render is proven
only for the Round-13 Opera homebrew direct-read scope.

Adoption note: the builder gained an experimental, default-off
`--management-header` flag writing exactly that minimal signature
(sync words + `rom2`, own values only). Enabling it for the official
image changes pre-JFNT bytes and thus the ROM SHA-256, so it requires
the hash-change record and Owner adjudication (CR09-01); it is not
enabled in the official Makefile path and **no formal header adoption
has occurred**. This is format interop (same status as the JFNT
magic), not a claim of stock identity: no control hash, name or data
is copied.

## Round 12 addendum (CR11-11/12): Opera regression + 5DO guest-read search

- **Opera (r13, modified) x oss-BIOS x management-header experimental
  candidate:** loads (`loaded FONT ROM`), 10,000 frames, final frame hash
  identical to the official headerless ROM run R3 — no Opera
  regression from the prefix bytes (JFNT chunk unchanged).
- **5DO guest-read search (negative):** VRAM dumps (2 MiB at guest
  `0x04000000`, 10,000 frames) from runs with the
  management-header experimental candidate and with the anonymous
  stock/reference control were searched for ROM glyph patterns (4bpp
  slot bitmaps from both ROMs). Neither dump contains glyph patterns
  from either ROM (sampled slots), i.e. in the tested window the disc
  does not copy ROM2 glyphs into VRAM — consistent with disc-resident
  text. `GUEST_READ_PROVEN` therefore remains unachieved by direct
  pattern evidence in this 5DO retail-title search; the Round-11
  frame-equivalence result (candidate matching the stock/reference
  control run) remains the strongest indirect evidence that the guest
  platform probe path is taken. No rendering claim is made here; the
  separate Round-13 Opera homebrew direct-read proof does not change
  this 5DO/retail-title scope (Round-14 v5 5DO homebrew proof is a
  separate direct-read result).

## Round 13 addendum (classification, roles and evidence scope)

Named ROM roles are kept distinct in `KANJI_RUNTIME_ROUND13.md`:
**official headerless ROM** (current product), **management-header
experimental candidate** (default-off `--management-header`, not
adopted), **glyph-change control** (candidate with one glyph byte
flipped), **no-ROM2** (negative control), and **anonymous
stock/reference control** (local read-only). Evidence basis:
host-side functional JFNT field/slot comparison (item 1), unmodified
5DO 1.27.0 `bios info` management-header ablation and MEDIA-C frame
captures, and recorded modified-Opera system-directory inspection.
No retail identifier, hash, path or title name is reproduced.

- **5DO Secondary ≠ JFNT proof:** "Secondary, volume-header signature"
  is 5DO's management-header classification of prefix bytes
  `0x00..0x84`; Round-13 ablation shows both sync words individually
  necessary and the `rom2` tag unnecessary for that classification.
  It does not validate JFNT fields or prove guest glyph reads/rendering
  (glyph-change control produces identical MEDIA-C captures).
- **Existing causal proof scope only:** direct-read rendering by the
  v5 homebrew probe's guest code (ADBIO=0x44, JFNT + slot read, glyph
  blit, single-pixel mutation control) on **modified Opera r13 +
  oss-BIOS** (Round 13) and **unmodified 5DO 1.27.0 + oss-BIOS**
  (Round 14), using the official headerless ROM (c); not the Portfolio
  font API, not retail MEDIA-C, and not hardware. On 5DO: no-ROM2 0
  hits / 10,244 pixels differ, (d) vs (c) 0 pixels differ, (e) vs (c)
  exactly 1 pixel at (70,44); local logs/captures withheld.
- **Round-13 modified Opera inspection:** (c)/(d)/(e) load and run
  10,000 frames with identical screenshots; no prefix-byte regression,
  no retail-disc rendering difference (disc-resident text).
- **5DO homebrew blocker scope:** `--allow-unsigned-discs` is the only
  RSA patch-site blocker (that flag enables 5DO's RSA patcher, which
  finds patch site count 0 on oss-BIOS); ordinary unsigned-disc boot
  without that flag succeeds, so **no BIOS change is appropriate** and
  no RSA is faked.
- **Portfolio font API status (from evidence present):**
  BLOCKED/NOT_ATTEMPTED — no usable Portfolio SDK/folio libraries
  (item 6); no Portfolio API run is claimed, and formal adoption of
  (d) is not promoted (official ROM hash/source unchanged).

## What would unblock the remaining items

- Item 5: a retail title/screen known to render via the Portfolio
  Kanji font (ROM2) path, identified by the Owner, run read-only in
  Opera/5DO with A/B captures (no-ROM2 vs official headerless vs
  anonymous stock/reference control). Or a longer scripted session of
  the current title reaching any ROM2-rendered UI text, if such
  screens exist.
- Item 6 (Portfolio font API only): a buildable open 3DO homebrew SDK
  path (folio libraries + disc builder). Direct-read v5 probe boot and
  rendering are already proven on both emulators.
- Item 7: an ANVIL BIOS/title configuration to run.
- Item 9: physical hardware (outside emulator scope).

## Evidence index (local only, not committed)

Under the local evidence directory:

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
