# Kanji ROM runtime — Round 13 evidence (CR12-05/07, CR12-04 ablation)

> **Historical / superseded note:** This report describes pre-tree /
> headerless artifacts and experiments. It is retained as historical
> evidence and must not be read as results on the current standard-tree
> product ROM (SHA-256
> `87b8aa3a44a6503a2d8ca71985a2d5007e3158e32e4e16090446a8e0f3910c58`).
> See `docs/KANJI_RUNTIME_COMPAT.md` "Phase 5 current status" for the
> current scoped verdicts.

Status: Round-13 dynamic evidence for PR #6. Emulator results only;
**real hardware NOT_ATTEMPTED**. Retail disc anonymised as MEDIA-C;
the anonymous stock/reference control ROM was used read-only locally
and is never reproduced (no retail identifier, hash, path or title in
this document). Our own ROM hashes are public build products and are
stated. 5DO "Secondary" below is a management-header volume
classification only, not proof of JFNT reading or glyph rendering
(see "Evidence boundaries" below). Round 14 adds the supervisor's
unmodified-5DO v5 homebrew direct-read proof (local evidence logs,
captures and paths withheld here).

## Named ROM roles (local only, /tmp evidence area)

| ID | Role | ROM2 construction | Size | SHA-256 (ours) |
|---|---|---|---|---|
| a | **no-ROM2** (negative control) | absent (no `--bios2`) | — | — |
| b | zero-filled control | all-zero | 1,048,576 | (local file) |
| c | **official headerless ROM** (current product) | generated; 132-byte management prefix zero | 1,048,576 | `19b20e8a20158c62d66d0b5e18d3b0b526803a5d43a5c7195ce424ff718a61d2` |
| d | **management-header experimental candidate** | c + sync words + `rom2` (default-off `--management-header`, **not adopted**) | 1,048,576 | `3309a5aece2add9d8923dd73b197e9f8bcf8ff3e6f6cc42d1757ab8ad7c647a4` |
| e | **glyph-change control** | d + one glyph byte flipped (ROM offset `0x29A9`) | 1,048,576 | (local file) |
| f | **anonymous stock/reference control** | local read-only stock image; no identifier, hash, path or title recorded | local only | not recorded here |

Evidence basis for role separation: (c) is the unmodified official
build product; its JFNT structure was compared to (f) on functional
fields only (`KANJI_RUNTIME_COMPAT.md` item 1). (d) differs from (c)
by exactly 11 bytes, all `< 0x84` (sync words at `0x00`/`0x04`, tag at
`0x28`); the JFNT area is byte-identical. (e) isolates one glyph byte
on top of (d). (a)/(b) bound the no-ROM2/zero baseline; (f) is used
only for functional comparison and indirect run equivalence. Neither
(d)'s 5DO classification nor (c)↔(f) frame equivalence proves guest
JFNT parsing or glyph rendering.

## Evidence boundaries

- **5DO "Secondary"** = unmodified 5DO 1.27.0 volume-header
  (management-header signature) classification from `bios info`; it
  does not validate the JFNT chunk or prove glyph reads/rendering.
- **JFNT structure** = host-side functional field comparison of (c)
  against (f) (`KANJI_RUNTIME_COMPAT.md` item 1), plus byte-identity
  of the JFNT area between (c) and (d).
- **Guest JFNT read and glyph rendering** = proven by the direct-read
  homebrew probe on modified Opera r13 (Round 13) and on unmodified
  5DO 1.27.0 (Round 14 v5 below), using the official headerless ROM
  (c); retail MEDIA-C remains unproven for JFNT read/render.
- **Portfolio font API** = not exercised by either direct-read probe
  and remains BLOCKED/NOT_ATTEMPTED (no usable Portfolio SDK;
  `KANJI_RUNTIME_COMPAT.md` item 6).
- **Formal header adoption** = not promoted; (d) remains a
  default-off experimental candidate pending Owner adjudication of
  the official ROM hash change. Direct-read rendering on 5DO works
  with the official headerless ROM (c), so (d) is not required for
  guest reads/rendering; its only demonstrated effect is 5DO
  `bios info` Secondary classification on retail media.

