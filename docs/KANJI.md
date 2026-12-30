# Kanji ROM (ROM2) compatibility notes

This project treats the 3DO Kanji ROM (ROM2) as an external, optional asset.

- ROM size: 1 MiB (1,048,576 bytes).
- Address base: 0x03000000 normally; 0x03800000 on ANVIL.
- Access: selected via CLIO ADBIO OTHERROM/ROM2SEL; 32-bit words, big-endian on hardware.
- Encoding: Shift-JIS (JIS X 0208) for full-width characters.
- Glyph size: half-width 8x16 and full-width 16x16, 4bpp, 64/128 bytes per glyph, row-major, MSB-first nibbles.
- Internal format: JFNT chunk at ROM offset 0x84; header 132 bytes.

The `kanji-rom-builder` tool (`tools/kanji-rom-builder/`) generates a
compatible ROM from a Unicode `.hex` glyph file. Font sources feed it (Unifont experimental, Shinonome official; the builder also accepts a distinct `custom` source for arbitrary fonts, never stamped as either),
with different licence consequences:

- **Unifont (experimental path, unchanged):** ROMs generated from a
  Unifont `.hex` file are derived from Unifont (SIL OFL 1.1, with the
  upstream GPL conditions on the font distribution), so they are not
  MIT-licensed and must retain those conditions.
- **Shinonome Gothic 16 (standard path):** ROMs generated from Shinonome
  glyphs keep the glyphs under their original effectively-Public-Domain
  terms (see `THIRD_PARTY.md`); the glyphs are **not** relicensed as MIT.
  The builder and converter *code* are MIT, but that does not change the
  terms of the glyph data they process.

The full licence composition is recorded in `THIRD_PARTY.md`; provenance
is recorded in `PROVENANCE.md`.

## Standard font: Shinonome Gothic 16

The standard Kanji ROM font is **Shinonome Gothic 16** (東雲ゴシック16,
family "Shinonome 16dot"), version **0.9.11p1**. The original design is
by Yasuyuki Furukawa (2000); the font is maintained by the Electronic
Font Open Laboratory (`/efont/`). A Mincho variant with the same coverage
exists, but Gothic 16 is the adopted standard.

| Item | Value |
| --- | --- |
| Official source | <http://openlab.jp/efont/dist/shinonome/shinonome-0.9.11p1.tar.bz2> |
| Tarball SHA-256 | `95663c95c92ba5765f63ccbdf033eb93b707be01812a989c548db943479c838f` |
| Full-width BDF | `bdf/shnmk16.bdf` (JIS X 0208) |
| Half-width BDF (ISO-8859-1) | `bdf/shnm8x16a.bdf` (ASCII shapes) |
| Half-width BDF (JIS X 0201) | `bdf/shnm8x16r.bdf` (half-width katakana) |

### Coverage

Measured coverage of the generated ROM:

| Class | Glyphs stored |
| --- | --- |
| Full-width (JIS X 0208) | 6,877 |
| Half-width ASCII | 95 |
| Half-width katakana | 63 |
| **Total stored** | **7,035** |

The 6,877 full-width glyphs are all JIS-assigned codes that fit the ROM
layout. The 240 remaining layout cells are unassigned in JIS X 0208 and
stay blank by design. Reserved slots (the `ku47 ten64`–`ten94` slots and
half-width slot `A0`) also stay blank; they are reserved, not missing
glyphs.

### Conversion

`tools/bdf_to_kanji_hex.py` (MIT) converts the three Shinonome BDF files
to a Unicode `.hex` file, which `kanji-rom-builder` (MIT) then packs
into the 1 MiB ROM. Labelling uses **cp932**: strict Shift-JIS labelling
loses six specific glyphs, so cp932 labelling is required for complete
coverage. The converter emits 7,037 HEX lines — the 7,035 stored glyphs
plus 2 glyphs (`ku84 ten5`–`ten6`) that fall outside the ROM layout and
are ignored by the builder. The builder's reported "missing" count of 1
is the reserved `A0` slot, not a lost glyph. Pass
`--source shinonome --manifest <manifest.json>` (official builds:
also `--strict`) to the builder so the generated ROM carries the
Shinonome provenance string instead of the Unifont one; bare
`--source shinonome` without a verified manifest is rejected (CR-01).

