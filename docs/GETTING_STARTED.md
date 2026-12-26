# Getting Started

This guide explains how to build and use `oss-3do-bios`.

## What this is

`oss-3do-bios` is an independent, MIT-licensed boot ROM for the 3DO platform.
It is not an official manufacturer product and does not include proprietary BIOS
code, an operating system, or game data.

## Requirements

- `arm-none-eabi-gcc` (cross compiler)
- `arm-none-eabi-binutils` (assembler/linker/objcopy/objdump; usually installed as a dependency of the compiler package on Debian/Ubuntu)
- `make`
- `python3`

On Debian/Ubuntu-based systems (as used by CI):

```sh
sudo apt-get install gcc-arm-none-eabi make python3
```

## Build

From the repository root:

```sh
make
```

Outputs:

- `build/oss-3do-bios.bin` (1 MiB ROM image)
- SHA-256 checksum output from the build

Useful commands:

```sh
make size     # section sizes
make disasm   # disassembly
make test     # host tests / checks defined by the project
make clean
```

The toolchain prefix defaults to `arm-none-eabi-`. To override:

```sh
make TOOLCHAIN=arm-none-eabi-
```

## Use with an emulator

1. Build `build/oss-3do-bios.bin`.
2. Configure a compatible emulator to use that file as the BIOS/boot ROM.
3. Boot a 3DO disc image supported by your emulator setup.

No retail BIOS is required.

## Emulator notes

- **5DO**: currently the best-evidenced emulator.
- **Opera (opera-libretro)**: limited verification observed on an unmodified base core (see STATUS/Compatibility).
- **RePlay3DO**: partial compatibility; known blocking issue remains.

See [COMPATIBILITY.md](COMPATIBILITY.md) for evidence-based status.

## Kanji ROM (optional)

The Kanji ROM is an external, optional asset and is not distributed by this
repository. See [KANJI.md](KANJI.md) for build/provenance details.

## Troubleshooting / limits

If something does not boot, check [COMPATIBILITY.md](COMPATIBILITY.md) and
[STATUS.md](STATUS.md) first. This project is under active development and real
hardware is not verified (`HARDWARE_UNVERIFIED`).
