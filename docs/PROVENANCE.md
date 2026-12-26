# Provenance and licensing

The project is MIT licensed (`LICENSE`, Copyright (c) 2026 loach). Copyright
notices for the Owner's own work in this repository are unified under that
name (see Open questions). This record states where each part came from. It
is not a legal opinion.

## Code

All source in `src/`, `ld/` and `tools/` was written for this project, except
where a file header says otherwise:

* `tools/logo_convert.py` contains a PNG decoder adapted from
  oss-pce-cd-bios `tools/logo_convert.py` (MIT, Copyright (c) 2026 loach;
  the same Owner's project).
* `tools/inspect_disc.py` is this project's own tool.

No code was copied from a proprietary BIOS, from Portfolio, or from
opera-boot, Opera or FreeDO.  The DIPIR media-access/warm-resume contract was
derived from black-box observation and independently written; the Opera Boot
disassembly was consulted only to confirm the externally visible protocol
(cell and register use), not as a source of instruction sequences.

## Facts and specifications

Hardware and boot-protocol facts were learned from:

| Source | License | Use |
| --- | --- | --- |
| 3DO hardware documentation and the 3DO ARM60/MADAM/CLIO public descriptions | public | register map, memory map, CPU ISA |
| opera-libretro (Opera, a fork of 4DO/FreeDO) sources | GPL-2.0 | studied for hardware behaviour only; no code copied |
| opera-boot documentation and sources | GPL-2.0-only | studied for the boot contract only; no code copied |
| RePlay3DO (Owner project) | license pending Owner decision | hardware models and emulator behaviour |
| 5DO | proprietary binary | used as a black-box reference emulator |
| Owned 3DO game discs | commercial media, not redistributed | observed volume label, RomTag table and disc OS layout |

In the inspections performed for this record, no evidence was found that the
boot ROM contains proprietary BIOS bytes, Portfolio code, or game data.
This does not claim proof of absence beyond those inspections. The disc OS
is loaded from the user's own disc at runtime and is never embedded in
the ROM.

The logo asset is shared with oss-pce-cd-bios (MIT, original Owner-provided
branding); see `SPLASH.md`.

## Fonts

The standard Kanji ROM font is **Shinonome Gothic 16** (東雲ゴシック16,
family "Shinonome 16dot"), version 0.9.11p1, from the Electronic Font
Open Laboratory (`/efont/`); original design by Yasuyuki Furukawa (2000).
Official source:
<http://openlab.jp/efont/dist/shinonome/shinonome-0.9.11p1.tar.bz2>
(SHA-256 `95663c95c92ba5765f63ccbdf033eb93b707be01812a989c548db943479c838f`).
The three BDF files used are `bdf/shnmk16.bdf` (full JIS X 0208),
`bdf/shnm8x16a.bdf` (half-width, ISO-8859-1) and `bdf/shnm8x16r.bdf`
(half-width, JIS X 0201).

Derivation: the archive's `AUTHORS` (16-dot section, list dated
2000-10-08) lists 107 glyphs taken as-is from the X11-standard
`jiskan16` font, and the `shnmk16.bdf` header notes that some
characters of XFree86 `jiskanji16` are included as symbols' design
patterns; these sources state no other derivation. A
Mincho variant with the same coverage exists but is not adopted.

Licence: the in-archive `LICENSE` (2001, Electronic Font Open Laboratory)
places all font data, documentation and scripts in the Public Domain.
Because copyright cannot legally be abandoned under Japanese law, the
authors declare they will not exercise their rights, making the grant
effectively/substantively Public Domain: free modification, format
conversion, embedding and redistribution, entirely without warranty.
The glyphs retain these original terms and are **not** relicensed as
MIT. The builder and converter code in this project is MIT, which does
not change the glyph terms. The Japanese licence text is quoted verbatim
in `THIRD_PARTY.md`, which also carries the full licence composition
table. The derivation from Unifont (SIL OFL 1.1, upstream GPL conditions)
is unchanged for the experimental Unifont path; see `KANJI.md`.

Font originals and generated ROMs are not committed to this repository;
they are downloaded and built locally under `build/kanji-font/`
(see the reproducible procedure in `KANJI.md`).

Provenance is machine-checked (CR-01): the converter's `--manifest`
output records the font name/version, licence identifier and text
(`PublicDomain-Shinonome`; glyphs not relicensed as MIT), input BDF
SHA-256s and glyph counts, and the output HEX SHA-256 and line count.
The builder's `--manifest` (and `--strict`, which also pins the HEX
SHA-256 and the 6,879/95/63 glyph counts) verifies the manifest
against the actual HEX file before any ROM is written, so the
Shinonome provenance string in a generated ROM is no longer bare
self-declaration. See `THIRD_PARTY.md` for the licence composition.

## Open questions

* The 3DO name and its compatibility implications are an Owner/legal
  question, not resolved by this document.
* Copyright-holder naming is resolved: `loach` (the name in `LICENSE`) and
  the GitHub account name `mao2009` are the same Owner. Copyright notices
  for the Owner's own work in this repository (including the logo asset and
  its converter) are unified under `loach`. Account names in URLs (for
  example GitHub Sponsors) are identifiers, not copyright holders, and are
  unchanged. Third-party copyright notices are not altered.
* RePlay3DO's own license is an Owner decision tracked in that project; this
  document does not change it.
