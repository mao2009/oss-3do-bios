# GCC-based 3DO homebrew Kanji ROM probe (CR09-13)

Status: **binary builds and passes the ARM60 ISA check; booting it
from a disc image is BLOCKED** (see "Blocker" below). Nothing here
has run on hardware or in an emulator as a disc title.

## What this is

- `kanji_probe.c` — freestanding probe: writes a signature page at
  DRAM `0x00180000`, scans candidate ROM2 bases for the `JFNT` magic,
  records hits, and (Round 11) also records the JFNT chunk_size
  word and byte sums of the first full/half glyph slots —
  byte-level read evidence beyond the magic, for when disc
  boot is unblocked. It intentionally does **not** assume a guest
  ROM2 mapping address and does not use any Portfolio font API
  (direct-read verification only; API rendering remains future work).
  Its own embedded candidate table is not font data.
- `start.S` / `link.ld` — minimal entry (DRAM stack) and linker
  script linked at DRAM base `0x00000000`, big-endian ARM.
- `build.sh` — builds with the user-local `arm-none-eabi-gcc`
  (13.2.1, `-march=armv4 -marm -mbig-endian`), runs the repository
  `tools/check_isa.py` ARM60 forbidden-instruction check, and
  emits a flat binary via objcopy.

Measured (Round 10, dev host):

```
$ sh tools/homebrew-kanji/build.sh
ISA check: no forbidden instructions
152 tools/homebrew-kanji/out/kanji_probe.bin
```

## Blocker: 3DO disc image / executable format

Booting on Opera/5DO requires a proper 3DO disc image carrying a
Portfolio executable (kernel ODE launch path) — not a raw binary.
No such disc tooling or SDK is available on this host (the legacy
`armcc 1.61` SDK is absent and must not be redistributed), and
constructing the disc/executable format from the emulator sources
alone exceeds this round's timebox. Opera's harness loads retail
`.cue` disc images; there is no documented raw-binary load path.

To unblock: provide (a) a disc-image builder for GCC-produced
Portfolio executables, or (b) Owner-approved SDK tooling, or
(c) an emulator load path for raw homebrew binaries. The probe
binary and build script are ready to drop into any of those.

## Licensing

All files here are MIT (this project), freestanding code written
for this repository. No SDK code, headers or libraries are copied.
