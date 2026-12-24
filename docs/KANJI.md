# Kanji ROM (ROM2) compatibility notes

This project treats the 3DO Kanji ROM (ROM2) as an external, optional asset.

- ROM size: 1 MiB (1,048,576 bytes).
- Address base: 0x03000000 normally; 0x03800000 on ANVIL.
- Access: selected via CLIO ADBIO OTHERROM/ROM2SEL; 32-bit words, big-endian on hardware.
- Encoding: Shift-JIS (JIS X 0208) for full-width characters.
- Glyph size: half-width 8x16 and full-width 16x16, 4bpp, 64/128 bytes per glyph, row-major, MSB-first nibbles.
- Internal format: JFNT chunk at ROM offset 0x84; header 132 bytes.

The `kanji-rom-builder` tool (`tools/kanji-rom-builder/`) generates a
compatible ROM from a Unicode `.hex` glyph file. Two font sources feed it,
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
is the reserved `A0` slot, not a lost glyph. Pass `--source shinonome`
to the builder so the generated ROM carries the Shinonome provenance
string instead of the Unifont one.

## Reproducible build procedure

Font originals and the generated ROM are **not** committed to or
distributed from this repository. Everything below happens under
`build/kanji-font/` (already covered by `.gitignore`):

1. Download the tarball:

   ```sh
   mkdir -p build/kanji-font
   curl -o build/kanji-font/shinonome-0.9.11p1.tar.bz2 \
     http://openlab.jp/efont/dist/shinonome/shinonome-0.9.11p1.tar.bz2
   ```

2. Verify the checksum (abort on mismatch):

   ```sh
   (cd build/kanji-font && \
     echo '95663c95c92ba5765f63ccbdf033eb93b707be01812a989c548db943479c838f  shinonome-0.9.11p1.tar.bz2' | sha256sum -c -)
   ```

3. Extract the three BDF files:

   ```sh
   tar -xjf build/kanji-font/shinonome-0.9.11p1.tar.bz2 -C build/kanji-font
   cp build/kanji-font/shinonome-0.9.11/bdf/shnmk16.bdf \
      build/kanji-font/shinonome-0.9.11/bdf/shnm8x16a.bdf \
      build/kanji-font/shinonome-0.9.11/bdf/shnm8x16r.bdf \
      build/kanji-font/
   ```

4. Convert the BDFs to a Unicode HEX file (7,037 lines expected):

   ```sh
   python3 tools/bdf_to_kanji_hex.py \
     --full build/kanji-font/shnmk16.bdf \
     --half-ascii build/kanji-font/shnm8x16a.bdf \
     --half-katakana build/kanji-font/shnm8x16r.bdf \
     --out build/kanji-font/shinonome.hex
   ```

5. Build the ROM with the Shinonome provenance string:

   ```sh
   cargo run --release --manifest-path tools/kanji-rom-builder/Cargo.toml -- \
     --source shinonome \
     build/kanji-font/shinonome.hex \
     build/kanji-font/kanji-rom.bin
   ```

6. Verify size, checksum and reproducibility (build twice, compare):

   ```sh
   wc -c build/kanji-font/kanji-rom.bin   # must print 1048576
   sha256sum build/kanji-font/kanji-rom.bin
   # Repeat steps 4–5 writing kanji-rom-2.bin, then:
   cmp build/kanji-font/kanji-rom.bin build/kanji-font/kanji-rom-2.bin
   ```

## Known limitations

- Japanese display in real games is unverified (no test media available;
  tracked as backlog).
- The Opera ROM2 CRC whitelist constraint is unresolved (backlog). No
  CRC spoofing or modification is performed.
- JFNT is an experimental compatibility layout, not a verified clone of
  the retail format.
- The JFNT revision field semantics are unconfirmed.
- Fonts and generated ROMs are not included in this repository; they
  must be downloaded and built locally as described above.
