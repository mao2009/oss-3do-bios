#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Minimal 3DO disc image builder for the oss-BIOS loader contract.

Format follows this repo's own loader sources (the executable
specification for discs booted under oss-BIOS):
  - src/disc_parse.c: volume label (byte0=1, bytes1-5 = 0x5A),
    RomTag entries (32 B: subsystem, type, version, revision, flags,
    type_specific, pad2, offset_sectors_be32, size_be32), table
    terminated by subsystem==0.
  - src/main.c: label probing blocks {0, 225, 33011}; OS tag =
    subsystem 0x0F type 0x07, misc tag type 0x0F (old) or 0x10.
  - src/loader.c component_load: component = 8-byte prelude
    (declared length at +4), then records {dest,len,payload} with
    dest>=0x10000 word-aligned, len>=128 word-aligned, terminated
    by dest==0. First OS record dest = kernel AIF address.
  - src/loader.c loader_validate_kernel: AIF header at kernel:
    words 0-3 branch/NOP/zero (>=1 real branch), bytes 0x10-0x13 =
    EF 00 00 11, ro@0x14 >= 0x100 aligned, rw/zi aligned, version
    byte at 0x94. Handoff jumps to kernel start (the branch).

Outputs raw 2048-byte-sector image by default; --cue2352 also
writes a MODE1/2352 .bin + .cue pair (ECMA-130 12-byte sync
00 FF*10 00, BCD A-MIN/A-SEC/A-FRAC header + mode 01, 2048 user
bytes), which FiveDo.Cli's disc reader accepts (raw 2048 .bin is
rejected by FiveDo as "neither CD sync header nor 2048-byte sectors"
when the size is not a whole sector count, and by extension its cue
path is the reliable container).

