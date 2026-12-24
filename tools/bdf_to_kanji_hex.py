#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Convert Shinonome 16-dot BDF fonts to a Unicode HEX file.

Inputs (all required):

* ``--full``: the JIS X 0208 full-width font.  Each glyph's ENCODING is
  ``(ku + 0x20) << 8 | (ten + 0x20)``.  The ku-ten pair is converted to a
  Shift_JIS byte pair and decoded with Python's ``cp932`` codec (not strict
  ``shift_jis``: cp932 matches the behaviour needed here at the ambiguous
  code points, and was verified against the reference mapping).
* ``--half-ascii``: the ISO-8859-1 half-width font.  Only ENCODING
  0x20..0x7E is used, mapped to U+0020..U+007E.
* ``--half-katakana``: the JIS X 0201 half-width font.  Only ENCODING
  0xA1..0xDF is used, mapped to U+FF61..U+FF9F.

Glyphs outside those ranges in the half-width files are ignored.

Output: one line per glyph, ``"%04X:"`` followed by the concatenated
uppercase bitmap-row hex and a newline, sorted by codepoint ascending.

Every converted glyph, including full-width glyphs that have no ROM slot
in the downstream builder (for example ku84 ten5/ten6), is emitted as a
HEX line; this converter deliberately contains no ROM slot logic and the
builder ignores lines it has no slot for.  For the complete Shinonome
0.9.11 set this emits 6879 + 95 + 63 = 7037 lines, of which the builder
stores 7035.

Validation is strict and loud: a converted glyph must have BBX width/height
exactly 16x16 (full) or 8x16 (half), DWIDTH exactly (16, 0) / (8, 0),
exactly 16 bitmap rows, and rows of exactly 4 (full) or 2 (half) hex
characters.  BBX x/y offsets are not checked and no crop/pad/offset
normalisation is performed.  Violations abort with a non-zero exit naming
the glyph.  A duplicate Unicode codepoint across all outputs is likewise
a hard error.  Glyphs whose Shift_JIS pair does not decode under cp932 to
exactly one character are collected as unconvertible: they are reported in
the summary and on stderr, and the conversion exits non-zero without
writing output (the complete Shinonome set has none).

With ``--manifest PATH``, after the HEX file is written successfully
this converter also writes a JSON provenance manifest there: the
font name/version and licence identifier, the SHA-256 and converted
glyph count of each input BDF, and the SHA-256 (re-read from disk)
and line count of the HEX output. A manifest write failure is a
hard error. Without ``--manifest`` the behaviour is unchanged.

Python 3 standard library only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

__all__ = [
    "ConverterError",
    "Glyph",
    "ConversionResult",
    "ku_ten_to_sjis",
    "ku_ten_to_unicode",
    "build_manifest",
    "parse_bdf",
    "convert_bdfs",
    "main",
]


class ConverterError(ValueError):
    """A BDF file or glyph failed validation."""


@dataclass
class Glyph:
    """One parsed BDF CHAR record."""

    name: str
    encoding: int | None = None
    dwidth: tuple[int, int] | None = None
    bbx: tuple[int, int, int, int] | None = None
    rows: list[str] = field(default_factory=list)


@dataclass
class ConversionResult:
    """Converted HEX lines plus per-source counts and unconvertibles."""

    lines: dict[int, str]
    full_count: int
    half_ascii_count: int
    half_katakana_count: int
    unconvertible: list[str]


def ku_ten_to_sjis(ku: int, ten: int) -> bytes:
    """Return the Shift_JIS byte pair for a JIS X 0208 ku-ten pair."""
    if not (1 <= ku <= 94 and 1 <= ten <= 94):
        raise ValueError(f"ku-ten out of range: ku={ku} ten={ten} (expected 1..94)")
    lead = 0x81 + (ku - 1) // 2 if ku <= 62 else 0xE0 + (ku - 63) // 2
    if ku % 2 == 1:
        trail = ten + 0x3F if ten <= 63 else ten + 0x40
    else:
        trail = ten + 0x9E
    return bytes((lead, trail))


def ku_ten_to_unicode(ku: int, ten: int) -> str:
    """Decode a ku-ten pair to Unicode via its Shift_JIS pair (cp932)."""
    return ku_ten_to_sjis(ku, ten).decode("cp932")


