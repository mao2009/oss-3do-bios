#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Focused regression tests for the Homebrew disc image builder (CR13-01/02).

Locks the ECMA-130 MODE1/2352 layout (sync field, BCD MSF, user data)
and the documented emulator-validation-only EDC/ECC scope, without
changing the existing 2048-sector oss-BIOS loader image.
"""
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import make_disc  # noqa: E402

SYNC = b"\x00" + b"\xff" * 10 + b"\x00"


def bcd(value):
    return ((value // 10) << 4) | (value % 10)


class MakeDiscTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="hb-disc-test-")
        self.addCleanup(self._tmp.cleanup)
        self.probe = Path(self._tmp.name) / "probe.bin"
        self.probe.write_bytes(bytes([0xEA, 0x00, 0x00, 0x3E]) * 16)

    def test_cue2352_sync_bcd_msf_and_scope(self):
        image = make_disc.build(self.probe)
        with tempfile.TemporaryDirectory() as tmp:
            bin_path = Path(tmp) / "disc.bin"
            cue_path = make_disc.write_cue2352(image, bin_path)
            raw = bin_path.read_bytes()
            n = len(image) // make_disc.SECTOR
            self.assertEqual(n, 229)
            self.assertEqual(len(raw), n * 2352)
            self.assertIn("TRACK 01 MODE1/2352", cue_path.read_text())
            for idx in range(n):
                off = idx * 2352
                self.assertEqual(raw[off:off + 12], SYNC, f"sector {idx} sync")
                lba = idx + 150
                m, rem = divmod(lba, 4500)
                s, f = divmod(rem, 75)
                expected_hdr = bytes((bcd(m), bcd(s), bcd(f), 0x01))
                self.assertEqual(raw[off + 12:off + 16], expected_hdr,
                                 f"sector {idx} BCD MSF/mode")
                self.assertEqual(raw[off + 16:off + 2064],
                                 image[idx * 2048:(idx + 1) * 2048],
                                 f"sector {idx} user data")
                # EDC (4) + intermediate (8) + ECC (276) = 288 zero bytes:
                # emulator-validation-only scope (CR13-02), not a burnable CD.
                self.assertEqual(raw[off + 2064:off + 2352], b"\x00" * 288,
                                 f"sector {idx} EDC/ECC tail")

    def test_bcd_msf_conversion(self):
        self.assertEqual(make_disc.bcd_msf(150), b"\x00\x02\x00")  # 00:02:00
        self.assertEqual(make_disc.bcd_msf(151), b"\x00\x02\x01")  # 00:02:01
        self.assertEqual(make_disc.bcd_msf(4500 + 59 * 75 + 74),
                         b"\x01\x59\x74")  # 01:59:74
        with self.assertRaises(ValueError):
            make_disc.bcd_msf(100 * 4500)

    def test_build_preserves_loader_layout(self):
        image = make_disc.build(self.probe)
        self.assertEqual(len(image), 229 * 2048)
        label = image[225 * 2048:226 * 2048]
        self.assertEqual(label[0], 1)
        self.assertEqual(label[1:6], b"\x5a" * 5)
        romtag = image[226 * 2048:227 * 2048]
        os_tag = romtag[0:32]
        misc_tag = romtag[32:64]
        self.assertEqual((os_tag[0], os_tag[1]), (0x0F, 0x07))
        self.assertEqual(int.from_bytes(os_tag[8:12], "big"), 1)
        self.assertEqual((misc_tag[0], misc_tag[1]), (0x0F, 0x0F))
        self.assertEqual(int.from_bytes(misc_tag[8:12], "big"), 2)
        self.assertEqual(romtag[64:96], bytes(32))  # terminator
        os_component = image[227 * 2048:228 * 2048]
        declared = int.from_bytes(os_component[4:8], "big")
        self.assertLessEqual(declared, make_disc.SECTOR)
        self.assertEqual(int.from_bytes(os_component[8:12], "big"),
                         make_disc.KERNEL_DEST)
        self.assertIn(self.probe.read_bytes(), os_component[:declared])

    def test_oversize_probe_rejected(self):
        self.probe.write_bytes(b"\x00" * 2048)
        with self.assertRaises(SystemExit):
            make_disc.build(self.probe)


if __name__ == "__main__":
    unittest.main()
