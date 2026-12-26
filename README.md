# oss-3do-bios

[![CI](https://github.com/mao2009/oss-3do-bios/actions/workflows/ci.yml/badge.svg)](https://github.com/mao2009/oss-3do-bios/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Sponsor](https://img.shields.io/badge/sponsor-GitHub%20Sponsors-pink)](https://github.com/sponsors/mao2009)

An open-source BIOS for the 3DO platform.

*Preserving the past. Building an open future.*

**Language:** English | [日本語](README.ja.md)

## Overview

`oss-3do-bios` is an independent, MIT-licensed boot ROM for the 3DO platform.
It initializes the hardware, reads a disc, loads the operating system mastered
on that disc, and hands control to it.

This project implements that boot ROM. It does **not** contain Portfolio, does
**not** provide an operating system of its own, and does **not** include any
proprietary BIOS, boot ROM, or game data. It is not an official manufacturer
product.

## Why this project

- Preserve and study the 3DO platform with open, inspectable firmware.
- Provide a legal, MIT-licensed boot ROM that can be built from source.
- Improve emulator and developer workflows with transparent behavior and tests.
- Keep the boot path understandable for future maintenance and research.

## Key features

- 1 MiB boot ROM image built from source.
- ARM60 / ARMv3 instruction-subset enforcement at build time.
- CD-ROM (XBUS/MEI) transport, volume label parsing, and RomTag parsing.
- Disc OS / component loading, relocation, and kernel handoff.
- Splash logo display.
- Open-source Kanji ROM build tooling (Shinonome-based; external, optional asset).
- No RSA signature gate (deliberate design): signed discs, unsigned discs, and
  homebrew are accepted. The boot ROM does not authenticate disc content and
  does not provide secure boot.

## Current status

This project is under active development. Compatibility is improving, but it is
not a complete replacement for all use cases.

| Item | Status |
| --- | --- |
| Build a 1 MiB ROM image | Yes |
| ARM60/ARMv3 instruction subset enforced at build time | Yes |
| CD-ROM (XBUS/MEI) transport | Yes, verified on emulators |
| Volume label + RomTag parsing | Yes |
| Disc OS / component loading and relocation | Yes |
| Kernel handoff (`r6`/`r7`/`r8` ABI) | Yes |
| Splash logo display | Yes, verified on 5DO |
| Disc OS boots to shell (5DO) | Yes |
| Commercial game boot verification (5DO) | In progress / evidence exists (see [Status](docs/STATUS.md)) |
| RePlay3DO compatibility | Partial (boots to OS startup; known blocking issue remains) |
| Real hardware | Not verified (`HARDWARE_UNVERIFIED`) |

For detailed, evidence-based status, see [docs/STATUS.md](docs/STATUS.md) and
[Compatibility](docs/COMPATIBILITY.md).

## Emulator compatibility

| Emulator | Status | Notes |
| --- | --- | --- |
| 5DO | Best current support | Disc OS boot and commercial-game boot verification have been observed; some behaviors remain unverified. |
| RePlay3DO | Partial | Disc OS startup progresses, but a known XBUS interrupt/completion-model gap remains. |

Behavior differs by emulator. See [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md)
for details and limits.

## Getting started

### Requirements

- `arm-none-eabi-gcc` (binutils + newlib)
- `make`
- `python3`

### Build

```sh
make          # build/oss-3do-bios.bin (1 MiB) and its SHA-256
make size     # section sizes
make disasm   # disassembly
make clean
```

The toolchain prefix defaults to `arm-none-eabi-`; override `TOOLCHAIN` if it
lives elsewhere (see the Makefile).

### Use the ROM

Load `build/oss-3do-bios.bin` as the BIOS in a compatible emulator (for example,
5DO or RePlay3DO) and boot a 3DO disc. No retail BIOS is used or required.

For more details, see [Getting Started](docs/GETTING_STARTED.md).

## Downloads

There are no prebuilt release binaries yet. Build the ROM from source with
`make`.

## Documentation

- [Getting Started](docs/GETTING_STARTED.md)
- [Compatibility](docs/COMPATIBILITY.md)
- [FAQ](docs/FAQ.md)
- [Documentation Index](docs/INDEX.md)
- [Status / Evidence](docs/STATUS.md)
- [Boot / Contract](docs/BOOT.md)
- [Kanji ROM](docs/KANJI.md)
- [Privacy / Publication Rules](docs/PRIVACY.md)
- [Provenance](docs/PROVENANCE.md)

## Website

Project website (GitHub Pages source): [`website/`](website/).  
Public site URL: to be published after the repository Pages setting is enabled
by the owner.

## Known limitations

- Real hardware is not verified (`HARDWARE_UNVERIFIED`).
- Compatibility is not complete; not all games or scenarios are supported.
- Disc swap continuation is not verified.
- In-game save/load and NVRAM content verification are not complete.
- RePlay3DO has a known blocking issue after early OS startup.
- The boot ROM does not implement RSA signature authentication (by design).

## Contributing

Contributions are welcome. Please read [CONTRIBUTING.md](CONTRIBUTING.md)
before opening an issue or pull request.

This project handles compatibility evidence carefully. Do not include personal
data, private media identifiers, commercial game titles, or copyrighted game
assets in public contributions. See [docs/PRIVACY.md](docs/PRIVACY.md).

## License

MIT. See [LICENSE](LICENSE).

For the origin of code/assets and third-party notices, see
[docs/PROVENANCE.md](docs/PROVENANCE.md) and [docs/THIRD_PARTY.md](docs/THIRD_PARTY.md).

## Support

If you find this project useful, you can support development via GitHub
Sponsors:

- https://github.com/sponsors/mao2009

Support helps sustain open-source development, compatibility improvements,
verification, and documentation. Sponsorship does not guarantee specific
features, timelines, or hardware support outcomes.