## 5DO 1.27.0 (unmodified) `bios info` management-header ablation (CR12-04)

Supervisor spot-checked every row below independently. This probes
**volume-header classification only**: "Secondary" is metadata for
prefix bytes `0x00..0x84`, not JFNT validation or read/render proof.

| Ablation on (d) | 5DO classification |
|---|---|
| baseline (d) | Secondary, kanji=True, "volume-header signature" |
| sync word `0x00` zeroed | Primary (unrecognized) |
| sync word `0x04` zeroed | Primary (unrecognized) |
| both sync words zeroed | Primary |
| `rom2` tag `0x28` zeroed | **Secondary** (unchanged) |
| `rom2` tag shifted `0x28`→`0x2C` | **Secondary** (unchanged) |
| (c) headerless / (b) all-zero | Primary (unrecognized) |

**Finding:** for 5DO volume-header *classification*, each sync word
is individually necessary; the `rom2` tag is **not** necessary and its
position is irrelevant. Minimal recognised prefix = the two sync
words. This classification result is separate from JFNT structure
(host-side parse) and from guest JFNT read/render proof; necessity of
prefix bytes for the *guest platform probe* is only indirectly
inferred from frame divergence on MEDIA-C, while Opera loads (c)
unchanged. JFNT position/value ablation for 5DO classification was
not done this round (JFNT unchanged in all rows).

## 5DO guest runs on MEDIA-C (oss-BIOS ROM1, 10,000 frames)

Supervisor re-ran these configurations; capture hashes below are
SHA-256 prefixes of the frame-10000 PNG captures.

| ROM2 | frame hash (final) | f3000 PNG | f10000 PNG |
|---|---|---|---|
| (c) headerless | `0x761b65c4` | `f250e8fe…` | `03eda8cf…` |
| (d) mgmt candidate | `0x737d4c64` | `f250e8fe…` | `a6b3ec21…` |
| (e) glyph-flipped | `0x737d4c64` | `f250e8fe…` | `a6b3ec21…` |

The (d) f10000 capture equals the Round-11 run with (f) (anonymous
stock/reference control) and differs from (c): 5DO classifies (d)
Secondary and guest-visible divergence on MEDIA-C is fade-phase timing,
not text (Round-11). **Glyph flip (e) changes nothing observable** in
this title/window: identical frame hash and captures to (d), so no
ROM2-sourced glyph read/render is demonstrated here. This is indirect
guest-path evidence on 5DO, not JFNT/read/render proof. (An earlier
worker draft reported a single identical frame hash for all variants;
that table was not supported by run artifacts and is superseded by
the supervisor re-runs above.)

## Round-13 modified Opera inspection (system-directory load)

Opera-r13 (**modified build**, not near-upstream/unmodified; see
`KANJI_RUNTIME_COMPAT.md` "Emulator labelling"): variants (c), (d),
(e), pre-placed in the harness system directory under a whitelisted
filename (withheld here), core logs FONT ROM load, 10,000 frames exit
0, screenshots identical across variants. Scope = load and
no-regression inspection of prefix bytes only; no rendering
difference is observable on MEDIA-C because its text is disc-resident
(Rounds 8–12). No new Opera run is claimed beyond this recorded
Round-13 inspection.

## Round 14 unmodified 5DO v5 direct-read proof (supervisor)

Conditions: unmodified `FiveDo.Cli` 1.27.0, oss-BIOS ROM1, current
CR13-03/04 hardened v5 probe (`tools/homebrew-kanji/kanji_probe.c`:
zero-initialized signature page, distinct ADBIO/JFNT words,
JFNT chunk/offset bounds validation) on the current standard-sync/BCD
MODE1/2352 emulator-validation disc (`make_disc.py --cue2352`), 300
frames, KPRINT enabled, **without `--allow-unsigned-discs`**. Boot
and KPRINT succeeded. Evidence: local logs, KPRINT traces and PNG
captures per variant (paths/hashes withheld).

