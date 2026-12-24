# Kanji ROM runtime — Round 13 evidence (CR12-05/07, CR12-04 ablation)

Status: Round-13 dynamic evidence for PR #6. Emulator results only;
**real hardware NOT_ATTEMPTED**. Retail disc anonymised as DISC-A;
genuine ROM used read-only locally, never reproduced (no path, name,
size or hash in this document). Our own ROM hashes are public build
products and are stated.

## Variants (local only, /tmp evidence area)

| ID | ROM2 | Size | SHA-256 (ours) |
|---|---|---|---|
| a | absent (no `--bios2`) | — | — |
| b | all-zero | 1,048,576 | (local file) |
| c | official headerless (current product) | 1,048,576 | `19b20e8a20158c62d66d0b5e18d3b0b526803a5d43a5c7195ce424ff718a61d2` |
| d | mgmt-header candidate (c + sync words + `rom2`) | 1,048,576 | `3309a5aece2add9d8923dd73b197e9f8bcf8ff3e6f6cc42d1757ab8ad7c647a4` |
| e | d + one glyph byte flipped (ROM offset `0x29A9`) | 1,048,576 | (local file) |
| f | genuine reference | local only | not recorded here |

c→d byte diff: exactly 11 bytes, all `< 0x84` (sync words at
`0x00`/`0x04`, tag at `0x28`); JFNT area byte-identical.

## 5DO 1.27.0 (unmodified) `bios info` ablation (CR12-04)

Supervisor spot-checked every row below independently.

| Ablation on (d) | 5DO classification |
|---|---|
| baseline (d) | Secondary, kanji=True, "volume-header signature" |
| sync word `0x00` zeroed | Primary (unrecognized) |
| sync word `0x04` zeroed | Primary (unrecognized) |
| both sync words zeroed | Primary |
| `rom2` tag `0x28` zeroed | **Secondary** (unchanged) |
| `rom2` tag shifted `0x28`→`0x2C` | **Secondary** (unchanged) |
| (c) headerless / (b) all-zero | Primary (unrecognized) |

**Finding:** for 5DO volume-header recognition, each sync word is
individually necessary; the `rom2` tag is **not** necessary and its
position is irrelevant. Minimal recognised prefix = the two sync
words (subject to Worker B's contract analysis below: necessity for
the *guest platform probe* and for Opera is separate evidence).
JFNT position/value ablation for 5DO classification was not done
this round (JFNT unchanged in all rows).

## 5DO guest runs on DISC-A (oss-BIOS ROM1, 10,000 frames)

Supervisor re-ran these configurations; capture hashes below are
SHA-256 prefixes of the frame-10000 PNG captures.

| ROM2 | frame hash (final) | f3000 PNG | f10000 PNG |
|---|---|---|---|
| (c) headerless | `0x761b65c4` | `f250e8fe…` | `03eda8cf…` |
| (d) mgmt candidate | `0x737d4c64` | `f250e8fe…` | `a6b3ec21…` |
| (e) glyph-flipped | `0x737d4c64` | `f250e8fe…` | `a6b3ec21…` |

The (d) f10000 capture equals the Round-11 genuine-ROM run capture,
and differs from (c): the signature-carrying image takes the
guest-visible Secondary path (Round-11: divergence is fade-phase
timing, no text change). **Glyph flip (e) changes nothing
observable** in this title/window: identical frame hash and captures
to (d). (An earlier worker draft reported a single identical frame
hash for all variants; that table was not supported by run artifacts
and is superseded by the supervisor re-runs above.)

## Opera r13 (modified build, system-directory load)

Variants (c), (d), (e): core logs FONT ROM load, 10,000 frames exit
0, screenshots identical across variants. No Opera regression from
prefix bytes; no rendering difference observable (disc text is
disc-resident, Rounds 8–12).

## Causal chain verdicts (target: KANJI_ROM_RENDERING_VERIFIED)

On DISC-A (retail): steps 3–6 NOT_PROVEN / step 6 refuted in that
window (above). On the **Homebrew disc** (CR12-06, Opera r13 +
oss-BIOS): all steps PROVEN — see
`tools/homebrew-kanji/README.md` "Boot evidence": guest selects
ADBIO=0x44, reads JFNT + chunk_size `0xE1E7F` + offsetZbitmap
`0x2844` at ROM base 0x03000000+0x84 (matching host parse), blits
glyph slot 1 to the framebuffer; flipping one byte of that slot
changes exactly one screenshot pixel (70,44); no-ROM2 changes
10,244 pixels. This is direct-read rendering by guest code (not
the Portfolio font API), on the modified Opera r13 build, not
hardware. 5DO homebrew boot is BLOCKED by 5DO's RSA patch-site
requirement on the BIOS image (disc accepted by `info`).

| Step | Retail DISC-A | Homebrew/Opera |
|---|---|---|
| 1 Guest accesses ROM2 | INDIRECT (frame divergence) | PROVEN (ADBIO scan hits) |
| 2 JFNT recognised | PROVEN (Secondary) | PROVEN (header fields read) |
| 3 Glyph read from ROM2 | NOT_PROVEN | PROVEN (slot 1 read+blit) |
| 4 Glyph handed to rendering | NOT_PROVEN | PROVEN (probe blit to FB) |
| 5 Glyph on screen | NOT_PROVEN | PROVEN (screenshot pixels) |
| 6 Mutation changes display | REFUTED in window | PROVEN (1 px at (70,44)) |
