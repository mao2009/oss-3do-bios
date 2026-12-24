#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Output-safety tests for the Kanji ROM builder (CR09-11).

The builder writes its ROM atomically (temp file in the same
directory + fsync + rename), so a failed build must never destroy
a pre-existing output ROM, and no temp files may be left behind.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BUILDER_MANIFEST = REPO_ROOT / "tools" / "kanji-rom-builder" / "Cargo.toml"
CONVERTER = REPO_ROOT / "tools" / "bdf_to_kanji_hex.py"

# One valid half-width ASCII glyph (16 rows x 1 byte), HEX format.
SYNTHETIC_HEX = "0041:" + "FF" * 16 + "\n"


def run_builder(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            "cargo", "run", "--quiet", "--release",
            "--manifest-path", str(BUILDER_MANIFEST),
            "--", *args,
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=300,
    )


class OutputSafety(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="kanji-outsafe-")
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.hex_path = self.dir / "in.hex"
        self.hex_path.write_text(SYNTHETIC_HEX, encoding="utf-8")
        self.out = self.dir / "kanji-rom.bin"

    def temp_leftovers(self) -> list[str]:
        return [p.name for p in self.dir.iterdir() if ".tmp" in p.name]

    def test_successful_build_writes_rom_without_temp_leftovers(self) -> None:
        result = run_builder(
            "--source", "custom", str(self.hex_path), str(self.out)
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.out.stat().st_size, 1048576)
        self.assertEqual(self.temp_leftovers(), [])

    def test_failed_build_preserves_existing_rom(self) -> None:
        sentinel = b"SENTINEL-EXISTING-ROM" * 16
        self.out.write_bytes(sentinel)
        # Shinonome without a manifest is rejected (exit 2) before
        # any output handling; the sentinel must survive untouched.
        result = run_builder(
            "--source", "shinonome", str(self.hex_path), str(self.out)
        )
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertEqual(self.out.read_bytes(), sentinel)
        self.assertEqual(self.temp_leftovers(), [])

    def test_failed_build_bad_manifest_preserves_existing_rom(self) -> None:
        sentinel = b"SENTINEL-EXISTING-ROM" * 16
        self.out.write_bytes(sentinel)
        bad_manifest = self.dir / "bad.json"
        bad_manifest.write_text("{}", encoding="utf-8")
        result = run_builder(
            "--source", "shinonome",
            "--manifest", str(bad_manifest),
            str(self.hex_path), str(self.out),
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(self.out.read_bytes(), sentinel)
        self.assertEqual(self.temp_leftovers(), [])

    def test_write_failure_preserves_and_cleans_up(self) -> None:
        # Output path is an existing directory: the atomic rename
        # must fail, the directory stays intact, no temp remains.
        outdir = self.dir / "out-as-dir"
        outdir.mkdir()
        marker = outdir / "keep.txt"
        marker.write_text("keep", encoding="utf-8")
        result = run_builder(
            "--source", "custom", str(self.hex_path), str(outdir)
        )
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(marker.is_file())
        self.assertEqual(self.temp_leftovers(), [])

    def test_second_successful_build_replaces_atomically(self) -> None:
        first = run_builder(
            "--source", "custom", str(self.hex_path), str(self.out)
        )
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        first_bytes = self.out.read_bytes()
        second = run_builder(
            "--source", "custom", str(self.hex_path), str(self.out)
        )
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertEqual(self.out.read_bytes(), first_bytes)
        self.assertEqual(self.temp_leftovers(), [])


if __name__ == "__main__":
    unittest.main()
