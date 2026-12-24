#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Independently verify a Kanji ROM against its BDF sources and HEX file.

This verifier deliberately does NOT import the converter
(``tools/bdf_to_kanji_hex.py``): it re-reads the BDF files with its own
minimal parser and re-derives every codepoint, ROM slot index and
1bpp->4bpp expansion from the layout documented in
``tools/kanji-rom-builder/src/main.rs`` and ``docs/KANJI.md``, so a bug
in the converter or builder cannot rubber-stamp itself.

Layout reimplemented here (from kanji-rom-builder/src/main.rs):

* ROM size 1 MiB; JFNT chunk at 0x84; half-width bitmaps at 0x108
  (``HALF_START = CHUNK_START + 0x84``), 159 slots x 64 bytes;
  full-width bitmaps at 0x28C8 (``FULL_START = CHUNK_START + 0x2844``),
  7148 slots x 128 bytes.  Copyright string at chunk-relative 0xE1E44.
* Half width: ASCII 0x20..0x7E -> slots 0..94 (slot = code - 0x20);
  half-width katakana codes 0xA0..0xDF -> slots 95..158
  (slot = 95 + (code - 0xA0)).  Code 0xA0 (slot 95) is reserved: it has
  a physical slot but no glyph source and must stay zero.  Glyph
  sources for 0xA1..0xDF are U+FF61..U+FF9F.
* Full width: a Shift_JIS pair maps to a JIS X 0208 ku/ten pair, then
  to a physical slot.  Slots are ordered by ku, then ten, 94 per ku,
  but only ku 1..=8 and ku 16..=84 have slots (ku 9..=15 and ku > 84
  have none); ku 47 ten 64..=94 have no valid code (reserved, blank);
  the physical cap of 7148 slots means ku 84 ten 1..=4 fit and
  ten >= 5 do not.  See ``sjis_full_slot`` below.
* Glyph expansion 1bpp -> 4bpp: 16 rows; per row the source bits are
  taken MSB-first, pixel x becomes nibble 0xF (set) or 0x0 (clear),
  even x in the high nibble, odd x in the low nibble.

Checks (all failures are collected and printed by name; exit 1 if any):

1. BDF side (own parser): full ENCODING is a JIS ku/ten code, converted
   ku/ten -> SJIS -> cp932 -> exactly one character; half-ascii
   0x20..0x7E -> U+0020..; half-katakana 0xA1..0xDF -> U+FF61...
   Glyphs outside the used ranges in the half files are ignored.
   Duplicate codepoints are failures.  Metrics are validated
   (BBX/DWIDTH exactly 16x16 / 8x16, 16 bitmap rows of the right
   hex width).
2. HEX side: the codepoint set and every glyph's bitmap hex must
   equal the BDF-derived set/bitmaps.
3. ``--strict-shinonome``: counts full 6879 / ascii 95 / katakana 63 /
   HEX total 7037; ku84 ten5 and ten6 present in HEX; the half-width
   0xA0 codepoint (U+FF60 = U+FF61 - 1) absent everywhere.
4. ROM side: for every expected stored glyph (full minus those with
   no slot, e.g. ku84 ten5/ten6; all used half glyphs) the ROM slot
   bytes must equal the 4bpp expansion of the source bitmap.
5. Slot hygiene: every slot not in the expected-stored set (reserved
   half slot 95 / code 0xA0, ku47 ten64..94 reserved slots, unassigned
   cells, ...) must be all zero.  ROM size must be exactly 1048576.

The ROM copyright/provenance string is reported for information only;
its correctness per source is covered by the builder's own tests.

Python 3 standard library only.
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field
from pathlib import Path

# --- Layout constants (reimplemented from kanji-rom-builder/src/main.rs) ---
ROM_SIZE = 1024 * 1024
CHUNK_START = 0x84
HALF_START = 0x108  # CHUNK_START + 0x84 (offsetHbitmap)
FULL_START = 0x28C8  # CHUNK_START + 0x2844 (offsetZbitmap)
COPYRIGHT_OFFSET = 0xE1E44  # chunk-relative
HALF_COUNT = 159
FULL_COUNT = 7148
HALF_GLYPH_BYTES = 64  # 8x16, 4bpp
FULL_GLYPH_BYTES = 128  # 16x16, 4bpp
SLOTS_PER_KU = 94


