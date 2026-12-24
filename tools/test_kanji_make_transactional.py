#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Transactional-generation regression tests (CR10-01/02).

Exercises the real Makefile path:
* a failing build (wrong expected ROM hash) must leave the published
  `current` generation untouched and clean its staging directory;
* two parallel `make kanji-rom` runs must both succeed and leave a
  valid published generation with no staging leftovers.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
ARCHIVE = REPO_ROOT / "build" / "kanji-font" / "shinonome-0.9.11p1.tar.bz2"


def run_make(kdir: Path, extra: list[str], timeout: int = 600,
             env_extra: dict[str, str] | None = None):
    env = dict(os.environ)
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        ["make", "kanji-rom", f"KANJI_DIR={kdir}",
         f"SHINONOME_ARCHIVE_LOCAL={ARCHIVE}", *extra],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=timeout, env=env,
    )


@unittest.skipUnless(ARCHIVE.is_file(), "font archive cache not present")
class TransactionalMake(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="kanji-txn-")
        self.addCleanup(self._tmp.cleanup)
        self.kdir = Path(self._tmp.name) / "font"
        result = run_make(self.kdir, [])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.current = self.kdir / "current"
        self.assertTrue(self.current.is_symlink())

    def staging_leftovers(self, root: Path | None = None) -> list[str]:
        root = root or self.kdir
        names = [p.name for p in root.iterdir()] if root.is_dir() else []
        gens = root / "generations"
        if gens.is_dir():
            names += [p.name for p in gens.iterdir()]
        return [n for n in names if ".stage" in n or ".fontstage" in n or ".gen." in n]

    def test_failed_build_preserves_published_generation(self) -> None:
        before = os.readlink(self.current)
        rom_before = (self.current / "kanji-rom.bin").read_bytes()
        result = run_make(
            self.kdir,
            ["EXPECTED_ROM_SHA256=" + "0" * 64],
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("refusing publication", result.stdout + result.stderr)
        self.assertEqual(os.readlink(self.current), before)
        self.assertEqual((self.current / "kanji-rom.bin").read_bytes(), rom_before)
        self.assertEqual(self.staging_leftovers(), [])

    def test_corrupt_existing_generation_refused(self) -> None:
        # CR11-01 RED->GREEN: corrupt the published generation's HEX;
        # the next build must refuse to reuse it and must not move
        # `current`.
        before = os.readlink(self.current)
        gen_hex = self.current / "shinonome.hex"
        data = bytearray(gen_hex.read_bytes())
        data[10] ^= 0xFF
        gen_hex.write_bytes(bytes(data))
        result = run_make(self.kdir, [])
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("failed verification", result.stdout + result.stderr)
        self.assertEqual(os.readlink(self.current), before)

    def test_missing_generation_record_refused(self) -> None:
        # CR11-15/F3: a generation without generation.json is
        # incomplete and must be refused.
        before = os.readlink(self.current)
        record = self.current / "generation.json"
        saved = record.read_bytes()
        record.unlink()
        try:
            result = run_make(self.kdir, [])
            self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("failed verification", result.stdout + result.stderr)
            self.assertEqual(os.readlink(self.current), before)
        finally:
            record.write_bytes(saved)

    def test_parallel_first_publish_race_converges(self) -> None:
        fresh = Path(self._tmp.name) / "fresh-font"
        procs = [
            subprocess.Popen(
                ["make", "kanji-rom", f"KANJI_DIR={fresh}",
                 f"SHINONOME_ARCHIVE_LOCAL={ARCHIVE}"],
                cwd=REPO_ROOT, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True,
            )
            for _ in range(2)
        ]
        for proc in procs:
            out, _ = proc.communicate(timeout=900)
            self.assertEqual(proc.returncode, 0, out)
        gens = fresh / "generations"
        stray = [str(p) for p in gens.rglob(".gen.*")]
        self.assertEqual(stray, [])
        gen_dirs = [p for p in gens.iterdir() if p.is_dir()]
        self.assertEqual(len(gen_dirs), 1, [str(p) for p in gens.iterdir()])
        names = sorted(p.name for p in gen_dirs[0].iterdir())
        self.assertEqual(
            names,
            [
                "generation.json",
                "kanji-rom.bin",
                "shinonome-0.9.11p1.manifest.json",
                "shinonome.hex",
            ],
        )
        rom = (fresh / "current" / "kanji-rom.bin").read_bytes()
        self.assertEqual(len(rom), 1048576)

    def test_parallel_builds_converge(self) -> None:
        procs = [
            subprocess.Popen(
                ["make", "kanji-rom", f"KANJI_DIR={self.kdir}",
                 f"SHINONOME_ARCHIVE_LOCAL={ARCHIVE}"],
                cwd=REPO_ROOT, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True,
            )
            for _ in range(2)
        ]
        for proc in procs:
            out, _ = proc.communicate(timeout=900)
            self.assertEqual(proc.returncode, 0, out)
        self.assertTrue(self.current.is_symlink())
        rom = (self.current / "kanji-rom.bin").read_bytes()
        self.assertEqual(len(rom), 1048576)
        self.assertEqual(self.staging_leftovers(), [])

    def test_sync_failure_during_publish_preserves_generation(self) -> None:
        # Shim `sync` to exit 1 during generation publish.
        # make must fail, no current (first build), no temp leftovers,
        # and a clean rerun must recover and publish.
        shim_dir = Path(self._tmp.name) / "shim"
        shim_dir.mkdir()
        shim = shim_dir / "sync"
        shim.write_text("#!/bin/bash\nexit 1\n")
        shim.chmod(0o755)

        env = dict(os.environ)
        env["PATH"] = str(shim_dir) + os.pathsep + env["PATH"]

        fresh = Path(self._tmp.name) / "sync-font"
        result = run_make(fresh, [], env_extra=env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("kanji-rom", result.stderr + result.stdout)
        # No current may exist for a first build
        self.assertFalse((fresh / "current").exists())
        # No leftover staging/temp dirs
        self.assertEqual(self.staging_leftovers(fresh), [])
        gens = fresh / "generations"
        stray = [p.name for p in gens.iterdir()] if gens.is_dir() else []
        self.assertEqual(stray, [])
        # Clean rerun must recover and publish the new generation
        result2 = run_make(fresh, [])
        self.assertEqual(result2.returncode, 0)
        self.assertTrue((fresh / "current").is_symlink())
        self.assertEqual(len((fresh / "current" / "kanji-rom.bin").read_bytes()), 1048576)

    def test_corrupt_cached_archive_refused(self) -> None:
        # Flip one byte of the cached archive inside the temp KANJI_DIR;
        # the SHA-256 check must fail and no new generation is published.
        cached = self.kdir / "shinonome-0.9.11p1.tar.bz2"
        self.assertTrue(cached.is_file())
        data = bytearray(cached.read_bytes())
        data[100] ^= 0xFF  # Flip one byte inside the bzip2 stream
        cached.write_bytes(bytes(data))

        before = os.readlink(self.current)
        result = run_make(self.kdir, [])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("CHECKSUM mismatch", result.stderr)
        self.assertEqual(os.readlink(self.current), before)
        self.assertEqual(self.staging_leftovers(), [])
        self.assertEqual(
            [p.name for p in self.kdir.iterdir() if ".archive" in p.name], []
        )


if __name__ == "__main__":
    unittest.main()