Generation is transactional (CR10-01): artifacts are built and
verified in a unique staging directory and only then published as an
immutable `build/kanji-font/generations/<rom-sha256>/` generation;
the `build/kanji-font/current` symlink (pointing at `generations/<rom-sha256>/`) is atomically switched to the
new generation (that swing is the commit point). A failed run leaves
the previously published generation untouched. Parallel runs use
unique staging names and converge on content-addressed generations.

## Reproducible build procedure

Font originals and the generated ROM are **not** committed to or
distributed from this repository. Everything happens under
`build/kanji-font/` (already covered by `.gitignore`), driven by the
Makefile targets below. These targets need the network (step 1) and are
deliberately **not** part of the default `make` / `make test` path, so
the BIOS build never breaks when the font server is unreachable.

```sh
make kanji-rom          # download + verify + extract + convert + build
make verify-kanji-rom   # independent verifier, strict Shinonome mode
make kanji-rom-repro    # independent second build in repro2/, cmp
```

What each target does:

1. `make kanji-font` downloads
   `shinonome-0.9.11p1.tar.bz2` from
   <http://openlab.jp/efont/dist/shinonome/shinonome-0.9.11p1.tar.bz2>
   with `curl --fail --silent --show-error --max-time 120` (an existing
   archive in `build/kanji-font/` is reused), verifies it against the
   pinned SHA-256 with `sha256sum -c` (a download failure and a checksum
   mismatch are reported distinctly and both abort), extracts it, and
   copies the three BDFs (`shnmk16.bdf`, `shnm8x16a.bdf`,
   `shnm8x16r.bdf`) into `build/kanji-font/`.
2. `make kanji-rom` converts the BDFs to a Unicode HEX file (7,037 lines
   expected) plus a manifest JSON, builds the 1 MiB ROM with the
   Shinonome provenance string (`--source shinonome --manifest ...
   --strict`), checks the ROM is exactly 1,048,576 bytes (manifest input filenames must be the canonical staged basenames `shnmk16.bdf`/`shnm8x16a.bdf`/`shnm8x16r.bdf`; per-input manifest hashes are pinned per role to the official archive BDF hashes (CR10-08), and provenance additionally rests on the pinned output HEX hash), and prints the
   `sha256sum` of the HEX, manifest and ROM. The hashes are computed by
   the Makefile itself; the builder's own printed hash is not parsed.
3. `make verify-kanji-rom` runs `tools/verify_kanji_rom.py
   --strict-shinonome` with the three BDFs, the HEX and the ROM, and
   fails on any mismatch.
4. `make kanji-rom-repro` re-runs the conversion and build into the
   separate root `build/kanji-font/repro2/` (own staging/generations; archive reused via SHINONOME_ARCHIVE_LOCAL)
   BDFs) and requires the HEX and ROM to be byte-identical to the first
   build (`cmp`).

CI runs exactly `make kanji-rom verify-kanji-rom kanji-rom-repro` as a
separate network-dependent step after the BIOS build, tests and
sanitizers; a failure there fails the job.

### Expected hashes (reference values)

| Artefact | SHA-256 | Status |
| --- | --- | --- |
| `shinonome-0.9.11p1.tar.bz2` | `95663c95c92ba5765f63ccbdf033eb93b707be01812a989c548db943479c838f` | Pinned and enforced by `make kanji-font` (`SHINONOME_SHA256`) |
| `shinonome.hex` (7,037 lines) | `9b45714b6445f4d6f5469fc161738f5d9d22fac3fd6e4edaa367bec570a0c764` | Enforced by `make kanji-rom` (`EXPECTED_HEX_SHA256`) and by the builder pin |
| `kanji-rom.bin` (1,048,576 bytes) | `87b8aa3a44a6503a2d8ca71985a2d5007e3158e32e4e16090446a8e0f3910c58` | Current standard-tree product ROM (Phase 5 promotion; runtime evidence from Phase 4); prior headerless value `19b20e8a…` is historical |

All three values are enforced: a mismatch aborts the build. Changing
an expected value requires the recorded justification described at
`EXPECTED_HEX_SHA256`/`EXPECTED_ROM_SHA256` in the Makefile (byte
range, glyph/licence impact, independent verification and review);
never edit them merely to make a build pass (CR09-01).

Reproducibility levels achieved here: same-environment determinism
and independent-directory reproducibility (`kanji-rom-repro`), plus
CI-runner reproducibility (the CI step rebuilds from a fresh
checkout). Cross-environment claims are limited to those observed;
no untested environment is claimed.

### Manual fallback