def ku_ten_to_sjis(ku: int, ten: int) -> bytes:
    """JIS X 0208 ku/ten -> Shift_JIS pair (spec formula)."""
    lead = 0x81 + (ku - 1) // 2 if ku <= 62 else 0xE0 + (ku - 63) // 2
    if ku % 2 == 1:
        trail = ten + 0x3F if ten <= 63 else ten + 0x40
    else:
        trail = ten + 0x9E
    return bytes((lead, trail))


def sjis_full_slot(high: int, low: int) -> int | None:
    """Shift_JIS pair -> physical full-width slot, or None if no slot.

    Mirrors ``sjis_full_index`` in the builder: leads 0x81..=0x9F start
    at ku 1,3,5,... and 0xE0..=0xFC at ku 63,65,...; trails
    0x40..=0x7E (odd ku, ten 1..63), 0x80..=0x9E (odd ku, ten 64..94),
    0x9F..=0xFC (even ku, ten 1..94); ku47 ten64..94 excluded; only
    ku 1..=8 and 16..=84 have physical blocks; slot capped below
    FULL_COUNT (ku84 ten1..4 fit, ten5+ do not).
    """
    if 0x81 <= high <= 0x9F:
        first_ku = 1 + 2 * (high - 0x81)
    elif 0xE0 <= high <= 0xFC:
        first_ku = 63 + 2 * (high - 0xE0)
    else:
        return None
    if 0x40 <= low <= 0x7E:
        ku, ten = first_ku, low - 0x3F
    elif 0x80 <= low <= 0x9E:
        ku, ten = first_ku, low - 0x40
    elif 0x9F <= low <= 0xFC:
        ku, ten = first_ku + 1, low - 0x9E
    else:
        return None
    if ku == 47 and 64 <= ten <= 94:
        return None
    if 1 <= ku <= 8:
        block = ku - 1
    elif 16 <= ku <= 84:
        block = 8 + (ku - 16)
    else:
        return None
    slot = block * SLOTS_PER_KU + (ten - 1)
    if slot >= FULL_COUNT:
        return None
    return slot


def full_slot_to_ku_ten(slot: int) -> tuple[int, int]:
    """Inverse of the slot numbering: physical slot -> (ku, ten)."""
    block, rem = divmod(slot, SLOTS_PER_KU)
    ten = rem + 1
    ku = block + 1 if block < 8 else block - 8 + 16
    return ku, ten


def half_slot_description(slot: int) -> str:
    if slot < 95:
        return f"half-ascii code 0x{0x20 + slot:02X}"
    if slot == 95:
        return "half-katakana code 0xA0 (reserved slot 95)"
    return f"half-katakana code 0x{0xA0 + (slot - 95):02X}"


