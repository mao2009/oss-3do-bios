#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Synthetic-fixture tests for tools/bdf_to_kanji_hex.py.

Every test writes minimal BDF files into a temporary directory and drives
the converter's CLI entry point there; no real font files are needed.
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
import bdf_to_kanji_hex as converter  # noqa: E402


def full_encoding(ku: int, ten: int) -> int:
    return ((ku + 0x20) << 8) | (ten + 0x20)


def glyph_block(
    name: str,
    encoding: int,
    *,
    width: int = 16,
    bbx: tuple[int, int, int, int] | None = None,
    dwidth: tuple[int, int] | None = None,
    rows: list[str] | None = None,
    fill: str | None = None,
    nrows: int = 16,
) -> str:
    if rows is None:
        if fill is not None:
            rows = [fill] * nrows
        else:
            row_len = 4 if width == 16 else 2
            rows = [f"{i:0{row_len}X}" for i in range(nrows)]
    if bbx is None:
        bbx = (width, 16, 0, -2)
    if dwidth is None:
        dwidth = (width, 0)
    lines = [
        f"STARTCHAR {name}",
        f"ENCODING {encoding}",
        f"DWIDTH {dwidth[0]} {dwidth[1]}",
        f"BBX {bbx[0]} {bbx[1]} {bbx[2]} {bbx[3]}",
        "BITMAP",
        *rows,
        "ENDCHAR",
    ]
    return "\n".join(lines) + "\n"


def full_glyph(ku: int, ten: int, name: str | None = None, **kwargs) -> str:
    if name is None:
        name = f"ku{ku}ten{ten}"
    return glyph_block(name, full_encoding(ku, ten), width=16, **kwargs)


def bdf_text(glyphs: list[str]) -> str:
    return (
        "STARTFONT 2.1\n"
        "FONTBOUNDINGBOX 16 16 0 -2\n"
        f"CHARS {len(glyphs)}\n"
        + "".join(glyphs)
        + "ENDFONT\n"
    )


def expected_default_hex(width: int) -> str:
    row_len = 4 if width == 16 else 2
    return "".join(f"{i:0{row_len}X}" for i in range(16))


class ConverterCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.out = self.tmp / "out.hex"

    def run_converter(
        self,
        full: list[str] | None = None,
        half_ascii: list[str] | None = None,
        half_katakana: list[str] | None = None,
    ) -> tuple[int, str, str]:
        paths = {}
        for key, glyphs in (
            ("full", full),
            ("half-ascii", half_ascii),
            ("half-katakana", half_katakana),
        ):
            path = self.tmp / f"{key}.bdf"
            path.write_text(bdf_text(glyphs or []), encoding="utf-8")
            paths[key] = path
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), \
                contextlib.redirect_stderr(stderr):
            code = converter.main([
                "--full", str(paths["full"]),
                "--half-ascii", str(paths["half-ascii"]),
                "--half-katakana", str(paths["half-katakana"]),
                "--out", str(self.out),
            ])
        return code, stdout.getvalue(), stderr.getvalue()

    def output_lines(self) -> dict[int, str]:
        result = {}
        for line in self.out.read_text(encoding="utf-8").splitlines():
            codepoint, _, hex_rows = line.partition(":")
            result[int(codepoint, 16)] = hex_rows
        return result

    def assert_rejected(self, result: tuple[int, str, str], needle: str) -> None:
        code, _out, err = result
        self.assertNotEqual(code, 0)
        self.assertIn(needle, err)
        self.assertFalse(self.out.exists(), "no output may be written on failure")


