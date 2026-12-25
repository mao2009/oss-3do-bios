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
characters.  When the BDF declares FONTBOUNDINGBOX, BBX must equal it
exactly (size and x/y offsets; the Shinonome contract is (16,16,0,-2)
full / (8,16,0,-2) half); no crop/pad/offset normalisation is performed.  Violations abort with a non-zero exit naming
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


def _strict_int(token: str) -> int | None:
    """Parse an ASCII decimal integer token, or return None if malformed.

    ``int()`` alone would also accept underscores (``1_0``) and non-ASCII
    decimal digits; BDF integer fields must be plain ASCII decimal.
    """
    digits = token[1:] if token[:1] in "+-" else token
    if not digits or any(char not in "0123456789" for char in digits):
        return None
    return int(token)


def _parse_ints(
    parts: list[str], glyph: Glyph, keyword: str, count: int, line_no: int | None = None
) -> tuple[int, ...]:
    where = f"line {line_no}: " if line_no is not None else ""
    malformed = (
        f"{where}glyph {_glyph_label(glyph)}: malformed {keyword} line "
        f"(expected {count} integers, got {' '.join(parts[1:])!r})"
    )
    if len(parts) != count + 1:
        raise ConverterError(malformed)
    values = tuple(_strict_int(part) for part in parts[1:])
    if any(value is None for value in values):
        raise ConverterError(malformed)
    return values  # type: ignore[return-value]


def _glyph_label(glyph: Glyph) -> str:
    encoding = "?" if glyph.encoding is None else str(glyph.encoding)
    return f"{glyph.name or '<unnamed>'} (ENCODING {encoding})"


