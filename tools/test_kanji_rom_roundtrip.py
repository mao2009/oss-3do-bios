#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""End-to-end round-trip tests for the Kanji ROM pipeline (CR-02/CR-07).

Builds a synthetic mini-font, runs the real converter
(``tools/bdf_to_kanji_hex.py``) and the real builder
(``tools/kanji-rom-builder``) as subprocesses, then checks the ROM
with the independent verifier (``tools/verify_kanji_rom.py``):

* BDF -> HEX -> ROM -> verifier PASS for boundary glyphs, the six
  cp932-ambiguous mappings, and half-width edges;
* ku84 ten5/ten6 are present in HEX but have no ROM slot;
* the verifier catches a flipped ROM bit, swapped ROM glyphs, a HEX
  glyph deleted, a nonzero byte in the reserved 0xA0 slot, and a
  truncated ROM -- each naming the glyph/slot at fault;
* with ``KANJI_BDF_DIR`` set, a full strict verification against the
  real Shinonome BDFs (skipped otherwise; BDFs are never copied here).

Run: ``python3 -m unittest tools.test_kanji_rom_roundtrip`` from the
repo root, or ``python3 tools/test_kanji_rom_roundtrip.py``.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))
import verify_kanji_rom as verifier  # noqa: E402
CONVERTER = REPO_ROOT / "tools" / "bdf_to_kanji_hex.py"
VERIFIER = REPO_ROOT / "tools" / "verify_kanji_rom.py"
BUILDER_MANIFEST = REPO_ROOT / "tools" / "kanji-rom-builder" / "Cargo.toml"

# Layout constants re-stated from kanji-rom-builder/src/main.rs so the
# mutation tests address slots independently of the verifier code.
HALF_START = 0x108
FULL_START = 0x28C8
HALF_GLYPH_BYTES = 64
FULL_GLYPH_BYTES = 128
FULL_COUNT = 7148
ROM_SIZE = 1024 * 1024

# (ku, ten) full-width glyphs in the synthetic font.  Includes the
# layout boundaries (ku1ten1 first slot, ku84ten4 last physical slot,
# ku84ten5/ten6 just past the cap, the ku62/63 lead-byte edge) and a
# ku16 glyph just after the ku9..15 slot gap.
FULL_GLYPHS = [
    (1, 1),
    (1, 33),  # U+FF5E (cp932, not U+301C)
    (1, 34),  # U+2225
    (1, 61),  # U+FF0D (cp932, not U+2010)
    (1, 81),  # U+FFE0
    (1, 82),  # U+FFE1
    (2, 1),
    (2, 44),  # U+FFE2
    (16, 1),
    (62, 94),
    (63, 1),
    (64, 1),
    (84, 4),
    (84, 5),
    (84, 6),
]
AMBIGUOUS = {
    (1, 33): 0xFF5E,
    (1, 34): 0x2225,
    (1, 61): 0xFF0D,
    (1, 81): 0xFFE0,
    (1, 82): 0xFFE1,
    (2, 44): 0xFFE2,
}
ASCII_GLYPHS = [0x20, 0x41, 0x5C, 0x7E]  # space, A, backslash, tilde
KATAKANA_GLYPHS = [0xA1, 0xDF]


def ku_ten_to_sjis(ku: int, ten: int) -> bytes:
    lead = 0x81 + (ku - 1) // 2 if ku <= 62 else 0xE0 + (ku - 63) // 2
    if ku % 2 == 1:
        trail = ten + 0x3F if ten <= 63 else ten + 0x40
    else:
        trail = ten + 0x9E
    return bytes((lead, trail))


def rows_for(seed: int, width: int) -> list[str]:
    """Deterministic, distinct, non-blank bitmap rows for one glyph."""
    rows = []
    for row in range(16):
        if width == 16:
            b = bytes(
                (
                    (seed * 37 + row * 17 + 0x11) & 0xFF,
                    (seed * 91 + row * 29 + 0x5A) & 0xFF,
                )
            )
        else:
            b = bytes(((seed * 53 + row * 19 + 0x33) & 0xFF,))
        rows.append(b.hex().upper())
    return rows