class KuTenToSjis(ConverterCase):
    def test_sjis_formula_spot_checks(self) -> None:
        cases = {
            (1, 33): bytes((0x81, 0x60)),
            (2, 44): bytes((0x81, 0xCA)),
            (16, 1): bytes((0x88, 0x9F)),
            (62, 94): bytes((0x9F, 0xFC)),
            (63, 1): bytes((0xE0, 0x40)),
            (64, 1): bytes((0xE0, 0x9F)),
            (84, 6): bytes((0xEA, 0xA4)),
        }
        for (ku, ten), expected in cases.items():
            with self.subTest(ku=ku, ten=ten):
                self.assertEqual(converter.ku_ten_to_sjis(ku, ten), expected)

    def test_six_ambiguous_mappings(self) -> None:
        cases = {
            (1, 33): 0xFF5E,
            (1, 34): 0x2225,
            (1, 61): 0xFF0D,
            (1, 81): 0xFFE0,
            (1, 82): 0xFFE1,
            (2, 44): 0xFFE2,
        }
        for (ku, ten), codepoint in cases.items():
            with self.subTest(ku=ku, ten=ten):
                self.assertEqual(
                    ord(converter.ku_ten_to_unicode(ku, ten)), codepoint
                )
        code, out, err = self.run_converter(
            full=[full_glyph(ku, ten) for ku, ten in cases]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(set(self.output_lines()), set(cases.values()))
        self.assertEqual(self.output_lines()[0xFF5E], expected_default_hex(16))
        self.assertIn("full: 6", out)
        self.assertIn("total lines: 6", out)
        self.assertIn("unconvertible: 0", out)

    def test_normal_kanji_mapping(self) -> None:
        self.assertEqual(
            ord(converter.ku_ten_to_unicode(16, 1)), 0x4E9C
        )
        code, _out, err = self.run_converter(full=[full_glyph(16, 1)])
        self.assertEqual(code, 0, err)
        self.assertEqual(
            self.output_lines(), {0x4E9C: expected_default_hex(16)}
        )


class HalfWidth(ConverterCase):
    def test_half_ranges_and_sources(self) -> None:
        half_ascii = [
            glyph_block("space", 0x20, width=8, fill="11"),
            # Lowercase hex in the fixture must be emitted uppercase.
            glyph_block("backslash", 0x5C, width=8, fill="aa"),
            glyph_block("del-ignored", 0x7F, width=8, fill="EE"),
            glyph_block("a1-ignored", 0xA1, width=8, fill="CC"),
        ]
        half_katakana = [
            glyph_block("gl-backslash-ignored", 0x5C, width=8, fill="BB"),
            glyph_block("kata-a1", 0xA1, width=8, fill="DD"),
            glyph_block("kata-df", 0xDF, width=8, fill="FF"),
            glyph_block("kata-e0-ignored", 0xE0, width=8, fill="99"),
        ]
        code, out, err = self.run_converter(
            half_ascii=half_ascii, half_katakana=half_katakana
        )
        self.assertEqual(code, 0, err)
        lines = self.output_lines()
        self.assertEqual(set(lines), {0x0020, 0x005C, 0xFF61, 0xFF9F})
        # U+005C comes from the ASCII file, U+FF61 from the katakana file.
        self.assertEqual(lines[0x005C], "AA" * 16)
        self.assertEqual(lines[0xFF61], "DD" * 16)
        self.assertEqual(lines[0xFF9F], "FF" * 16)
        self.assertIn("ascii: 2", out)
        self.assertIn("katakana: 2", out)


class Validation(ConverterCase):
    def test_bbx_mismatch_rejected(self) -> None:
        result = self.run_converter(
            full=[full_glyph(16, 1, bbx=(8, 16, 0, -2))]
        )
        self.assert_rejected(result, "ku16ten1")
        self.assertIn("BBX", result[2])

    def test_wrong_row_count_rejected(self) -> None:
        glyph = full_glyph(16, 1, rows=["0000"] * 15)
        result = self.run_converter(full=[glyph])
        self.assert_rejected(result, "ku16ten1")
        self.assertIn("15 rows", result[2])

    def test_dwidth_mismatch_rejected(self) -> None:
        result = self.run_converter(
            full=[full_glyph(16, 1, dwidth=(8, 0))]
        )
        self.assert_rejected(result, "DWIDTH")

    def test_nested_startchar_rejected(self) -> None:
        # First glyph lacks ENDCHAR before the next STARTCHAR: it must
        # fail loudly naming that glyph, not silently disappear.
        unterminated = full_glyph(16, 1).replace("ENDCHAR\n", "")
        nested = unterminated + full_glyph(16, 2)
        result = self.run_converter(full=[nested])
        self.assert_rejected(result, "ku16ten1")
        self.assertIn("ENDCHAR", result[2])

    def test_wrong_row_hex_length_rejected(self) -> None:
        glyph = full_glyph(16, 1, rows=["000"] * 16)
        result = self.run_converter(full=[glyph])
        self.assert_rejected(result, "ku16ten1")


class DuplicatesAndUnconvertible(ConverterCase):
    def test_duplicate_codepoint_rejected(self) -> None:
        glyphs = [
            full_glyph(16, 1, name="first-copy"),
            full_glyph(16, 1, name="second-copy"),
        ]
        result = self.run_converter(full=glyphs)
        self.assert_rejected(result, "duplicate")
        self.assertIn("U+4E9C", result[2])
        self.assertIn("first-copy", result[2])
        self.assertIn("second-copy", result[2])

    def test_unconvertible_reported_and_rejected(self) -> None:
        # ku3 ten1 -> SJIS 8240, which cp932 cannot decode.
        result = self.run_converter(full=[full_glyph(3, 1)])
        code, out, err = result
        self.assert_rejected(result, "unconvertible")
        self.assertIn("ku3", err)
        self.assertIn("ten1", err)
        self.assertIn("8240", err)
        self.assertIn("unconvertible: 1", out)


class OutputFormat(ConverterCase):
    def test_sorted_uppercase_hex_lines(self) -> None:
        glyphs = [
            full_glyph(16, 1, fill="ab12"),
            glyph_block("a", 0x41, width=8, fill="cd"),
        ]
        code, _out, err = self.run_converter(
            full=glyphs[:1], half_ascii=glyphs[1:]
        )
        self.assertEqual(code, 0, err)
        raw_lines = self.out.read_text(encoding="utf-8").splitlines()
        self.assertEqual(
            [line.split(":", 1)[0] for line in raw_lines], ["0041", "4E9C"]
        )
        self.assertEqual(raw_lines[0], "0041:" + "CD" * 16)
        self.assertEqual(raw_lines[1], "4E9C:" + "AB12" * 16)
        self.assertTrue(self.out.read_bytes().endswith(b"\n"))


class ManifestOutput(ConverterCase):
    def run_with_manifest(self, manifest_path: Path):
        paths = {}
        glyphs = {
            "full": [full_glyph(16, 1)],
            "half-ascii": [glyph_block("a", 0x41, width=8, fill="11")],
            "half-katakana": [glyph_block("k", 0xA1, width=8, fill="22")],
        }
        for key, items in glyphs.items():
            path = self.tmp / f"{key}.bdf"
            path.write_text(bdf_text(items), encoding="utf-8")
            paths[key] = path
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), \
                contextlib.redirect_stderr(stderr):
            code = converter.main([
                "--full", str(paths["full"]),
                "--half-ascii", str(paths["half-ascii"]),
                "--half-katakana", str(paths["half-katakana"]),
                "--out", str(self.out),
                "--manifest", str(manifest_path),
            ])
        return code, stdout.getvalue(), stderr.getvalue(), paths

    def test_manifest_keys_hashes_and_counts(self) -> None:
        manifest_path = self.tmp / "manifest.json"
        code, _out, err, paths = self.run_with_manifest(manifest_path)
        self.assertEqual(code, 0, err)
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(
            set(manifest),
            {
                "format_version", "font_name", "font_version",
                "license_id", "license_text", "inputs",
                "output_sha256", "output_lines", "format",
            },
        )
        self.assertEqual(manifest["format_version"], 1)
        self.assertEqual(manifest["font_name"], "Shinonome Gothic 16")
        self.assertEqual(manifest["font_version"], "0.9.11p1")
        self.assertEqual(manifest["license_id"], "PublicDomain-Shinonome")
        self.assertIn("not relicensed as MIT", manifest["license_text"])
        self.assertEqual(manifest["format"], "unicode-hex-1bpp-rows")
        # Hashes recomputed independently here, not via converter code.
        expected_inputs = [
            ("full", paths["full"], 1),
            ("half-ascii", paths["half-ascii"], 1),
            ("half-katakana", paths["half-katakana"], 1),
        ]
        self.assertEqual(len(manifest["inputs"]), 3)
        for entry, (role, path, glyphs) in zip(
            manifest["inputs"], expected_inputs
        ):
            with self.subTest(role=role):
                self.assertEqual(entry["file"], path.name)
                self.assertEqual(entry["role"], role)
                self.assertEqual(entry["glyphs"], glyphs)
                self.assertEqual(
                    entry["sha256"],
                    hashlib.sha256(path.read_bytes()).hexdigest(),
                )
        self.assertEqual(
            manifest["output_sha256"],
            hashlib.sha256(self.out.read_bytes()).hexdigest(),
        )
        self.assertEqual(manifest["output_lines"], 3)
        self.assertEqual(manifest["output_lines"], len(self.output_lines()))

    def test_manifest_write_failure_is_error(self) -> None:
        # A directory cannot be written as the manifest file.
        code, _out, err, _paths = self.run_with_manifest(self.tmp)
        self.assertNotEqual(code, 0)
        self.assertIn("manifest", err)


if __name__ == "__main__":
    unittest.main()