def _parse_ints(parts: list[str], glyph: Glyph, keyword: str, count: int) -> tuple[int, ...]:
    if len(parts) != count + 1:
        raise ConverterError(
            f"glyph {_glyph_label(glyph)}: malformed {keyword} line "
            f"(expected {count} integers, got {' '.join(parts[1:])!r})"
        )
    try:
        return tuple(int(part) for part in parts[1:])
    except ValueError:
        raise ConverterError(
            f"glyph {_glyph_label(glyph)}: malformed {keyword} line "
            f"(expected {count} integers, got {' '.join(parts[1:])!r})"
        ) from None


def _glyph_label(glyph: Glyph) -> str:
    encoding = "?" if glyph.encoding is None else str(glyph.encoding)
    return f"{glyph.name or '<unnamed>'} (ENCODING {encoding})"


def parse_bdf(path: Path | str) -> list[Glyph]:
    """Parse a BDF file into glyph records, in file order.

    Duplicate ENCODING values are preserved (as a list) so that the
    conversion step can report them as duplicate codepoints.
    """
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    glyphs: list[Glyph] = []
    current: Glyph | None = None
    in_bitmap = False
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith("STARTCHAR"):
            if current is not None:
                raise ConverterError(
                    f"glyph {_glyph_label(current)}: STARTCHAR before "
                    "ENDCHAR (unterminated record)"
                )
            parts = line.split(None, 1)
            current = Glyph(name=parts[1].strip() if len(parts) == 2 else "")
            in_bitmap = False
            continue
        if line == "ENDCHAR":
            if current is not None:
                glyphs.append(current)
            current = None
            in_bitmap = False
            continue
        if current is None:
            continue
        if in_bitmap:
            if line:
                current.rows.append(line)
            continue
        if line == "BITMAP":
            in_bitmap = True
        elif line.startswith("ENCODING"):
            parts = line.split()
            if len(parts) != 2:
                raise ConverterError(
                    f"glyph {_glyph_label(current)}: malformed ENCODING line {line!r}"
                )
            try:
                current.encoding = int(parts[1])
            except ValueError:
                raise ConverterError(
                    f"glyph {_glyph_label(current)}: malformed ENCODING line {line!r}"
                ) from None
        elif line.startswith("DWIDTH"):
            values = _parse_ints(line.split(), current, "DWIDTH", 2)
            current.dwidth = (values[0], values[1])
        elif line.startswith("BBX"):
            values = _parse_ints(line.split(), current, "BBX", 4)
            current.bbx = (values[0], values[1], values[2], values[3])
        # All other records (SWIDTH, COMMENT, ...) are irrelevant here.
    if current is not None:
        raise ConverterError(
            f"glyph {_glyph_label(current)}: unterminated record (missing ENDCHAR)"
        )
    return glyphs


def _validated_hex(glyph: Glyph, width: int) -> str:
    """Validate one glyph's metrics/bitmap; return concatenated row hex."""
    label = _glyph_label(glyph)
    expected_row_len = 4 if width == 16 else 2
    if glyph.bbx is None:
        raise ConverterError(f"glyph {label}: missing BBX")
    if (glyph.bbx[0], glyph.bbx[1]) != (width, 16):
        raise ConverterError(
            f"glyph {label}: BBX size {glyph.bbx[0]}x{glyph.bbx[1]} "
            f"!= expected {width}x16 (BBX {glyph.bbx})"
        )
    if glyph.dwidth is None:
        raise ConverterError(f"glyph {label}: missing DWIDTH")
    if glyph.dwidth != (width, 0):
        raise ConverterError(
            f"glyph {label}: DWIDTH {glyph.dwidth} != expected ({width}, 0)"
        )
    if len(glyph.rows) != 16:
        raise ConverterError(
            f"glyph {label}: bitmap has {len(glyph.rows)} rows != expected 16"
        )
    for index, row in enumerate(glyph.rows):
        if len(row) != expected_row_len:
            raise ConverterError(
                f"glyph {label}: bitmap row {index} has {len(row)} hex "
                f"characters != expected {expected_row_len} ({row!r})"
            )
        if any(char not in "0123456789abcdefABCDEF" for char in row):
            raise ConverterError(
                f"glyph {label}: bitmap row {index} is not hex ({row!r})"
            )
    return "".join(glyph.rows).upper()


