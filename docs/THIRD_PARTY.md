# Third-party notices

This file records the third-party components this project uses and the
licence terms that apply to each. It is not a legal opinion.

## Licence composition

| Component | Licence | Terms applying to output |
| --- | --- | --- |
| BIOS firmware (`src/`, `ld/`) | MIT | — |
| Kanji ROM builder (`tools/kanji-rom-builder/`) | MIT | builder code only |
| BDF converter (`tools/bdf_to_kanji_hex.py`) | MIT | converter code only |
| Shinonome Gothic 16 glyphs | Public Domain (effective; see below) | original PD-effective terms retained; glyphs are **not** relicensed as MIT |
| Unifont glyphs (experimental path) | SIL OFL 1.1; upstream font distribution also carries GPL conditions | Unifont-derived experimental ROMs retain OFL-1.1 (and upstream GPL) conditions; not MIT |

## Shinonome Gothic 16

- Font: Shinonome Gothic 16 (東雲ゴシック16), family "Shinonome 16dot",
  version 0.9.11p1.
- Original design: Yasuyuki Furukawa (2000). Maintained by the Electronic
  Font Open Laboratory (`/efont/`).
- Official source:
  <http://openlab.jp/efont/dist/shinonome/shinonome-0.9.11p1.tar.bz2>
- Tarball SHA-256:
  `95663c95c92ba5765f63ccbdf033eb93b707be01812a989c548db943479c838f`
- Files used: `bdf/shnmk16.bdf` (full JIS X 0208),
  `bdf/shnm8x16a.bdf` (half-width, ISO-8859-1 → ASCII),
  `bdf/shnm8x16r.bdf` (half-width, JIS X 0201 → half-width katakana).
- Derivation: the archive's `AUTHORS` (16-dot section, list dated
  2000-10-08) lists 107 glyphs taken as-is from the X11-standard
  `jiskan16` font; the `shnmk16.bdf` header likewise notes that some
  characters of XFree86 `jiskanji16` are included as symbols' design
  patterns. No other derivation is stated in these sources. A Mincho
  variant with the same coverage exists but is not adopted; Gothic 16
  is the standard.

Licence (in-archive `LICENSE`, 2001, Electronic Font Open Laboratory),
quoted verbatim:

> このアーカイブに含まれるすべてのフォントデータ、ドキュメント、スクリプト類はすべて Public Domain で提供されています。
> 但し、日本に於いては現時点で著作権を放棄することは法律上不可能であり、AUTHORS に列挙されている作者がその権利を行使しないと宣言することで実質的な Public Domain であるとします。
> 自由な改造、他フォーマットへの変換、組込み、再配布を行うことができます。同時に、これらはすべて完全に無保証です。

English summary: all font data, documentation and scripts in the archive
are provided as Public Domain. Because copyright cannot legally be
abandoned under Japanese law at present, the authors listed in `AUTHORS`
declare that they will not exercise their rights, making the work
effectively/substantively Public Domain. Free modification, conversion
to other formats, embedding and redistribution are permitted. The work
is entirely without warranty.

The font originals are not redistributed from this repository, and
neither is any ROM generated from them; ROMs are built locally from the
official tarball (see `KANJI.md`).

Provenance manifest (CR-01): `tools/bdf_to_kanji_hex.py --manifest`
writes a JSON manifest recording this font name/version, the licence
identifier `PublicDomain-Shinonome` (a local identifier for the upstream
terms above, with the licence text spelled out in the manifest), the
SHA-256 and glyph count of each input BDF, and the SHA-256 and line
count of the generated HEX file. `kanji-rom-builder --manifest`
verifies that manifest against the HEX file before writing any ROM,
and `--strict` additionally pins the HEX hash and per-input glyph
counts to the known Shinonome 0.9.11p1 values. The manifest changes
nothing about the licence composition above: the glyphs remain under
their original effectively-Public-Domain terms and are not relicensed
as MIT (only the converter and builder code are MIT).

## Unifont (experimental path)

ROMs generated from Unifont `.hex` data are experimental. Unifont is
distributed under SIL OFL 1.1, and the upstream font distribution also
carries GPL conditions. Such ROMs are not MIT-licensed and must retain
those conditions. This path is unchanged; the standard Shinonome path
above is separate from it.

## Reserved candidate: Izumi16

Izumi16 (by Yu Izumi, Public Domain) is recorded here only as a reserved
backup candidate font. It is not adopted; Shinonome Gothic 16 remains
the standard.