def expand_1bpp_to_4bpp(data: bytes, width: int) -> bytes:
    """8x16 or 16x16 1bpp bitmap -> 4bpp, MSB-first, high nibble first."""
    bytes_per_row_in = width // 8
    bytes_per_row_out = width // 2
    out = bytearray(16 * bytes_per_row_out)
    for row in range(16):
        for x in range(width):
            bit = (data[row * bytes_per_row_in + x // 8] >> (7 - (x % 8))) & 1
            nibble = 0xF if bit else 0x0
            idx = row * bytes_per_row_out + x // 2
            if x % 2 == 0:
                out[idx] = nibble << 4
            else:
                out[idx] |= nibble
    return bytes(out)


# --- Own minimal BDF parser (independent of the converter) ------------------


@dataclass
class BdfGlyph:
    name: str = ""
    encoding: int | None = None
    dwidth: tuple[int, int] | None = None
    bbx: tuple[int, int, int, int] | None = None
    rows: list[str] = field(default_factory=list)


def parse_bdf(path: Path, failures: list[str]) -> list[BdfGlyph]:
    """Parse BDF CHAR records; structural problems become failures."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        failures.append(f"[bdf] cannot read {path}: {exc}")
        return []
    glyphs: list[BdfGlyph] = []
    current: BdfGlyph | None = None
    in_bitmap = False

    def label(g: BdfGlyph) -> str:
        enc = "?" if g.encoding is None else str(g.encoding)
        return f"{g.name or '<unnamed>'} (ENCODING {enc}) in {path.name}"

    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("STARTCHAR"):
            if current is not None:
                failures.append(
                    f"[bdf] glyph {label(current)}: STARTCHAR before ENDCHAR"
                )
            parts = line.split(None, 1)
            current = BdfGlyph(name=parts[1].strip() if len(parts) == 2 else "")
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
            value = None
            if len(parts) == 2:
                try:
                    value = int(parts[1])
                except ValueError:
                    value = None
            if value is None:
                failures.append(
                    f"[bdf] glyph {label(current)}: malformed ENCODING {line!r}"
                )
            else:
                current.encoding = value
        elif line.startswith("DWIDTH") or line.startswith("BBX"):
            keyword = line.split(None, 1)[0]
            count = 2 if keyword == "DWIDTH" else 4
            parts = line.split()
            values = None
            if len(parts) == count + 1:
                try:
                    values = tuple(int(p) for p in parts[1:])
                except ValueError:
                    values = None
            if values is None:
                failures.append(
                    f"[bdf] glyph {label(current)}: malformed {keyword} {line!r}"
                )
            elif keyword == "DWIDTH":
                current.dwidth = (values[0], values[1])
            else:
                current.bbx = values  # type: ignore[assignment]
    if current is not None:
        failures.append(f"[bdf] glyph {label(current)}: unterminated record")
    return glyphs


@dataclass
class ExpectedGlyph:
    codepoint: int
    bitmap: bytes  # 1bpp source bytes (32 full / 16 half)
    label: str  # human-readable identity, e.g. "full ku1 ten33 U+FF5E"
    width: int
    ku: int | None = None
    ten: int | None = None
    half_code: int | None = None


def _validate_bitmap(
    glyph: BdfGlyph, width: int, label: str, failures: list[str]
) -> bytes | None:
    expected_row_len = 4 if width == 16 else 2
    ok = True
    if glyph.bbx is None:
        failures.append(f"[bdf] glyph {label}: missing BBX")
        ok = False
    elif (glyph.bbx[0], glyph.bbx[1]) != (width, 16):
        failures.append(
            f"[bdf] glyph {label}: BBX {glyph.bbx[0]}x{glyph.bbx[1]}"
            f" != expected {width}x16"
        )
        ok = False
    if glyph.dwidth is None:
        failures.append(f"[bdf] glyph {label}: missing DWIDTH")
        ok = False
    elif glyph.dwidth != (width, 0):
        failures.append(
            f"[bdf] glyph {label}: DWIDTH {glyph.dwidth} != expected ({width}, 0)"
        )
        ok = False
    if len(glyph.rows) != 16:
        failures.append(
            f"[bdf] glyph {label}: bitmap has {len(glyph.rows)} rows != 16"
        )
        ok = False
    for index, row in enumerate(glyph.rows):
        if len(row) != expected_row_len:
            failures.append(
                f"[bdf] glyph {label}: bitmap row {index} has {len(row)}"
                f" hex chars != {expected_row_len} ({row!r})"
            )
            ok = False
        elif any(c not in "0123456789abcdefABCDEF" for c in row):
            failures.append(
                f"[bdf] glyph {label}: bitmap row {index} not hex ({row!r})"
            )
            ok = False
    if not ok:
        return None
    return bytes.fromhex("".join(glyph.rows).upper())


def build_expected(
    full_path: Path, half_ascii_path: Path, half_katakana_path: Path,
    failures: list[str],
) -> tuple[dict[int, ExpectedGlyph], dict[str, int], list[int]]:
    """BDF-derived codepoint -> glyph map, per-source counts, A0 encodings."""
    expected: dict[int, ExpectedGlyph] = {}
    counts = {"full": 0, "ascii": 0, "katakana": 0}
    a0_encodings: list[int] = []  # encodings == 0xA0 seen in katakana BDF

    def add(glyph: ExpectedGlyph, source: str) -> None:
        if glyph.codepoint in expected:
            failures.append(
                f"[bdf] duplicate codepoint U+{glyph.codepoint:04X}:"
                f" {expected[glyph.codepoint].label} and {glyph.label}"
            )
            return
        expected[glyph.codepoint] = glyph
        counts[source] += 1

    # Full-width JIS X 0208.
    for g in parse_bdf(full_path, failures):
        label = f"full {g.name} (ENCODING {g.encoding})"
        if g.encoding is None:
            failures.append(f"[bdf] glyph {label}: missing ENCODING")
            continue
        ku = ((g.encoding >> 8) & 0xFF) - 0x20
        ten = (g.encoding & 0xFF) - 0x20
        bitmap = _validate_bitmap(g, 16, label, failures)
        if not (1 <= ku <= 94 and 1 <= ten <= 94):
            failures.append(
                f"[bdf] glyph {label}: ku{ku} ten{ten} out of range 1..94"
            )
            continue
        sjis = ku_ten_to_sjis(ku, ten)
        try:
            decoded = sjis.decode("cp932")
        except UnicodeDecodeError as exc:
            failures.append(
                f"[bdf] glyph {label} ku{ku} ten{ten} SJIS {sjis.hex().upper()}:"
                f" cp932 decode failed: {exc}"
            )
            continue
        if len(decoded) != 1:
            failures.append(
                f"[bdf] glyph {label} ku{ku} ten{ten} SJIS {sjis.hex().upper()}:"
                f" cp932 decoded to {len(decoded)} chars, expected 1"
            )
            continue
        if bitmap is None:
            continue
        cp = ord(decoded)
        add(
            ExpectedGlyph(
                codepoint=cp, bitmap=bitmap, width=16, ku=ku, ten=ten,
                label=f"full ku{ku} ten{ten} U+{cp:04X}",
            ),
            "full",
        )

    # Half-width ASCII file: only 0x20..0x7E used.
    for g in parse_bdf(half_ascii_path, failures):
        if g.encoding is None:
            failures.append(
                f"[bdf] half-ascii glyph {g.name}: missing ENCODING"
            )
            continue
        if not 0x20 <= g.encoding <= 0x7E:
            continue
        label = f"half-ascii code 0x{g.encoding:02X} U+{g.encoding:04X} ({g.name})"
        bitmap = _validate_bitmap(g, 8, label, failures)
        if bitmap is None:
            continue
        add(
            ExpectedGlyph(
                codepoint=g.encoding, bitmap=bitmap, width=8,
                half_code=g.encoding, label=label,
            ),
            "ascii",
        )

    # Half-width katakana file: only 0xA1..0xDF used.
    for g in parse_bdf(half_katakana_path, failures):
        if g.encoding is None:
            failures.append(
                f"[bdf] half-katakana glyph {g.name}: missing ENCODING"
            )
            continue
        if g.encoding == 0xA0:
            a0_encodings.append(g.encoding)
        if not 0xA1 <= g.encoding <= 0xDF:
            continue
        cp = 0xFF61 + (g.encoding - 0xA1)
        label = (
            f"half-katakana code 0x{g.encoding:02X} U+{cp:04X} ({g.name})"
        )
        bitmap = _validate_bitmap(g, 8, label, failures)
        if bitmap is None:
            continue
        add(
            ExpectedGlyph(
                codepoint=cp, bitmap=bitmap, width=8,
                half_code=g.encoding, label=label,
            ),
            "katakana",
        )
    return expected, counts, a0_encodings


def parse_hex_file(path: Path, failures: list[str]) -> tuple[dict[int, str], int]:
    """HEX file -> {codepoint: uppercase hex}, plus physical line count."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        failures.append(f"[hex] cannot read {path}: {exc}")
        return {}, 0
    result: dict[int, str] = {}
    line_count = 0
    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        line_count += 1
        if line.count(":") != 1:
            failures.append(f"[hex] line {lineno}: malformed line {line!r}")
            continue
        cp_text, hex_text = line.split(":")
        try:
            cp = int(cp_text.strip(), 16)
        except ValueError:
            failures.append(
                f"[hex] line {lineno}: bad codepoint {cp_text!r} in {line!r}"
            )
            continue
        hex_upper = hex_text.strip().upper()
        if len(hex_upper) not in (32, 64) or any(
            c not in "0123456789ABCDEF" for c in hex_upper
        ):
            failures.append(
                f"[hex] U+{cp:04X} line {lineno}: bitmap hex must be 32 or"
                f" 64 hex chars, got {len(hex_upper)} ({hex_text!r})"
            )
            continue
        if cp in result:
            failures.append(f"[hex] duplicate codepoint U+{cp:04X} line {lineno}")
            continue
        result[cp] = hex_upper
    return result, line_count


def exclusion_reason(glyph: ExpectedGlyph) -> str:
    if glyph.ku is not None and glyph.ten is not None:
        if glyph.ku == 47 and 64 <= glyph.ten <= 94:
            return "ku47 ten64..94 reserved, no valid code in layout"
        if not (1 <= glyph.ku <= 8 or 16 <= glyph.ku <= 84):
            return "ku row has no physical slots in layout"
        return "physical slot cap FULL_COUNT=7148 exceeded (ku84 ten5+)"
    return "no ROM slot"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Independently verify a generated Kanji ROM against "
        "the Shinonome BDF sources and the intermediate HEX file."
    )
    parser.add_argument("--bdf-full", required=True, help="full-width JIS BDF")
    parser.add_argument("--bdf-half-ascii", required=True, help="half ASCII BDF")
    parser.add_argument(
        "--bdf-half-katakana", required=True, help="half katakana BDF"
    )
    parser.add_argument("--hex", required=True, help="Unicode HEX file")
    parser.add_argument("--rom", required=True, help="generated Kanji ROM")
    parser.add_argument(
        "--strict-shinonome",
        action="store_true",
        help="require the exact Shinonome 0.9.11p1 counts "
        "(6879 full / 95 ascii / 63 katakana / 7037 HEX lines)",
    )
    args = parser.parse_args(argv)

    failures: list[str] = []
    notes: list[str] = []

    # 1. BDF side.
    expected, counts, a0_encodings = build_expected(
        Path(args.bdf_full),
        Path(args.bdf_half_ascii),
        Path(args.bdf_half_katakana),
        failures,
    )

    # 2. HEX side.
    hex_map, hex_line_count = parse_hex_file(Path(args.hex), failures)
    for cp in sorted(set(expected) - set(hex_map)):
        failures.append(
            f"[hex] missing glyph {expected[cp].label}:"
            f" U+{cp:04X} in BDF but not in HEX"
        )
    for cp in sorted(set(hex_map) - set(expected)):
        failures.append(
            f"[hex] extra glyph U+{cp:04X}: in HEX but not derived from BDF"
        )
    for cp in sorted(set(expected) & set(hex_map)):
        want = expected[cp].bitmap.hex().upper()
        if hex_map[cp] != want:
            failures.append(
                f"[hex] glyph {expected[cp].label} U+{cp:04X}:"
                f" HEX bitmap != BDF bitmap"
            )

    # 3. Strict Shinonome counts / presence / absence.
    if args.strict_shinonome:
        checks = [
            ("full", counts["full"], 6879),
            ("ascii", counts["ascii"], 95),
            ("katakana", counts["katakana"], 63),
            ("hex total lines", hex_line_count, 7037),
            ("hex distinct codepoints", len(hex_map), 7037),
        ]
        for name, actual, want in checks:
            if actual != want:
                failures.append(
                    f"[strict] {name}: got {actual}, expected {want}"
                )
        for ten in (5, 6):
            sjis = ku_ten_to_sjis(84, ten)
            try:
                cp = ord(sjis.decode("cp932"))
            except (UnicodeDecodeError, ValueError):
                failures.append(
                    f"[strict] ku84 ten{ten}: cannot derive expected codepoint"
                )
                continue
            if cp not in hex_map:
                failures.append(
                    f"[strict] ku84 ten{ten} U+{cp:04X}:"
                    f" must be present in HEX"
                )
        if 0xFF60 in hex_map or 0xFF60 in expected:
            failures.append(
                "[strict] half code 0xA0 U+FF60: must not be present anywhere"
            )
        if a0_encodings:
            failures.append(
                "[strict] half-katakana code 0xA0 U+FF60:"
                " ENCODING 0xA0 present in BDF, must not be present anywhere"
            )

    # 4/5. ROM side.
    stored_full = stored_half = 0
    matched_full = matched_half = 0
    rom_path = Path(args.rom)
    try:
        rom = rom_path.read_bytes()
    except OSError as exc:
        failures.append(f"[rom] cannot read {rom_path}: {exc}")
        rom = b""
    notes.append(f"rom size: {len(rom)} bytes (expected {ROM_SIZE})")
    if len(rom) != ROM_SIZE:
        failures.append(
            f"[rom-size] ROM size {len(rom)} != expected {ROM_SIZE}"
            f" (truncated or oversized ROM: {rom_path})"
        )

    # Expected stored slots: slot index -> (glyph, rom offset, stride).
    half_slots: dict[int, tuple[ExpectedGlyph, int]] = {}
    full_slots: dict[int, tuple[ExpectedGlyph, int]] = {}
    excluded: list[str] = []
    for glyph in expected.values():
        if glyph.width == 16:
            assert glyph.ku is not None and glyph.ten is not None
            sjis = ku_ten_to_sjis(glyph.ku, glyph.ten)
            slot = sjis_full_slot(sjis[0], sjis[1])
            if slot is None:
                excluded.append(
                    f"not-stored {glyph.label}: {exclusion_reason(glyph)}"
                )
                continue
            if slot in full_slots:
                failures.append(
                    f"[rom] full slot collision at slot {slot}:"
                    f" {full_slots[slot][0].label} and {glyph.label}"
                )
                continue
            full_slots[slot] = (glyph, FULL_START + slot * FULL_GLYPH_BYTES)
            stored_full += 1
        else:
            assert glyph.half_code is not None
            code = glyph.half_code
            if 0x20 <= code <= 0x7E:
                slot = code - 0x20
            else:  # 0xA1..0xDF
                slot = 95 + (code - 0xA0)
            if slot in half_slots:
                failures.append(
                    f"[rom] half slot collision at slot {slot}:"
                    f" {half_slots[slot][0].label} and {glyph.label}"
                )
                continue
            half_slots[slot] = (glyph, HALF_START + slot * HALF_GLYPH_BYTES)
            stored_half += 1

    rom_ok = len(rom) >= FULL_START + FULL_COUNT * FULL_GLYPH_BYTES
    if rom and not rom_ok:
        failures.append(
            f"[rom] ROM too short ({len(rom)} bytes) to contain all glyph"
            f" slots (need {FULL_START + FULL_COUNT * FULL_GLYPH_BYTES})"
        )
    if rom_ok:
        if rom[CHUNK_START:CHUNK_START + 4] != b"JFNT":
            failures.append(
                f"[rom] JFNT magic missing at 0x{CHUNK_START:04X}:"
                f" got {rom[CHUNK_START:CHUNK_START + 4]!r}"
            )
        for slot in sorted(full_slots):
            glyph, off = full_slots[slot]
            want = expand_1bpp_to_4bpp(glyph.bitmap, 16)
            got = rom[off:off + FULL_GLYPH_BYTES]
            if got != want:
                first = next(
                    (i for i in range(FULL_GLYPH_BYTES) if got[i] != want[i]),
                    -1,
                )
                failures.append(
                    f"[rom] mismatch full ku{glyph.ku} ten{glyph.ten}"
                    f" U+{glyph.codepoint:04X} slot {slot}"
                    f" (@0x{off:05X}): ROM bytes != expansion of source"
                    f" bitmap (first differing byte +{first})"
                )
            else:
                matched_full += 1
        for slot in sorted(half_slots):
            glyph, off = half_slots[slot]
            want = expand_1bpp_to_4bpp(glyph.bitmap, 8)
            got = rom[off:off + HALF_GLYPH_BYTES]
            if got != want:
                first = next(
                    (i for i in range(HALF_GLYPH_BYTES) if got[i] != want[i]),
                    -1,
                )
                failures.append(
                    f"[rom] mismatch {glyph.label} slot {slot}"
                    f" (@0x{off:05X}): ROM bytes != expansion of source"
                    f" bitmap (first differing byte +{first})"
                )
            else:
                matched_half += 1

        # Slot hygiene: every non-expected slot must be all zero.
        for slot in range(HALF_COUNT):
            if slot in half_slots:
                continue
            off = HALF_START + slot * HALF_GLYPH_BYTES
            chunk = rom[off:off + HALF_GLYPH_BYTES]
            if any(chunk):
                desc = half_slot_description(slot)
                if slot == 95:
                    failures.append(
                        f"[slot-hygiene] nonzero reserved half slot 95"
                        f" (code 0xA0) @0x{off:05X}: {desc}"
                        f" must be zero"
                    )
                else:
                    failures.append(
                        f"[slot-hygiene] nonzero unexpected half slot {slot}"
                        f" (@0x{off:05X}): {desc} must be zero"
                    )
        for slot in range(FULL_COUNT):
            if slot in full_slots:
                continue
            off = FULL_START + slot * FULL_GLYPH_BYTES
            chunk = rom[off:off + FULL_GLYPH_BYTES]
            if any(chunk):
                ku, ten = full_slot_to_ku_ten(slot)
                if ku == 47 and 64 <= ten <= 94:
                    failures.append(
                        f"[slot-hygiene] nonzero reserved full slot {slot}"
                        f" (@0x{off:05X}): ku{ku} ten{ten} reserved"
                        f" must be zero"
                    )
                else:
                    failures.append(
                        f"[slot-hygiene] nonzero unexpected full slot {slot}"
                        f" (@0x{off:05X}): ku{ku} ten{ten} must be zero"
                    )

    # Informational copyright string (provenance itself is out of scope).
    copyright_text = ""
    cstart = CHUNK_START + COPYRIGHT_OFFSET
    if len(rom) > cstart:
        end = rom.find(b"\x00", cstart)
        if end == -1:
            end = min(len(rom), cstart + 64)
        raw = rom[cstart:end]
        copyright_text = raw.decode("ascii", errors="replace")

    # Summary (always printed; failures follow).
    print(f"bdf full: {counts['full']}")
    print(f"bdf ascii: {counts['ascii']}")
    print(f"bdf katakana: {counts['katakana']}")
    print(f"bdf total codepoints: {len(expected)}")
    print(f"hex lines: {hex_line_count}")
    print(f"hex distinct codepoints: {len(hex_map)}")
    print(f"rom expected stored full: {stored_full}")
    print(f"rom expected stored half: {stored_half}")
    print(f"rom matched full: {matched_full}")
    print(f"rom matched half: {matched_half}")
    for line in notes:
        print(line)
    print(f"copyright: {copyright_text if copyright_text else '<none>'}")
    for line in sorted(excluded):
        print(line)

    if failures:
        print(f"FAIL: {len(failures)} failure(s):")
        for failure in failures:
            print(f"  {failure}")
        return 1
    print("PASS: all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