def parse_bdf(path: Path | str) -> list[Glyph]:
    """Parse a BDF file into glyph records, in file order.

    Duplicate ENCODING values across glyphs are preserved (as a list) so
    that the conversion step can report them as duplicate codepoints.
    Duplicate attributes *within* one glyph are a hard error instead.

    The parser is strict and token-based: a keyword is recognised only
    when it is the whole first token of a line, so e.g. a ``BBXFOO`` line
    or a ``COMMENT`` mentioning ``BBX`` is never parsed as ``BBX``, and a
    bitmap row is data even if it starts with keyword-like text.
    Required per-glyph attributes (ENCODING, DWIDTH, BBX, BITMAP), the
    STARTFONT/CHARS/ENDFONT frame, and the glyph count declared by CHARS
    are all enforced; every failure raises ConverterError naming the
    glyph and/or line.  The file is decoded as strict UTF-8: undecodable
    bytes are an error naming the byte offset, never silently replaced.

    Coordinate contract, measured on the complete Shinonome 0.9.11p1 set
    (shnmk16: 6879 glyphs; shnm8x16a/shnm8x16r: 221 glyphs each; zero
    deviating glyphs): FONTBOUNDINGBOX is ``16 16 0 -2`` (full) / ``8 16
    0 -2`` (half), FONT_ASCENT 14 and FONT_DESCENT 2 in all three files
    (ascent + descent == bounding-box height 16, bounding-box ymin ==
    -descent), and every glyph's BBX is exactly the FONTBOUNDINGBOX
    tuple with DWIDTH ``(bbox width, 0)``.  When a file declares a
    FONTBOUNDINGBOX this parser therefore requires each glyph's BBX to
    equal it exactly (size and x/y offsets) rather than ignoring the
    offsets; FONT_ASCENT/FONT_DESCENT, when present, are cross-checked
    against it.
    """
    raw = Path(path).read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ConverterError(
            f"{path}: invalid UTF-8 at byte offset {exc.start}: {exc.reason}"
        ) from None
    glyphs: list[Glyph] = []
    current: Glyph | None = None
    in_bitmap = False
    seen_bitmap = False
    seen_startfont = False
    seen_endfont = False
    in_properties = False
    properties_declared: int | None = None
    properties_seen = 0
    chars_declared: int | None = None
    font_bbox: tuple[int, int, int, int] | None = None
    font_ascent: int | None = None
    font_descent: int | None = None
    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            if current is not None and in_bitmap:
                raise ConverterError(
                    f"line {line_no}: glyph {_glyph_label(current)}: "
                    "blank line inside BITMAP"
                )
            continue
        if seen_endfont:
            raise ConverterError(
                f"line {line_no}: content after ENDFONT: {line!r}"
            )
        parts = line.split()
        keyword = parts[0]
        if not seen_startfont:
            if keyword != "STARTFONT":
                raise ConverterError(
                    f"line {line_no}: expected STARTFONT as first "
                    f"non-blank line, got {line!r}"
                )
            if len(parts) != 2 or _strict_int(parts[1].split(".")[0]) is None \
                    or len(parts[1].split(".")) != 2 \
                    or _strict_int(parts[1].split(".")[1]) is None:
                raise ConverterError(
                    f"line {line_no}: malformed STARTFONT line {line!r} "
                    "(expected 'STARTFONT <major>.<minor>')"
                )
            seen_startfont = True
            continue
        if keyword == "STARTFONT":
            raise ConverterError(f"line {line_no}: duplicate STARTFONT")
        if keyword == "ENDFONT":
            if in_properties:
                raise ConverterError(
                    f"line {line_no}: ENDFONT inside STARTPROPERTIES "
                    "(missing ENDPROPERTIES)"
                )
            if current is not None:
                raise ConverterError(
                    f"line {line_no}: glyph {_glyph_label(current)}: "
                    "ENDFONT before ENDCHAR (unterminated record)"
                )
            if len(parts) != 1:
                raise ConverterError(f"line {line_no}: malformed ENDFONT line {line!r}")
            seen_endfont = True
            continue
        if in_properties:
            if keyword != "ENDPROPERTIES":
                properties_seen += 1
            if keyword == "ENDPROPERTIES":
                if len(parts) != 1:
                    raise ConverterError(
                        f"line {line_no}: malformed ENDPROPERTIES line {line!r}"
                    )
                if properties_declared is not None and properties_seen != properties_declared:
                    raise ConverterError(
                        f"line {line_no}: STARTPROPERTIES declares "
                        f"{properties_declared} properties but "
                        f"{properties_seen} were given"
                    )
                in_properties = False
            elif keyword in ("FONT_ASCENT", "FONT_DESCENT"):
                seen = font_ascent if keyword == "FONT_ASCENT" else font_descent
                if seen is not None:
                    raise ConverterError(f"line {line_no}: duplicate {keyword}")
                value = _strict_int(parts[1]) if len(parts) == 2 else None
                if value is None:
                    raise ConverterError(
                        f"line {line_no}: malformed {keyword} line {line!r}"
                    )
                if keyword == "FONT_ASCENT":
                    font_ascent = value
                else:
                    font_descent = value
            continue
        if keyword == "STARTPROPERTIES":
            if current is not None:
                raise ConverterError(
                    f"line {line_no}: glyph {_glyph_label(current)}: "
                    "STARTPROPERTIES inside glyph record"
                )
            if properties_declared is not None:
                raise ConverterError(f"line {line_no}: duplicate STARTPROPERTIES")
            if len(parts) != 2 or _strict_int(parts[1]) is None:
                raise ConverterError(
                    f"line {line_no}: malformed STARTPROPERTIES line {line!r}"
                )
            properties_declared = _strict_int(parts[1])
            properties_seen = 0
            in_properties = True
            continue
        if keyword == "STARTCHAR":
            if current is not None:
                raise ConverterError(
                    f"line {line_no}: glyph {_glyph_label(current)}: STARTCHAR "
                    "before ENDCHAR (unterminated record)"
                )
            name_parts = line.split(None, 1)
            if len(name_parts) != 2 or not name_parts[1].strip():
                raise ConverterError(
                    f"line {line_no}: STARTCHAR without a glyph name: {line!r}"
                )
            current = Glyph(name=name_parts[1].strip())
            in_bitmap = False
            seen_bitmap = False
            continue
        if keyword == "ENDCHAR":
            if current is None:
                raise ConverterError(f"line {line_no}: ENDCHAR without STARTCHAR")
            if len(parts) != 1:
                raise ConverterError(
                    f"line {line_no}: glyph {_glyph_label(current)}: "
                    f"malformed ENDCHAR line {line!r}"
                )
            missing = []
            if current.encoding is None:
                missing.append("ENCODING")
            if current.dwidth is None:
                missing.append("DWIDTH")
            if current.bbx is None:
                missing.append("BBX")
            if not seen_bitmap:
                missing.append("BITMAP")
            if missing:
                raise ConverterError(
                    f"line {line_no}: glyph {_glyph_label(current)}: missing "
                    f"{', '.join(missing)} before ENDCHAR"
                )
            if font_bbox is not None and current.bbx != font_bbox:
                raise ConverterError(
                    f"line {line_no}: glyph {_glyph_label(current)}: BBX "
                    f"{current.bbx} != FONTBOUNDINGBOX {font_bbox}"
                )
            glyphs.append(current)
            current = None
            in_bitmap = False
            seen_bitmap = False
            continue
        if current is not None:
            if in_bitmap:
                if keyword == "BITMAP":
                    raise ConverterError(
                        f"line {line_no}: glyph {_glyph_label(current)}: "
                        "duplicate BITMAP"
                    )
                current.rows.append(line)
                continue
            if keyword == "BITMAP":
                if len(parts) != 1:
                    raise ConverterError(
                        f"line {line_no}: glyph {_glyph_label(current)}: "
                        f"malformed BITMAP line {line!r}"
                    )
                in_bitmap = True
                seen_bitmap = True
            elif keyword == "ENCODING":
                if current.encoding is not None:
                    raise ConverterError(
                        f"line {line_no}: glyph {_glyph_label(current)}: "
                        "duplicate ENCODING"
                    )
                value = _strict_int(parts[1]) if len(parts) == 2 else None
                if value is None:
                    raise ConverterError(
                        f"line {line_no}: glyph {_glyph_label(current)}: "
                        f"malformed ENCODING line {line!r}"
                    )
                current.encoding = value
            elif keyword == "DWIDTH":
                if current.dwidth is not None:
                    raise ConverterError(
                        f"line {line_no}: glyph {_glyph_label(current)}: "
                        "duplicate DWIDTH"
                    )
                values = _parse_ints(parts, current, "DWIDTH", 2, line_no)
                current.dwidth = (values[0], values[1])
            elif keyword == "BBX":
                if current.bbx is not None:
                    raise ConverterError(
                        f"line {line_no}: glyph {_glyph_label(current)}: "
                        "duplicate BBX"
                    )
                values = _parse_ints(parts, current, "BBX", 4, line_no)
                current.bbx = (values[0], values[1], values[2], values[3])
            # All other records (SWIDTH, COMMENT, ...) are irrelevant here.
            continue
        if keyword == "CHARS":
            if chars_declared is not None:
                raise ConverterError(f"line {line_no}: duplicate CHARS")
            value = _strict_int(parts[1]) if len(parts) == 2 else None
            if value is None or value < 0:
                raise ConverterError(f"line {line_no}: malformed CHARS line {line!r}")
            if glyphs:
                raise ConverterError(
                    f"line {line_no}: CHARS after STARTCHAR records"
                )
            chars_declared = value
        elif keyword == "FONTBOUNDINGBOX":
            if font_bbox is not None:
                raise ConverterError(f"line {line_no}: duplicate FONTBOUNDINGBOX")
            if glyphs:
                raise ConverterError(
                    f"line {line_no}: FONTBOUNDINGBOX after STARTCHAR records"
                )
            if len(parts) != 5:
                raise ConverterError(
                    f"line {line_no}: malformed FONTBOUNDINGBOX line {line!r}"
                )
            bbox_values = tuple(_strict_int(part) for part in parts[1:])
            if any(value is None for value in bbox_values):
                raise ConverterError(
                    f"line {line_no}: malformed FONTBOUNDINGBOX line {line!r}"
                )
            font_bbox = bbox_values  # type: ignore[assignment]
        elif keyword in ("ENCODING", "DWIDTH", "BBX", "BITMAP"):
            raise ConverterError(
                f"line {line_no}: {keyword} outside a glyph record"
            )
        # All other top-level records (FONT, SIZE, COMMENT, ...) are
        # irrelevant here.
    if current is not None:
        raise ConverterError(
            f"glyph {_glyph_label(current)}: unterminated record (missing ENDCHAR)"
        )
    if not seen_startfont:
        raise ConverterError("missing STARTFONT")
    if not seen_endfont:
        raise ConverterError("missing ENDFONT")
    if chars_declared is None:
        raise ConverterError("missing CHARS declaration")
    if chars_declared != len(glyphs):
        raise ConverterError(
            f"CHARS declares {chars_declared} glyphs but the file "
            f"contains {len(glyphs)}"
        )
    if font_bbox is not None and font_descent is not None:
        if font_bbox[3] != -font_descent:
            raise ConverterError(
                f"FONTBOUNDINGBOX ymin {font_bbox[3]} != -FONT_DESCENT "
                f"{-font_descent}"
            )
        if font_ascent is not None and font_ascent + font_descent != font_bbox[1]:
            raise ConverterError(
                f"FONT_ASCENT {font_ascent} + FONT_DESCENT {font_descent} "
                f"!= FONTBOUNDINGBOX height {font_bbox[1]}"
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