def bdf_text(glyphs: list[tuple[str, int, int]]) -> str:
    """BDF text from (name, encoding, width) triples with seeded bitmaps."""
    lines = [
        "STARTFONT 2.1",
        "FONT synthetic",
        f"CHARS {len(glyphs)}",
    ]
    for index, (name, encoding, width) in enumerate(glyphs):
        lines.append(f"STARTCHAR {name}")
        lines.append(f"ENCODING {encoding}")
        lines.append(f"SWIDTH {width * 500} 0")
        lines.append(f"DWIDTH {width} 0")
        lines.append(f"BBX {width} 16 0 0")
        lines.append("BITMAP")
        lines.extend(rows_for(index + 1, width))
        lines.append("ENDCHAR")
    lines.append("ENDFONT")
    return "\n".join(lines) + "\n"


def run_cmd(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd, capture_output=True, text=True, timeout=600, check=False
    )


class SyntheticRoundTripTest(unittest.TestCase):
    """One synthetic font built once; verifier exercised on mutations."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp(prefix="kanji-roundtrip-"))
        cls.addClassCleanup(shutil.rmtree, cls.tmp, True)

        full = [
            (f"ku{ku}ten{ten}", ((ku + 0x20) << 8) | (ten + 0x20), 16)
            for ku, ten in FULL_GLYPHS
        ]
        ascii_ = [(f"ascii{cp:02X}", cp, 8) for cp in ASCII_GLYPHS]
        katakana = [(f"kata{code:02X}", code, 8) for code in KATAKANA_GLYPHS]
        cls.bdf_full = cls.tmp / "synthetic-full.bdf"
        cls.bdf_ascii = cls.tmp / "synthetic-ascii.bdf"
        cls.bdf_katakana = cls.tmp / "synthetic-katakana.bdf"
        cls.bdf_full.write_text(bdf_text(full))
        cls.bdf_ascii.write_text(bdf_text(ascii_))
        cls.bdf_katakana.write_text(bdf_text(katakana))

        cls.hex_path = cls.tmp / "synthetic.hex"
        conv = run_cmd(
            [
                sys.executable,
                str(CONVERTER),
                "--full", str(cls.bdf_full),
                "--half-ascii", str(cls.bdf_ascii),
                "--half-katakana", str(cls.bdf_katakana),
                "--out", str(cls.hex_path),
            ]
        )
        if conv.returncode != 0:
            raise AssertionError(
                f"converter failed:\n{conv.stdout}\n{conv.stderr}"
            )

        cls.rom_path = cls.tmp / "synthetic-rom.bin"
        build = run_cmd(
            [
                "cargo", "run", "--quiet", "--release",
                "--manifest-path", str(BUILDER_MANIFEST),
                "--",
                # CR09-03: synthetic fonts use the distinct custom
                # source; they must never be stamped as Shinonome.
                "--source", "custom",
                str(cls.hex_path), str(cls.rom_path),
            ]
        )
        if build.returncode != 0:
            raise AssertionError(
                f"builder failed:\n{build.stdout}\n{build.stderr}"
            )

    def verify(self, hex_path: Path | None = None,
               rom_path: Path | None = None,
               strict: bool = False) -> subprocess.CompletedProcess:
        cmd = [
            sys.executable,
            str(VERIFIER),
            "--bdf-full", str(self.bdf_full),
            "--bdf-half-ascii", str(self.bdf_ascii),
            "--bdf-half-katakana", str(self.bdf_katakana),
            "--hex", str(hex_path or self.hex_path),
            "--rom", str(rom_path or self.rom_path),
        ]
        if strict:
            cmd.append("--strict-shinonome")
        return run_cmd(cmd)

    def hex_codepoints(self) -> set[int]:
        cps = set()
        for line in self.hex_path.read_text().splitlines():
            if line.strip():
                cps.add(int(line.split(":", 1)[0], 16))
        return cps

    def mutated_rom(self, name: str, mutate) -> Path:
        data = bytearray(self.rom_path.read_bytes())
        mutate(data)
        path = self.tmp / name
        path.write_bytes(bytes(data))
        return path

    # -- PASS case -----------------------------------------------------

    def test_synthetic_end_to_end_pass(self) -> None:
        result = self.verify()
        self.assertEqual(
            result.returncode, 0, msg=result.stdout + result.stderr
        )
        out = result.stdout
        self.assertIn("PASS", out)
        self.assertIn(f"bdf full: {len(FULL_GLYPHS)}", out)
        self.assertIn(f"bdf ascii: {len(ASCII_GLYPHS)}", out)
        self.assertIn(f"bdf katakana: {len(KATAKANA_GLYPHS)}", out)
        # ku84 ten5/ten6 have no slot: stored = full - 2.
        self.assertIn(f"rom expected stored full: {len(FULL_GLYPHS) - 2}", out)
        self.assertIn(
            f"rom matched full: {len(FULL_GLYPHS) - 2}", out
        )
        self.assertIn(f"rom matched half: {len(ASCII_GLYPHS) + len(KATAKANA_GLYPHS)}", out)
        self.assertIn(f"rom size: {ROM_SIZE}", out)

        # All six cp932-ambiguous mappings survived BDF->HEX labelling.
        cps = self.hex_codepoints()
        for (ku, ten), cp in AMBIGUOUS.items():
            derived = ord(ku_ten_to_sjis(ku, ten).decode("cp932"))
            self.assertEqual(derived, cp, f"ku{ku} ten{ten}")
            self.assertIn(cp, cps, f"U+{cp:04X} (ku{ku} ten{ten}) missing")

        # Half-width edges: ASCII space/backslash/tilde and katakana
        # 0xA1/0xDF sources all present in HEX.
        for cp in ASCII_GLYPHS:
            self.assertIn(cp, cps)
        self.assertIn(0xFF61, cps)  # 0xA1
        self.assertIn(0xFF9F, cps)  # 0xDF
        self.assertNotIn(0xFF60, cps)  # 0xA0 has no glyph source

    def test_ku84_ten5_ten6_in_hex_not_rom(self) -> None:
        cps = self.hex_codepoints()
        for ten, cp in ((5, 0x51DC), (6, 0x7199)):
            self.assertEqual(
                ord(ku_ten_to_sjis(84, ten).decode("cp932")), cp
            )
            self.assertIn(cp, cps, f"ku84 ten{ten} U+{cp:04X} not in HEX")
        # Physical cap: ku84ten5 would be slot 7148 == FULL_COUNT, so
        # no slot exists for it (or ten6) in the ROM at all.
        slot_ten5 = 76 * 94 + (5 - 1)
        self.assertEqual(slot_ten5, FULL_COUNT)

        result = self.verify()
        self.assertEqual(result.returncode, 0, msg=result.stdout)
        self.assertIn("not-stored full ku84 ten5 U+51DC", result.stdout)
        self.assertIn("not-stored full ku84 ten6 U+7199", result.stdout)

    # -- Negative cases --------------------------------------------------

    def test_flipped_bit_in_rom_detected(self) -> None:
        def flip(data: bytearray) -> None:
            # ku1 ten1 is full slot 0 at FULL_START.
            data[FULL_START] ^= 0x01

        rom = self.mutated_rom("flip.bin", flip)
        result = self.verify(rom_path=rom)
        self.assertNotEqual(result.returncode, 0)
        out = result.stdout + result.stderr
        self.assertIn("ku1 ten1", out)
        self.assertIn("U+3000", out)
        self.assertIn("slot 0", out)

    def test_swapped_rom_glyphs_detected(self) -> None:
        slot_a = FULL_START  # ku1 ten1, slot 0
        slot_b = FULL_START + 32 * FULL_GLYPH_BYTES  # ku1 ten33, slot 32

        def swap(data: bytearray) -> None:
            a = bytes(data[slot_a:slot_a + FULL_GLYPH_BYTES])
            b = bytes(data[slot_b:slot_b + FULL_GLYPH_BYTES])
            data[slot_a:slot_a + FULL_GLYPH_BYTES] = b
            data[slot_b:slot_b + FULL_GLYPH_BYTES] = a

        rom = self.mutated_rom("swap.bin", swap)
        result = self.verify(rom_path=rom)
        self.assertNotEqual(result.returncode, 0)
        out = result.stdout + result.stderr
        self.assertIn("ku1 ten1", out)
        self.assertIn("ku1 ten33", out)
        self.assertIn("U+FF5E", out)

    def test_deleted_hex_glyph_detected(self) -> None:
        lines = [
            line
            for line in self.hex_path.read_text().splitlines()
            if not line.startswith("FF5E:")
        ]
        broken = self.tmp / "deleted.hex"
        broken.write_text("\n".join(lines) + "\n")
        result = self.verify(hex_path=broken)
        self.assertNotEqual(result.returncode, 0)
        out = result.stdout + result.stderr
        self.assertIn("U+FF5E", out)
        self.assertIn("missing glyph", out)

    def test_nonzero_reserved_a0_slot_detected(self) -> None:
        def dirty(data: bytearray) -> None:
            # Reserved half slot 95 == code 0xA0.
            data[HALF_START + 95 * HALF_GLYPH_BYTES] = 0xFF

        rom = self.mutated_rom("reserved-a0.bin", dirty)
        result = self.verify(rom_path=rom)
        self.assertNotEqual(result.returncode, 0)
        out = result.stdout + result.stderr
        self.assertIn("reserved half slot 95", out)
        self.assertIn("0xA0", out)

    def test_truncated_rom_detected(self) -> None:
        truncated = self.tmp / "truncated.bin"
        truncated.write_bytes(self.rom_path.read_bytes()[:4096])
        result = self.verify(rom_path=truncated)
        self.assertNotEqual(result.returncode, 0)
        out = result.stdout + result.stderr
        self.assertIn("4096", out)
        self.assertIn("1048576", out)


    # -- JFNT header / copyright mutations (CR09-06/07) -----------------

    def _u32be(self, data: bytearray, chunk_off: int, value: int) -> None:
        data[0x84 + chunk_off:0x84 + chunk_off + 4] = value.to_bytes(4, "big")

    def test_jfnt_magic_corruption_detected(self) -> None:
        def break_magic(data: bytearray) -> None:
            data[0x84] = 0x58  # 'X' instead of 'J'

        rom = self.mutated_rom("bad-magic.bin", break_magic)
        result = self.verify(rom_path=rom)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("[jfnt] magic missing", result.stdout + result.stderr)

    def test_chunk_size_alteration_detected(self) -> None:
        def shrink(data: bytearray) -> None:
            self._u32be(data, 0x04, 0xE1E7F - 0x1000)

        rom = self.mutated_rom("bad-chunksize.bin", shrink)
        result = self.verify(rom_path=rom)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("header field @0x04", result.stdout + result.stderr)

    def test_bitmap_offset_alteration_detected(self) -> None:
        def shift(data: bytearray) -> None:
            self._u32be(data, 0x5C, 0x2844 + 4)  # offsetZbitmap

        rom = self.mutated_rom("bad-zbitmap-off.bin", shift)
        result = self.verify(rom_path=rom)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("header field @0x5C", result.stdout + result.stderr)

    def test_char_dimension_alteration_detected(self) -> None:
        def widen(data: bytearray) -> None:
            self._u32be(data, 0x1C, 8)  # fontCharWidth 16 -> 8

        rom = self.mutated_rom("bad-width.bin", widen)
        result = self.verify(rom_path=rom)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("header field @0x1C", result.stdout + result.stderr)

    def test_reserved_header_field_detected(self) -> None:
        def dirty(data: bytearray) -> None:
            self._u32be(data, 0x08, 9)  # version (reserved, must be 0)

        rom = self.mutated_rom("bad-reserved.bin", dirty)
        result = self.verify(rom_path=rom)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("header field @0x08", result.stdout + result.stderr)

    def test_copyright_string_alteration_detected_in_strict(self) -> None:
        # Copyright text is strict-checked only under
        # --strict-shinonome; the synthetic ROM carries the custom
        # string, so the strict run must name [copyright].
        cstart = 0x84 + 0xE1E44

        def alter(data: bytearray) -> None:
            data[cstart] = ord("X")

        rom = self.mutated_rom("bad-copyright.bin", alter)
        result = self.verify(rom_path=rom, strict=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("[copyright]", result.stdout + result.stderr)

    def test_copyright_nul_terminator_detected_in_strict(self) -> None:
        cstart = 0x84 + 0xE1E44

        def break_nul(data: bytearray) -> None:
            # Custom string is 52 bytes; byte after it must be NUL
            # under the strict Shinonome expectation as well.
            data[cstart + 52] = 0x41

        rom = self.mutated_rom("bad-nul.bin", break_nul)
        result = self.verify(rom_path=rom, strict=True)
        self.assertNotEqual(result.returncode, 0)
        out = result.stdout + result.stderr
        self.assertIn("[copyright]", out)

    def test_rom_tail_corruption_detected_in_strict(self) -> None:
        chunk_end = 0x84 + 0xE1E7F

        def dirty_tail(data: bytearray) -> None:
            data[chunk_end - 1] = 0xFF

        rom = self.mutated_rom("bad-tail.bin", dirty_tail)
        result = self.verify(rom_path=rom, strict=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("[copyright]", result.stdout + result.stderr)

    def test_oversized_rom_detected(self) -> None:
        big = self.tmp / "oversized.bin"
        big.write_bytes(self.rom_path.read_bytes() + b"\x00")
        result = self.verify(rom_path=big)
        self.assertNotEqual(result.returncode, 0)
        out = result.stdout + result.stderr
        self.assertIn("[rom-size]", out)


    def test_header_padding_detected(self) -> None:
        def dirty(data: bytearray) -> None:
            data[0x84 + 0x74] = 0xFF  # header padding must be zero

        rom = self.mutated_rom("bad-padding.bin", dirty)
        result = self.verify(rom_path=rom)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("header padding", result.stdout + result.stderr)



    def test_strict_rejects_mgmt_prefix(self) -> None:
        """Strict mode must reject experimental management-header prefix."""
        def add_mgmt(data: bytearray) -> None:
            data[0x00:0x04] = (0x015A5A5A).to_bytes(4, "big")
            data[0x04:0x08] = (0x5A5A0100).to_bytes(4, "big")
            data[0x28:0x2C] = b"rom2"
        rom = self.mutated_rom("mgmt.bin", add_mgmt)
        result = self.verify(rom_path=rom, strict=True)
        out = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("strict mode rejects", out)
        self.assertIn("EXPERIMENTAL_MGMT", out)

    def test_non_strict_accepts_mgmt_prefix(self) -> None:
        """Non-strict mode accepts experimental management-header prefix."""
        def add_mgmt(data: bytearray) -> None:
            data[0x00:0x04] = (0x015A5A5A).to_bytes(4, "big")
            data[0x04:0x08] = (0x5A5A0100).to_bytes(4, "big")
            data[0x28:0x2C] = b"rom2"
        rom = self.mutated_rom("mgmt.bin", add_mgmt)
        result = self.verify(rom_path=rom)  # no strict
        self.assertEqual(result.returncode, 0)

    def test_non_strict_accepts_sync_only_prefix(self) -> None:
        """Non-strict mode accepts sync-word-only prefix."""
        def add_sync_only(data: bytearray) -> None:
            data[0x00:0x04] = (0x015A5A5A).to_bytes(4, "big")
            data[0x04:0x08] = (0x5A5A0100).to_bytes(4, "big")
        rom = self.mutated_rom("sync-only.bin", add_sync_only)
        result = self.verify(rom_path=rom)
        self.assertEqual(result.returncode, 0)

    def test_rejects_sync_word_corrupted_prefix(self) -> None:
        """Non-strict mode rejects sync-word-corrupted prefix (garbage)."""
        def corrupt(data: bytearray) -> None:
            data[0x00] ^= 0xFF  # corrupt sync word 0x00
        rom = self.mutated_rom("bad-sync.bin", corrupt)
        result = self.verify(rom_path=rom)
        out = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("garbage", out)

    def test_rejects_garbage_prefix(self) -> None:
        """Non-strict mode rejects garbage prefix."""
        def dirty(data: bytearray) -> None:
            data[0x10] = 0xFF  # non-zero byte in prefix
        rom = self.mutated_rom("garbage.bin", dirty)
        result = self.verify(rom_path=rom)
        out = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("garbage", out)

class HeaderUnitTest(unittest.TestCase):
    """Direct verify_jfnt_header tests on a Shinonome-stamped ROM (F2)."""

    def make_rom(self) -> bytearray:
        rom = bytearray(verifier.ROM_SIZE)
        rom[verifier.CHUNK_START:verifier.CHUNK_START + 4] = b"JFNT"
        for off, val in verifier.EXPECTED_HEADER_FIELDS:
            rom[verifier.CHUNK_START + off:verifier.CHUNK_START + off + 4] = \
                val.to_bytes(4, "big")
        cstart = verifier.CHUNK_START + verifier.COPYRIGHT_OFFSET
        rom[cstart:cstart + len(verifier.SHINONOME_COPYRIGHT)] = \
            verifier.SHINONOME_COPYRIGHT
        return rom

    def check(self, rom: bytearray) -> list[str]:
        failures: list[str] = []
        verifier.verify_jfnt_header(bytes(rom), failures, strict=True)
        return failures

    def test_clean_header_passes(self) -> None:
        self.assertEqual(self.check(self.make_rom()), [])

    def test_nul_break_isolated(self) -> None:
        rom = self.make_rom()
        cstart = verifier.CHUNK_START + verifier.COPYRIGHT_OFFSET
        rom[cstart + len(verifier.SHINONOME_COPYRIGHT)] = 0x41
        failures = self.check(rom)
        self.assertTrue(any("NUL terminator" in f for f in failures), failures)

    def test_tail_break_isolated(self) -> None:
        rom = self.make_rom()
        cstart = verifier.CHUNK_START + verifier.COPYRIGHT_OFFSET
        rom[cstart + len(verifier.SHINONOME_COPYRIGHT) + 5] = 0xFF
        failures = self.check(rom)
        self.assertTrue(any("chunk tail" in f for f in failures), failures)

    def test_post_chunk_break_isolated(self) -> None:
        rom = self.make_rom()
        rom[verifier.CHUNK_START + verifier.CHUNK_SIZE + 10] = 0xFF
        failures = self.check(rom)
        self.assertTrue(any("after JFNT chunk end" in f for f in failures), failures)


@unittest.skipUnless(
    os.environ.get("KANJI_BDF_DIR"),
    "set KANJI_BDF_DIR to the directory holding the real Shinonome "
    "BDFs (shnmk16.bdf, shnm8x16a.bdf, shnm8x16r.bdf) to run the "
    "full strict round-trip verification",
)
class RealFontRoundTripTest(unittest.TestCase):
    """Full strict verification against the real Shinonome font."""

    def test_real_font_strict_verification(self) -> None:
        bdf_dir = Path(os.environ["KANJI_BDF_DIR"])
        full = bdf_dir / "shnmk16.bdf"
        half_ascii = bdf_dir / "shnm8x16a.bdf"
        half_katakana = bdf_dir / "shnm8x16r.bdf"
        for path in (full, half_ascii, half_katakana):
            if not path.is_file():
                self.fail(f"KANJI_BDF_DIR={bdf_dir}: missing {path.name}")

        with tempfile.TemporaryDirectory(prefix="kanji-real-") as tmp:
            tmp_path = Path(tmp)
            hex_path = tmp_path / "shinonome.hex"
            manifest_path = tmp_path / "shinonome.manifest.json"
            conv = run_cmd(
                [
                    sys.executable, str(CONVERTER),
                    "--full", str(full),
                    "--half-ascii", str(half_ascii),
                    "--half-katakana", str(half_katakana),
                    "--out", str(hex_path),
                    "--manifest", str(manifest_path),
                ]
            )
            self.assertEqual(
                conv.returncode, 0, msg=conv.stdout + conv.stderr
            )
            self.assertIn("full: 6879", conv.stdout)
            self.assertIn("total lines: 7037", conv.stdout)

            rom_path = tmp_path / "kanji-rom.bin"
            build = run_cmd(
                [
                    "cargo", "run", "--quiet", "--release",
                    "--manifest-path", str(BUILDER_MANIFEST),
                    "--", "--source", "shinonome",
                    "--manifest", str(manifest_path), "--strict",
                    str(hex_path), str(rom_path),
                ]
            )
            self.assertEqual(
                build.returncode, 0, msg=build.stdout + build.stderr
            )
            self.assertIn("included glyphs: 7035", build.stdout)

            verify = run_cmd(
                [
                    sys.executable, str(VERIFIER),
                    "--bdf-full", str(full),
                    "--bdf-half-ascii", str(half_ascii),
                    "--bdf-half-katakana", str(half_katakana),
                    "--hex", str(hex_path),
                    "--rom", str(rom_path),
                    "--strict-shinonome",
                ]
            )
            self.assertEqual(
                verify.returncode, 0,
                msg=verify.stdout + verify.stderr,
            )
            out = verify.stdout
            self.assertIn("bdf full: 6879", out)
            self.assertIn("bdf ascii: 95", out)
            self.assertIn("bdf katakana: 63", out)
            self.assertIn("hex lines: 7037", out)
            self.assertIn("rom expected stored full: 6877", out)
            self.assertIn("rom matched full: 6877", out)
            self.assertIn("rom matched half: 158", out)
            self.assertIn("not-stored full ku84 ten5", out)
            self.assertIn("not-stored full ku84 ten6", out)
            self.assertIn("PASS", out)


if __name__ == "__main__":
    unittest.main()
