#!/bin/sh
# SPDX-License-Identifier: MIT
# Build the GCC homebrew probe and ISA-check it for ARM60 (ARMv3).
# Usage: build.sh [toolchain-bin-dir] [out-dir]
# Defaults: the user-local toolchain bin dir (see Makefile), ./out next
# to this script.
set -eu
CD=${CD:-arm-none-eabi-}
TC=${1:-$HOME/.local/arm-toolchain/usr/bin}
OUT=${2:-$(dirname "$0")/out}
mkdir -p "$OUT"
CC="$TC/${CD}gcc"
OBJCOPY="$TC/${CD}objcopy"
OBJDUMP="$TC/${CD}objdump"
SRC=$(dirname "$0")
REPO=$(dirname "$SRC")/..
ARCHFLAGS="-march=armv4 -marm -mno-thumb-interwork -mbig-endian -mfloat-abi=soft -mno-unaligned-access"
# Compile C with -Os -ffreestanding; check for ARMv4-only instructions.
"$CC" $ARCHFLAGS -Os -g -std=c11 -ffreestanding -fno-builtin -fno-pic \
    -fno-stack-protector -Wall -Wextra \
    -c "$SRC/kanji_probe.c" -o "$OUT/kanji_probe.o"
"$CC" $ARCHFLAGS -g -c "$SRC/start.S" -o "$OUT/start.o"
"$CC" $ARCHFLAGS -nostdlib -nostartfiles -T "$SRC/link.ld" \
    -o "$OUT/kanji_probe.elf" "$OUT/start.o" "$OUT/kanji_probe.o"
python3 "$REPO/tools/check_isa.py" "$OBJDUMP" "$OUT/kanji_probe.elf"
"$OBJCOPY" -O binary "$OUT/kanji_probe.elf" "$OUT/kanji_probe.bin"
wc -c "$OUT/kanji_probe.bin"
sha256sum "$OUT/kanji_probe.bin"
