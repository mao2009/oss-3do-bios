# GCC-based 3DO homebrew Kanji ROM probe (CR09-13, CR12-06)

Status: **Historical pre-tree raw-offset ROM2-rendering proof** on
modified Opera r13 (Round 13) and unmodified 5DO 1.27.0 (Round 14 v5);
see "Boot evidence" below. The current standard-tree product and its
filesystem scope are documented in `docs/KANJI_RUNTIME_COMPAT.md`. No
SDK was used; the disc format is the one this repo's own oss-BIOS loader implements
(`src/disc.c`, `src/disc_parse.c`, `src/loader.c`, `src/main.c`),
which is also the format retail discs carry. The only 5DO blocker is
the `--allow-unsigned-discs` flag's RSA patch-site requirement on the
BIOS image; ordinary unsigned-disc boot without that flag succeeds,
so no BIOS change is appropriate.

## Scope note

This probe is a **raw-offset direct-read** of ROM2: it reads JFNT at fixed
ROM offsets and blits a glyph directly. Its evidence is payload-only (JFNT
unchanged from the previous product) and does **not** exercise filesystem-tree
traversal of the standard-tree DiscLabel, nor the new build's mount/open
path. Filesystem-tree traversal and the new build are covered separately by
the Phase 4 BVR evidence, byte-compared to the promoted output in Phase 5,
in `docs/KANJI.md` and
`docs/KANJI_RUNTIME_COMPAT.md`.

## What this is

- `kanji_probe.c` — freestanding probe (v5): tries CLIO ADBIO
  bank-select variants (`src/hw.h`: OTHERROM=0x40, ROM2SEL=0x04),
  scans ROM bases for `JFNT` at +0x84, validates JFNT `chunk_size`
  and `offsetHbitmap`/`offsetZbitmap` against the chunk and 1 MiB
  ROM2 window before any glyph read (no 32-bit pointer wrap), reads
  JFNT header fields and glyph slots *while the winning bank select
  is still active*, records results in a zero-initialized 32-word
  signature page with ADBIO (`[8]` entry, `[13]` winning variant)
  and JFNT (`[9..12]`, `[7]` bounds status) outputs kept distinct,
  blits the first non-blank full-width glyph into the BIOS splash
  framebuffer (`src/display.c`: fb = dram_size+0xC0000, LRFORM
  paired-line words; palette indices 1–4), draws a marker whose
  colour encodes hit/no-hit, and reports via MADAM KPRINT.
- `start.S` / `link.ld` — entry with DRAM stack; linked at
  `0x00010100` (kernel load address 0x10000 + 256-byte AIF header
  area written by `make_disc.py`). Link base must match load
  address: absolute `.rodata` references otherwise read zeros.
- `build.sh` — `arm-none-eabi-gcc` (`-march=armv4 -mbig-endian`),
  `tools/check_isa.py` ARM60 check, flat binary output.
- `make_disc.py` — builds the disc image from the probe binary:
  volume label (block 225), RomTag table (OS type 0x07, misc
  type 0x0F, subsystem 0x0F), components with 8-byte prelude
  (declared length at +4) and {dest,len} records; the OS record
  payload is an AIF kernel image (branch over a 256-byte header
  area, `EF 00 00 11` at +0x10, ro/rw/zi sizes, version at +0x94,
  printable name at +0xC0 — all per `loader_validate_kernel`).
  `--cue2352` also writes a MODE1/2352 `.bin`+`.cue` pair
  (229×2352 B) which emulator disc readers accept. The sector
  wrapper follows ECMA-130: 12-byte sync `00 FF*10 00` and 4-byte
  BCD A-MIN/A-SEC/A-FRAC header with mode byte `01`.
  **Scope limit (CR13-02):** the 288-byte EDC/intermediate/ECC tail
  is zero (not computed), so this container is for emulator
  validation only, not a spec-compliant/burnable CD image.

Measured (dev host, Round 13):

```
$ sh tools/homebrew-kanji/build.sh
ISA check: no forbidden instructions
1016 tools/homebrew-kanji/out/kanji_probe.bin
$ python3 tools/homebrew-kanji/make_disc.py hbimg.bin --cue2352
wrote hbimg.bin: 229 sectors (468992 B), probe=1016B
wrote hbimg.bin.cue (+2352 BIN)
```

