# SPDX-License-Identifier: MIT
#!/usr/bin/env python3
"""Pad a raw ROM image to the fixed 3DO boot ROM size."""
import sys


def main() -> int:
    if len(sys.argv) != 4:
        print("usage: pad_rom.py IN OUT SIZE", file=sys.stderr)
        return 2
    src, dst, size = sys.argv[1], sys.argv[2], int(sys.argv[3], 0)
    with open(src, "rb") as f:
        data = f.read()
    if len(data) > size:
        print(f"ROM image {len(data)} bytes exceeds {size}", file=sys.stderr)
        return 1
    with open(dst, "wb") as f:
        f.write(data)
        f.write(b"\0" * (size - len(data)))
    print(f"ROM {dst}: {len(data)} bytes used, padded to {size}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