def _add_line(
    lines: dict[int, str],
    sources: dict[int, str],
    codepoint: int,
    hex_rows: str,
    source: str,
) -> None:
    if codepoint in lines:
        raise ConverterError(
            f"duplicate Unicode codepoint U+{codepoint:04X}: "
            f"{sources[codepoint]} and {source}"
        )
    lines[codepoint] = hex_rows
    sources[codepoint] = source


def convert_bdfs(
    full_path: Path | str,
    half_ascii_path: Path | str,
    half_katakana_path: Path | str,
) -> ConversionResult:
    """Convert the three BDF files to codepoint -> bitmap-hex lines.

    Raises ConverterError on any validation failure or duplicate
    codepoint.  Unconvertible full-width glyphs are collected in the
    result instead of raising, so the caller can report all of them.
    """
    lines: dict[int, str] = {}
    sources: dict[int, str] = {}
    unconvertible: list[str] = []

    full_count = 0
    for glyph in parse_bdf(full_path):
        hex_rows = _validated_hex(glyph, 16)
        if glyph.encoding is None:
            raise ConverterError(f"glyph {_glyph_label(glyph)}: missing ENCODING")
        if not 0 <= glyph.encoding <= 0xFFFF:
            unconvertible.append(
                f"full glyph {_glyph_label(glyph)}: "
                f"ENCODING {glyph.encoding} out of range"
            )
            continue
        ku = ((glyph.encoding >> 8) & 0xFF) - 0x20
        ten = (glyph.encoding & 0xFF) - 0x20
        source = f"full glyph {_glyph_label(glyph)} (ku{ku} ten{ten})"
        if not (1 <= ku <= 94 and 1 <= ten <= 94):
            unconvertible.append(f"{source}: ku-ten out of range")
            continue
        sjis = ku_ten_to_sjis(ku, ten)
        try:
            text = sjis.decode("cp932")
        except UnicodeDecodeError as exc:
            unconvertible.append(
                f"{source}: SJIS {sjis.hex().upper()} cp932 decode failed: {exc}"
            )
            continue
        if len(text) != 1:
            unconvertible.append(
                f"{source}: SJIS {sjis.hex().upper()} cp932 decoded to "
                f"{len(text)} characters, expected 1"
            )
            continue
        _add_line(lines, sources, ord(text), hex_rows, source)
        full_count += 1

    half_ascii_count = 0
    for glyph in parse_bdf(half_ascii_path):
        if glyph.encoding is None:
            raise ConverterError(f"glyph {_glyph_label(glyph)}: missing ENCODING")
        if not 0x20 <= glyph.encoding <= 0x7E:
            continue
        hex_rows = _validated_hex(glyph, 8)
        source = f"half-ascii glyph {_glyph_label(glyph)}"
        _add_line(lines, sources, glyph.encoding, hex_rows, source)
        half_ascii_count += 1

    half_katakana_count = 0
    for glyph in parse_bdf(half_katakana_path):
        if glyph.encoding is None:
            raise ConverterError(f"glyph {_glyph_label(glyph)}: missing ENCODING")
        if not 0xA1 <= glyph.encoding <= 0xDF:
            continue
        hex_rows = _validated_hex(glyph, 8)
        codepoint = 0xFF61 + (glyph.encoding - 0xA1)
        source = f"half-katakana glyph {_glyph_label(glyph)}"
        _add_line(lines, sources, codepoint, hex_rows, source)
        half_katakana_count += 1

    return ConversionResult(
        lines=lines,
        full_count=full_count,
        half_ascii_count=half_ascii_count,
        half_katakana_count=half_katakana_count,
        unconvertible=unconvertible,
    )


MANIFEST_FORMAT_VERSION = 1
MANIFEST_FONT_NAME = "Shinonome Gothic 16"
MANIFEST_FONT_VERSION = "0.9.11p1"
MANIFEST_LICENSE_ID = "PublicDomain-Shinonome"
MANIFEST_LICENSE_TEXT = (
    "Shinonome Gothic 16 glyphs are effectively Public Domain per the "
    "upstream LICENSE (the authors declare they will not exercise their "
    "rights); the glyphs are not relicensed as MIT."
)
MANIFEST_FORMAT = "unicode-hex-1bpp-rows"