## Boot evidence (modified Opera r13 and unmodified 5DO 1.27.0, oss-BIOS ROM1)

Opera run shape (local evidence in a local evidence directory):
harness with `--title hbimg.bin.cue --bios build/oss-3do-bios.bin
--option opera_font=<whitelisted system-directory font name>` (ROM2
pre-placed in the harness system directory under a whitelisted name,
the same mechanism RetroArch uses; retail filename withheld here),
`OPERA_KPRINT=1`. BIOS KPRINT log shows
label/RomTag/component loads, `kernel: header valid`, `handoff`,
then the probe's own report, e.g. for our ROM2:

```
KANJ hits=00000002 adbio_var=00000044 chunk=000e1e7f offz=00002844 slot=00000001 ...
```

i.e. the guest, after selecting ADBIO=0x44 (OTHERROM|ROM2SEL),
reads `JFNT` at ROM bases 0x03000000/0x06000000 +0x84, reads
chunk_size `0xE1E7F` and offsetZbitmap `0x2844` (identical to the
host-side parse of our generated ROM), and blits glyph slot 1.
With no ROM2 or an all-zero ROM2: `hits=00000000`, no glyph.

Screenshot causal control (320×240 PNGs, pixel-compared):

| ROM2 | pixels vs mgmt-candidate run |
|---|---|
| mgmt-header candidate (historical) | — (reference) |
| mgmt + 1 glyph byte flipped (slot 1) | exactly **1 pixel** differs, at (70,44) |
| no ROM2 | 10,244 pixels differ (marker + glyph absent) |

So: guest ROM2 access → JFNT recognised → glyph slot read →
glyph rendered to the framebuffer → visible on screen → glyph
mutation changes exactly the corresponding pixel. This is
KANJI_ROM_RENDERING_VERIFIED **via Homebrew direct reads on modified
Opera r13 and unmodified 5DO 1.27.0**. It is the probe's own direct
ROM2 read/blit, **not** the standard Portfolio font API (that SDK/API
path remains not exercised; blockers are documented in
`docs/KANJI_RUNTIME_COMPAT.md`, item 6), and it is not a hardware
result. These runs used a historical pre-tree image. The current
`--management-header` mode is removed and the standard-tree product
has a new ROM hash, while its JFNT chunk remains byte-identical.

5DO v5 reproduction (supervisor; unmodified `FiveDo.Cli` 1.27.0,
oss-BIOS ROM1, current standard-sync/BCD MODE1/2352 disc, 300 frames,
KPRINT enabled, **no `--allow-unsigned-discs`**; local logs and
captures withheld, no retail disclosures): boot and KPRINT succeeded
with the historical pre-tree ROM2 image (`KANJ hits=00000001`,
`adbio_var=00000044`, `chunk=000e1e7f`, `offz=00002844`, `slot=1`).
Controls: no-ROM2 `hits=00000000` and 10,244 pixels differ from
the historical image; the management-header candidate vs historical 0
pixels differ (JFNT payload byte-identical); glyph-change control
vs historical exactly 1 pixel at (70,44). This probe tested direct
ROM2 reads/rendering, not filesystem traversal; the current tree is
validated separately by the Phase 4/5 BVR.

The earlier 5DO BLOCKED result applied only to
`--allow-unsigned-discs`: that flag enables 5DO's RSA patcher, which
reports patch site count 0 on oss-BIOS and rejects the BIOS image
("Unsigned-disc support is enabled, but the RSA check patch site
was not found in 'oss-3do-bios.bin'."). That is a flag-enabled
patcher limitation, not an ordinary unsigned-disc boot failure and
not a disc-format rejection; no fake RSA and no BIOS change are
appropriate. 5DO retail-disc results are in
`docs/KANJI_RUNTIME_ROUND13.md`.

## Focused host regression test

```
$ python3 -m unittest tools/homebrew-kanji/test_make_disc.py -v
```

Checks the ECMA-130 sync/BCD MSF header, 2352-byte layout, zero
EDC/ECC tail (documented emulator-only scope), and unchanged
229-sector loader image.

## Licensing

All files here are MIT (this project), freestanding code written
for this repository from the format contracts in `src/`. No SDK
code, headers or libraries are copied; no retail material used.
