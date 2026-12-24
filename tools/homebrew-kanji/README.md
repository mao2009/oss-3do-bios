# GCC-based 3DO homebrew Kanji ROM probe (CR09-13, CR12-06)

Status: **BOOTED and causal ROM2-rendering proof obtained on Opera**
(Round 13, see "Boot evidence" below). No SDK was used; the disc
format is the one this repo's own oss-BIOS loader implements
(`src/disc.c`, `src/disc_parse.c`, `src/loader.c`, `src/main.c`),
which is also the format retail discs carry. 5DO boot of this
unsigned homebrew disc remains blocked at 5DO's RSA patch-site
requirement for the `--bios` image (precise error below); Opera
boot is proven.

## What this is

- `kanji_probe.c` — freestanding probe (v4): tries CLIO ADBIO
  bank-select variants (`src/hw.h`: OTHERROM=0x40, ROM2SEL=0x04),
  scans ROM bases for `JFNT` at +0x84, reads JFNT header fields
  and glyph slots *while the winning bank select is still active*,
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
  (229×2352 B) which emulator disc readers accept.

Measured (dev host, Round 13):

```
$ sh tools/homebrew-kanji/build.sh
ISA check: no forbidden instructions
1016 tools/homebrew-kanji/out/kanji_probe.bin
$ python3 tools/homebrew-kanji/make_disc.py /tmp/hbimg.bin --cue2352
wrote /tmp/hbimg.bin: 229 sectors (468992 B), probe=1016B
wrote /tmp/hbimg.bin.cue (+2352 BIN)
```

## Boot evidence (Opera r13 harness/core, oss-BIOS ROM1)

Run shape (local evidence under `/tmp/opencode/kanji-runtime/round13/`):
harness with `--title hbimg.bin.cue --bios build/oss-3do-bios.bin
--option opera_font=panafz1j-kanji.bin` (ROM2 pre-placed in the
harness system directory under the whitelisted name, the same
mechanism RetroArch uses), `OPERA_KPRINT=1`. BIOS KPRINT log shows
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
| mgmt-header candidate | — (reference) |
| mgmt + 1 glyph byte flipped (slot 1) | exactly **1 pixel** differs, at (70,44) |
| no ROM2 | 10,244 pixels differ (marker + glyph absent) |

So: guest ROM2 access → JFNT recognised → glyph slot read →
glyph rendered to the framebuffer → visible on screen → glyph
mutation changes exactly the corresponding pixel. This is
KANJI_ROM_RENDERING_VERIFIED **on Opera (modified r13 build) via
Homebrew**; it is direct-read rendering by the probe, not the
Portfolio font API, and it is not a hardware result.

5DO (unmodified 1.27.0): `FiveDo.Cli info` accepts the cue image;
`run --allow-unsigned-discs --bios <oss-BIOS>` stops with
"Unsigned-disc support is enabled, but the RSA check patch site
was not found in 'oss-3do-bios.bin'." — a 5DO-side requirement on
the BIOS image, not a disc-format rejection. 5DO homebrew boot is
therefore BLOCKED pending a compatible BIOS image for 5DO's
unsigned-disc path; 5DO retail-disc results are in
`docs/KANJI_RUNTIME_ROUND13.md`.

## Licensing

All files here are MIT (this project), freestanding code written
for this repository from the format contracts in `src/`. No SDK
code, headers or libraries are copied; no retail material used.
