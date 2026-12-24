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
| `kanji-rom.bin` (1,048,576 bytes) | `19b20e8a20158c62d66d0b5e18d3b0b526803a5d43a5c7195ce424ff718a61d2` | Enforced by `make kanji-rom` (`EXPECTED_ROM_SHA256`) |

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

### Management header before the JFNT chunk (experimental, CR11-09/10/14)

The builder's default-off `--management-header` flag writes a minimal
132-byte management/volume-header signature before the JFNT chunk
(at `0x84`). Field classification, from structural measurement of
locally held reference images (offsets/sizes only; no genuine bytes
or strings are copied into this repository or its outputs beyond the
format signature constants below):

| Offset | Field | Class | Basis |
|---|---|---|---|
| `0x00` (u32) | sync word `0x015A5A5A` | VERIFIED (necessary for 5DO) | 5DO volume-header signature behaviour; Round-11 experiment; ablation: zeroing -> Primary |
| `0x04` (u32) | sync word `0x5A5A0100` | VERIFIED (necessary for 5DO) | same experiment; ablation: zeroing -> Primary |
| `0x28` (4 bytes) | ASCII tag `rom2` | UNKNOWN (NOT-NECESSARY-5DO; guest-probe necessity UNKNOWN) | same experiment |
| other prefix bytes | zero (our implementation) | INFERRED | reference images carry additional size/flag words here; semantics UNKNOWN beyond that |
| `0x84` | JFNT chunk start (unchanged) | VERIFIED | our JFNT layout; no overlap by construction (prefix < 0x84) |

Candidate experimental management-header signature sha256 **3309a5ae…** (different from official 19b20e8a…);
official Makefile path does not enable it — Owner approval pending.

Without the signature, 5DO 1.27.0 `bios info` classifies the image
as an unrecognized primary BIOS (volume-header classification only;
Round-11 experiment), and on the tested retail disc its guest frame
behaviour differs from the anonymous stock/reference control run
(fade-phase timing, no text change). With only the signature words +
tag added, 5DO classifies it Secondary and guest frame behaviour
matches that control run (`docs/KANJI_RUNTIME_COMPAT.md`). This
classification gate is **not** a guest-mapping or rendering barrier:
the Round-14 v5 homebrew probe on unmodified 5DO 1.27.0 proves that
the official headerless ROM2 maps guest-visibly and renders via
direct reads (`docs/KANJI_RUNTIME_ROUND13.md`). Sync-word-only
prefix (0x00/0x04, no `rom2` tag) is sufficient for the 5DO
classification; `rom2` tag is NOT necessary for 5DO (ablation:
zeroing `rom2` -> still Secondary). Retail-title rendering via the
standard Portfolio font API remains NOT_PROVEN. Official adoption
of the header candidate is still Owner-pending; enabling the
signature for the official image changes bytes `0x00..0x84` and
thus the ROM SHA-256, so it requires the hash-change record and
Owner adjudication; the official Makefile path does not enable it
and the official ROM hash is unchanged.

## Known limitations

- Japanese glyph rendering via ROM2 in real games (standard
  Portfolio font API) is **BLOCKED**: the tested disc's text is
  disc-resident, so no retail-title run exercises ROM2 glyph
  rendering (see `docs/KANJI_RUNTIME_COMPAT.md` item 5). Direct
  homebrew probe rendering on emulators is proven separately;
  real-hardware verification is NOT_ATTEMPTED.
- Opera has **no CRC/MD5/SHA gate** for ROM2 in the core (filename
  whitelist in the system directory only; see CR-08 report item 3).
  No CRC spoofing or modification is performed.
- 5DO 1.27.0 (unmodified) accepts the official headerless ROM2 at
  the CLI but `bios info` classifies it "unrecognized"; Round 11
  identified the missing management-header signature as that
  volume-header classification gate (see
  `docs/KANJI_RUNTIME_COMPAT.md`). The experimental
  `--management-header` builder flag restores Secondary
  classification, but is default-off with no formal adoption
  pending Owner adjudication (it would change the ROM hash); the
  official ROM hash is unchanged.
- The GCC homebrew probe (`tools/homebrew-kanji/`) boots via
  `make_disc.py` and proves direct ROM2 glyph reads/rendering on
  both modified Opera r13 (Round 13) and unmodified 5DO 1.27.0
  (Round 14 v5), using the official headerless ROM2
  (`docs/KANJI_RUNTIME_ROUND13.md`). That is the probe's direct
  read/blit, not the standard Portfolio font API; retail-title /
  font-API rendering remains NOT_PROVEN. On 5DO, only the opt-in
  `--allow-unsigned-discs` flag triggers an RSA patch-site error
  (patch site count 0 on oss-BIOS); ordinary unsigned-disc boot
  without that flag succeeds, so no BIOS change is appropriate.
- JFNT is an experimental compatibility layout, not a verified clone of
  the retail format.
- The JFNT revision field semantics are unconfirmed.
- Fonts and generated ROMs are not included in this repository; they
  must be downloaded and built locally as described above.