| ROM2 | Probe report / causal observable |
|---|---|
| (c) official headerless | `KANJ hits=00000001`, ADBIO `0x44`, chunk `0x000e1e7f`, offsetZbitmap `0x2844`, slot 1, JFNT fields at base `0x03000000` |
| (a) no-ROM2 | `KANJ hits=00000000`, no glyph; 10,244 pixels differ from (c) |
| (d) management-header candidate | same KANJ report as (c); **0 pixels** differ from (c) |
| (e) glyph-change control | same KANJ report as (c); exactly **1 pixel** differs at (70,44) |

This proves JFNT recognition, glyph-slot read and causal rendering
by guest direct reads on **unmodified 5DO 1.27.0** with the official
headerless ROM (c); no management header is needed and (d) remains
experimental. The earlier 5DO homebrew BLOCKED result applied only
to `--allow-unsigned-discs`: that option enables 5DO's RSA patcher,
which requires an RSA check patch site in the BIOS image (patch site
count 0 on oss-BIOS). Booting without that option avoids the blocker
entirely, so **no BIOS change is appropriate** and no RSA is faked. Scope remains direct-read probe code, not the
Portfolio font API, not retail MEDIA-C and not hardware.

## Causal chain verdicts (target: KANJI_ROM_RENDERING_VERIFIED)

On MEDIA-C (retail): 5DO "Secondary" is the management-header
classification, **not** JFNT recognition; steps 2–5 are NOT_PROVEN and
step 6 is refuted in that window (above; (e) has no observable
effect). On the **Homebrew disc** (CR12-06, Opera r13 + oss-BIOS): all
steps PROVEN for the recorded Round-13 direct-read scope — see
`tools/homebrew-kanji/README.md` "Boot evidence": guest selects
ADBIO=0x44, reads JFNT + chunk_size `0xE1E7F` + offsetZbitmap
`0x2844` at ROM base 0x03000000+0x84 (matching host parse), blits
glyph slot 1 to the framebuffer; flipping one byte of that slot
changes exactly one screenshot pixel (70,44); no-ROM2 changes
10,244 pixels. This is **direct-read rendering by the probe's own
guest code on the modified Opera r13 build, not the Portfolio font
API, not 5DO, and not hardware**; no new run is claimed here. The
Portfolio font API path remains BLOCKED/NOT_ATTEMPTED (no usable
Portfolio SDK; `KANJI_RUNTIME_COMPAT.md` item 6). On unmodified 5DO,
the same v5 direct-read chain is PROVEN on the homebrew disc using
(c); `--allow-unsigned-discs` is the sole RSA patch-site blocker and
no BIOS change is appropriate (see Round 14 above).

| Step | Retail MEDIA-C | Homebrew / modified Opera r13 (direct read) | Homebrew / unmodified 5DO 1.27.0 (v5 direct read) |
|---|---|---|---|
| 1 Guest accesses ROM2 | INDIRECT (frame divergence on (d)/(f) vs (a)/(c)) | PROVEN (ADBIO scan hits) | PROVEN (ADBIO `0x44`, hits=1 on (c)) |
| 2 JFNT recognised | NOT_PROVEN (5DO "Secondary" = management-header classification; JFNT structure equality is host-side parse only) | PROVEN (header fields read) | PROVEN (`chunk=0xE1E7F`, `offz=0x2844`) |
| 3 Glyph read from ROM2 | NOT_PROVEN | PROVEN (slot 1 read+blit) | PROVEN (slot 1 read+blit) |
| 4 Glyph handed to rendering | NOT_PROVEN | PROVEN (probe blit to FB) | PROVEN (probe blit to FB) |
| 5 Glyph on screen | NOT_PROVEN | PROVEN (screenshot pixels) | PROVEN (10,244 px vs no-ROM2) |
| 6 Mutation changes display | REFUTED in window ((e) = (d) captures) | PROVEN (1 px at (70,44)) | PROVEN (1 px at (70,44) vs (c)) |