SCOPE LIMIT (CR13-02): the 288-byte MODE1 EDC/intermediate/ECC tail
is deliberately ZERO. EDC/ECC are NOT computed, so the --cue2352
container is for emulator validation only (the emulators read user
data); it is not a spec-compliant, burnable CD image. Computing a
valid ECMA-130 EDC + RS ECC is out of scope for this test disc.
"""
import struct
import sys
from pathlib import Path

SECTOR = 2048
SYNC = b"\x00" + b"\xff" * 10 + b"\x00"  # ECMA-130 14.1 sync field
KERNEL_DEST = 0x00010000
KERNEL_VERSION = 24  # >=24 selects BootData handoff ABI (src/main.c)


def be32(v):
    return struct.pack(">I", v)


def volume_label(total_blocks, vol_id=b"KANJI_PROBE"):
    label = bytearray(SECTOR)
    label[0] = 1
    label[1:6] = b"\x5a" * 5
    label[40:40 + len(vol_id)] = vol_id
    label[80:84] = be32(total_blocks)
    label[84:88] = be32(SECTOR)
    return bytes(label)


def romtag_entry(subsystem, typ, offset_sectors, size_bytes):
    e = bytearray(32)
    e[0] = subsystem
    e[1] = typ
    e[2] = 1  # version
    e[8:12] = be32(offset_sectors)
    e[12:16] = be32(size_bytes)
    return bytes(e)


def component(records):
    """records: [(dest, payload)] -> prelude + records + terminator.

    Payloads are padded to a multiple of 4 and at least 128 bytes
    (loader requires len>=128, len%4==0 for every record)."""
    body = bytearray()
    for dest, payload in records:
        payload = bytes(payload)
        if len(payload) % 4:
            payload += b"\0" * (4 - len(payload) % 4)
        if len(payload) < 128:
            payload += b"\0" * (128 - len(payload))
        body += be32(dest) + be32(len(payload)) + payload
    body += be32(0) + be32(0)  # terminator record
    declared = 8 + len(body)
    return be32(0) + be32(declared) + bytes(body)


def aif_kernel_image(code):
    """AIF header area (256 B incl. version@0x94) + code at +0x100.
    Word0 branches over the header area to code: B offset
    (0x100-8)/4 = 62 -> 0xEA00003E."""
    code = bytes(code)
    if len(code) % 4:
        code += b"\0" * (4 - len(code) % 4)
    ro = 256 + len(code)
    hdr = bytearray(256)
    hdr[0:4] = be32(0xEA00003E)  # B +0x100 (over AIF/3DO header area)
    hdr[0x10:0x14] = bytes([0xEF, 0x00, 0x00, 0x11])
    hdr[0x14:0x18] = be32(ro)
    hdr[0x18:0x1C] = be32(0)  # RW size
    hdr[0x1C:0x20] = be32(0)  # ZI size
    hdr[0x94] = KERNEL_VERSION
    hdr[0x95] = 0  # revision
    hdr[0xC0:0xC0 + 11] = b"KANJI_PROBE"  # loader requires a name @+0xC0
    return bytes(hdr) + code


def build(probe_path):
    probe = Path(probe_path).read_bytes()
    kernel = aif_kernel_image(probe)
    os_component = component([(KERNEL_DEST, kernel)])
    misc_component = component([(0x00020000, bytes(128))])

    if len(os_component) > SECTOR or len(misc_component) > SECTOR:
        raise SystemExit(
            "component exceeds one sector; RomTag offsets are fixed "
            "(OS=1, misc=2) — grow the disc layout first")
    romtag = bytearray()
    romtag += romtag_entry(0x0F, 0x07, 1, len(os_component))
    romtag += romtag_entry(0x0F, 0x0F, 2, len(misc_component))
    romtag += bytes(32)  # terminator (subsystem == 0)
    romtag = bytes(romtag) + bytes(SECTOR - len(romtag))

    total = 229
    image = bytearray(SECTOR * total)
    image[225 * SECTOR:226 * SECTOR] = volume_label(total)
    image[226 * SECTOR:227 * SECTOR] = romtag
    image[227 * SECTOR:227 * SECTOR + len(os_component)] = os_component
    image[228 * SECTOR:228 * SECTOR + len(misc_component)] = misc_component
    return bytes(image)


def bcd_msf(lba):
    """ECMA-130 14.2/22.3.3 absolute MSF as three BCD bytes (A-MIN/SEC/FRAC)."""
    minute, rem = divmod(lba, 4500)
    second, frame = divmod(rem, 75)
    if minute > 99:
        raise ValueError(f"MSF minute out of BCD range: {minute}")
    return bytes((((v // 10) << 4) | (v % 10)) for v in (minute, second, frame))


def write_cue2352(image, bin_path):
    if len(image) % SECTOR:
        raise ValueError("image length must be a whole number of 2048-byte sectors")
    out = bytearray()
    n = len(image) // SECTOR
    for idx in range(n):
        sec = image[idx * SECTOR:(idx + 1) * SECTOR]
        hdr = bcd_msf(idx + 150) + b"\x01"  # BCD MSF + MODE1 sector mode
        # ECMA-130: 12 sync + 4 header + 2048 user + 4 EDC + 8 intermediate
        # + 276 ECC = 2352. EDC/ECC tail stays zero (emulator-validation
        # scope only; see module docstring and tools/homebrew-kanji/README.md).
        out += SYNC + hdr + sec + b"\0" * 288
    Path(bin_path).write_bytes(bytes(out))
    cue = Path(str(bin_path) + ".cue")
    cue.write_text(
        f'FILE "{Path(bin_path).name}" BINARY\n'
        "  TRACK 01 MODE1/2352\n"
        "    INDEX 01 00:00:00\n"
    )
    return cue


def main(argv):
    here = Path(__file__).resolve().parent
    repo = here.parent.parent
    default_probe = str(repo / "tools/homebrew-kanji/out/kanji_probe.bin")
    pos = [a for a in argv[1:] if not a.startswith("--")]
    out = pos[0] if pos else "/tmp/kanji_probe_disc.bin"
    probe = pos[1] if len(pos) > 1 else default_probe
    if not Path(probe).exists():
        print(f"probe binary not found: {probe} (run build.sh first)",
              file=sys.stderr)
        return 1
    image = build(probe)
    Path(out).write_bytes(image)
    print(f"wrote {out}: {len(image) // SECTOR} sectors ({len(image)} B), "
          f"probe={Path(probe).stat().st_size}B")
    if "--cue2352" in argv:
        cue = write_cue2352(image, out)
        print(f"wrote {cue} (+2352 BIN)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