The Makefile targets above are the canonical procedure. If they cannot
be used, the equivalent manual steps are: download the tarball to
`build/kanji-font/`, verify it with
`echo '95663c95c92ba5765f63ccbdf033eb93b707be01812a989c548db943479c838f  shinonome-0.9.11p1.tar.bz2' | sha256sum -c -`,
extract with `tar -xjf ... -C build/kanji-font` and copy the three BDFs
out of `shinonome-0.9.11/bdf/`, convert with
`python3 tools/bdf_to_kanji_hex.py --full ... --half-ascii ...
--half-katakana ... --out build/kanji-font/shinonome.hex --manifest
build/kanji-font/shinonome-0.9.11p1.manifest.json`, build with
`cargo run --locked --release --manifest-path tools/kanji-rom-builder/Cargo.toml
-- --source shinonome --manifest ... --strict
build/kanji-font/shinonome.hex build/kanji-font/kanji-rom.bin`, then
check `wc -c` prints 1048576, compare `sha256sum` output against the
table above, and repeat the convert/build into a second directory and
`cmp` the results.

### Standard-tree DiscLabel (current product, Phase 5 promotion)

The normal builder output now always contains a synthetic Portfolio-OS-layout
DiscLabel in the 132 bytes at `0x00` (before the JFNT chunk at `0x84`):

- generic padded volume ID `ROM2`;
- 1-byte volume blocks;
- a four-page 128-byte tail directory tree for the public example path
  `System/Graphics/Fonts/Kanji16.4`;
- the final file record maps to the unchanged JFNT chunk at `0x84`.

Directory flags are `LAST` bits + low `0x7` (`public/filesystem.h`:
`DIRECTORY|READONLY|FOR_FILESYSTEM`). Runtime ablation showed `0x7`
succeeds and `0x2f` does not. All IDs are synthetic; no media-derived
bytes/IDs are used. The JFNT chunk `[0x84, 0x84+0xE1E7F)` is
byte-identical to the prior generated image.

The earlier default-off `--management-header` mode is removed.

Product ROM SHA-256: `87b8aa3a44a6503a2d8ca71985a2d5007e3158e32e4e16090446a8e0f3910c58`;
size 1 MiB. Build, strict verifier, and independent-directory
reproducibility passed; Rust builder tests 28 passed, clippy/fmt pass.

Phase 4 BVR evidence used a standard-tree candidate that has been
byte-compared identical to the promoted output: Opera unit-5 mount and
target open fail/succeed/fail Baseline→Variant→Reversal; 5DO
`KLoadFont Failed` counts 1129→0→1129 and the variant frame exactly
matches the stock-control frame. These show mount/open/font load and
the tested display only. Direct `ReadDiskStream` completion/seek/size/
header-return and M9/M10 continued gameplay are NOT proven. Do not
call full-game compatibility PASS. Real hardware not attempted.

## Known limitations

- Japanese glyph rendering via ROM2 in real games (standard
  Portfolio font API): targeted font load/display was demonstrated
  in the scoped Phase 4 BVR on the byte-identical standard-tree
  candidate (Opera unit-5 mount/open fail-success-fail; 5DO
  KLoadFont Failed counts 1129->0->1129 with a variant frame
  matching the stock-control frame). M9/M10 continued gameplay
  and full-game compatibility remain unverified. Direct homebrew
  probe rendering on emulators is proven separately; real-hardware
  verification is NOT_ATTEMPTED.
- Opera has **no CRC/MD5/SHA gate** for ROM2 in the core (filename
  whitelist in the system directory only; see CR-08 report item 3).
  No CRC spoofing or modification is performed.
- Earlier 5DO `bios info` classification observations refer to the
  historical pre-tree image, not the current standard-tree ROM. The
  current scoped BVR demonstrates font loading and the tested display,
  but does not establish direct stream completion or M9/M10 gameplay.
- The GCC homebrew probe (`tools/homebrew-kanji/`) uses raw-offset
  ROM2 reads. Its historical results demonstrate JFNT payload behavior,
  not filesystem-tree traversal or the Portfolio font API. The current
  product keeps the JFNT chunk byte-identical to that payload. On 5DO,
  only the opt-in `--allow-unsigned-discs` flag triggers an RSA patch-site
  error (patch site count 0 on oss-BIOS); ordinary unsigned-disc boot
  without that flag succeeds, so no BIOS change is appropriate.
- JFNT is an experimental compatibility layout, not a verified clone of
  the retail format.
- The JFNT revision field semantics are unconfirmed.
- Fonts and generated ROMs are not included in this repository; they
  must be downloaded and built locally as described above.