def _sha256_of_file(path: Path | str) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def build_manifest(
    result: ConversionResult,
    full_path: Path | str,
    half_ascii_path: Path | str,
    half_katakana_path: Path | str,
    out_path: Path | str,
) -> dict:
    """Build the provenance manifest for a completed conversion.

    Input hashes are over the raw BDF file bytes; ``output_sha256`` is
    over the HEX file bytes re-read after writing, so the manifest
    describes the file actually produced.
    """
    return {
        "format_version": MANIFEST_FORMAT_VERSION,
        "font_name": MANIFEST_FONT_NAME,
        "font_version": MANIFEST_FONT_VERSION,
        "license_id": MANIFEST_LICENSE_ID,
        "license_text": MANIFEST_LICENSE_TEXT,
        "inputs": [
            {
                "file": Path(full_path).name,
                "sha256": _sha256_of_file(full_path),
                "glyphs": result.full_count,
                "role": "full",
            },
            {
                "file": Path(half_ascii_path).name,
                "sha256": _sha256_of_file(half_ascii_path),
                "glyphs": result.half_ascii_count,
                "role": "half-ascii",
            },
            {
                "file": Path(half_katakana_path).name,
                "sha256": _sha256_of_file(half_katakana_path),
                "glyphs": result.half_katakana_count,
                "role": "half-katakana",
            },
        ],
        "output_sha256": _sha256_of_file(out_path),
        "output_lines": len(result.lines),
        "format": MANIFEST_FORMAT,
    }


def _print_summary(result: ConversionResult) -> None:
    print(f"full: {result.full_count}")
    print(f"ascii: {result.half_ascii_count}")
    print(f"katakana: {result.half_katakana_count}")
    print(f"total lines: {len(result.lines)}")
    print(f"unconvertible: {len(result.unconvertible)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Convert Shinonome full-width (JIS X 0208), half-width ASCII "
            "(ISO-8859-1) and half-width katakana (JIS X 0201) BDF fonts "
            "to a Unicode HEX file. All convertible glyphs are emitted, "
            "including full-width glyphs with no downstream ROM slot "
            "(e.g. ku84 ten5/ten6); this tool has no ROM slot logic."
        )
    )
    parser.add_argument("--full", required=True, help="full-width JIS X 0208 BDF")
    parser.add_argument(
        "--half-ascii", required=True, help="half-width ISO-8859-1 BDF"
    )
    parser.add_argument(
        "--half-katakana", required=True, help="half-width JIS X 0201 BDF"
    )
    parser.add_argument("--out", required=True, help="output HEX file path")
    parser.add_argument(
        "--manifest",
        help=(
            "after writing the HEX file, write a JSON provenance "
            "manifest (input/output SHA-256, glyph counts, licence) "
            "to this path"
        ),
    )
    args = parser.parse_args(argv)

    try:
        result = convert_bdfs(args.full, args.half_ascii, args.half_katakana)
    except (ConverterError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    _print_summary(result)
    if result.unconvertible:
        print(
            f"error: unconvertible: {len(result.unconvertible)} "
            f"unconvertible glyph(s):",
            file=sys.stderr,
        )
        for item in result.unconvertible:
            print(f"  unconvertible: {item}", file=sys.stderr)
        return 1

    out_path = Path(args.out)
    try:
        if out_path.parent != Path("."):
            out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            "".join(
                f"{codepoint:04X}:{result.lines[codepoint]}\n"
                for codepoint in sorted(result.lines)
            ),
            encoding="utf-8",
        )
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if args.manifest is not None:
        try:
            manifest = build_manifest(
                result, args.full, args.half_ascii, args.half_katakana, out_path
            )
            manifest_path = Path(args.manifest)
            if manifest_path.parent != Path("."):
                manifest_path.parent.mkdir(parents=True, exist_ok=True)
            manifest_path.write_text(
                json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
            )
        except OSError as exc:
            print(f"error: writing manifest: {exc}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
