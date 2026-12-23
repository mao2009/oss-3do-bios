# SPDX-License-Identifier: MIT
#!/usr/bin/env python3
"""List the 3DO volume label and file tree of a MODE1/2352 disc image.

Usage: inspect_disc.py IMAGE.bin [--extract DIR]

This is a development aid, not part of the boot ROM.  It reads the primary
label at block 225 and walks the directory avatars.
"""
import argparse
import struct
import sys
from pathlib import Path

SECTOR = 2352
USER = 2048
LABEL_BLOCK = 225


def read_block(f, lba):
    f.seek(lba * SECTOR + 16)
    return f.read(USER)


def entries(block):
    nxt, _prev, _flags, first_free, first = struct.unpack(">iiIII", block[:20])
    out = []
    off = first
    while off and off < first_free:
        flags, uid, typ, _bs, bytec, blocks, _burst, _gap = struct.unpack(
            ">8I", block[off:off + 32])
        name = block[off + 32:off + 64].split(b"\0")[0].decode("latin1")
        last, = struct.unpack(">I", block[off + 64:off + 68])
        avatars = struct.unpack(">%dI" % (last + 1),
                                block[off + 68:off + 68 + 4 * (last + 1)])
        out.append((name, typ, bytec, blocks, avatars))
        if flags & 0x80000000:
            break
        off += 68 + 4 * (last + 1)
    return nxt, out


def walk(f, lba, prefix, depth, extract, seen):
    if lba in seen or depth > 6:
        return
    seen.add(lba)
    _nxt, ents = entries(read_block(f, lba))
    for name, typ, bytec, blocks, avatars in ents:
        print(f"{prefix}{name}  type=0x{typ:08x} bytes={bytec} blocks={blocks}")
        if typ == 0x2A646972:  # *dir
            walk(f, avatars[0], prefix + "  ", depth + 1, extract, seen)
        elif extract:
            target = extract / (prefix.strip().replace(" ", "_") + name)
            target.parent.mkdir(parents=True, exist_ok=True)
            data = bytearray()
            for av in avatars:
                data += read_block(f, av)
            target.write_bytes(bytes(data[:bytec]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("image", type=Path)
    ap.add_argument("--extract", type=Path)
    args = ap.parse_args()
    with open(args.image, "rb") as f:
        label = read_block(f, LABEL_BLOCK)
        if label[0] != 1 or label[1:6] != b"ZZZZZ":
            print("no valid volume label at block 225", file=sys.stderr)
            return 1
        volid = label[40:72].split(b"\0")[0].decode("latin1")
        block_count, block_size = struct.unpack(">II", label[80:88])
        last, = struct.unpack(">I", label[96:100])
        avatars = struct.unpack(">8I", label[100:132])[:last + 1]
        print(f"volume: {volid!r} blocks={block_count} size={block_size}")
        walk(f, avatars[0], "", 0, args.extract, set())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
