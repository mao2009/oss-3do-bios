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

This project implements that boot ROM. It does **not** contain Portfolio and
does **not** provide an operating system of its own. Inspections performed
for this project found no evidence of proprietary BIOS, boot ROM, or game
data being included. It is not an official manufacturer product.

## Why this project

- Preserve and study the 3DO platform with open, inspectable firmware.
- Provide an independently developed, MIT-licensed boot ROM that can be built from source.
- Improve emulator and developer workflows with transparent behavior and tests.
- Keep the boot path understandable for future maintenance and research.

## Design policy

- Independent MIT firmware; not a copy of the retail BIOS.
- **No RSA signature gate.** Signed and unsigned discs and homebrew are all accepted. This is a deliberate product decision, not a missing feature. The boot ROM does not authenticate disc content and does not provide secure boot; RSA-related services are compatibility stubs that report success. Data-safety checks (bounds, overflow, header, transfer length, corrupted data) are implemented independently of signature checking.
- Targets real 3DO hardware and compatible machines. No emulator-specific workarounds in the BIOS; emulator defects should be fixed in the emulator.
- 1 MiB ROM image. Kanji ROM is an external, optional asset.
- Physical hardware is not available here: `HARDWARE_UNVERIFIED`.

## Key features

- 1 MiB boot ROM image built from source.
- ARM60 / ARMv3 instruction-subset enforcement at build time.
- CD-ROM (XBUS/MEI) transport, volume label parsing, and RomTag parsing.
- Disc OS / component loading, relocation, and kernel handoff.
- Splash logo display.
- Multi-disc game support: disc swap followed by an emulator-provided reset can continue in recorded scenarios (not seamless without reset); persistent NVRAM.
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
| Commercial-content boot verification (5DO) | Observed (limited; see [Status](docs/STATUS.md)) |
| Commercial-content boot/FMV verification (Opera, unmodified base core) | Observed (limited; see [Status](docs/STATUS.md)) |
| Multi-disc support / disc swap continuation | Owner-verified historically (manual practical acceptance, Phase 3); automated evidence partial. Re-verified on latest main OSS BIOS (7bf65d6) for limited scenarios: 5DO 1.27.0 swap-without-reset stayed at prompt (no continuation); 5DO segmented process restart with preserved NVRAM showed continuation-like behavior; Opera fork (`mao2009/opera-libretro` ff400465, PR #21 auto-reset) auto-reset on disc change was observed but continuation after auto-reset was not observed in this run; upstream `libretro/opera-libretro` ad9d717 has no disc-control auto-reset. Seamless swap without reset is not claimed. |
| In-game save/load / NVRAM content | Owner-verified historically (manual practical acceptance, Phase 3); automated evidence partial (NVRAM persistence across emulator runs observed) |
| RePlay3DO compatibility | Partial (early OS startup progresses; blocking issue remains) |
| Real hardware | Not verified (`HARDWARE_UNVERIFIED`) |

For detailed, evidence-based status, see [docs/STATUS.md](docs/STATUS.md) and
[Compatibility](docs/COMPATIBILITY.md).

## Emulator compatibility

| Emulator | Status | Notes |
| --- | --- | --- |
| 5DO | Best current evidence | Disc OS boot and limited commercial-content boot verification observed; some scenarios remain unverified. |
| Opera (opera-libretro, unmodified base core) | Limited verification observed | Disc OS boot and limited commercial-content boot/FMV observed on a specific unmodified base core documented in STATUS; broader compatibility not verified. |
| RePlay3DO | Partial | Early OS startup progresses; a blocking issue remains around XBUS interrupt/completion behavior (see STATUS/REPLAY3DO-HANDOFF). |

Behavior differs by emulator and by emulator/core version. Multi-disc continuation after a disc swap requires an emulator-provided reset. In this round, auto-reset on disc change was observed in the `mao2009/opera-libretro` fork (PR #21, ff400465), while upstream `libretro/opera-libretro` (ad9d717) does not contain that auto-reset. 5DO 1.27.0 CLI did not auto-reset on swap and has no in-session manual reset CLI command; only a segmented process restart with preserved NVRAM was observed. Not verified on RePlay3DO. See [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md)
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
- Multi-disc game support has Owner manual practical acceptance (Phase 3, see docs/CD_BOOT_COMPAT_PHASE3.md); automated evidence remains partial and no exhaustive guarantee is claimed. Latest-main-OSS-BIOS (7bf65d6) limited re-verification: 5DO 1.27.0 swap (disc replaced, no reset) stayed at the disc-change prompt; a segmented 5DO process restart with preserved NVRAM showed continuation-like behavior (not an in-session manual reset; 5DO CLI has no in-session reset command). `mao2009/opera-libretro` fork (PR #21, ff400465) auto-reset on disc change was observed, but continuation after auto-reset was not observed in this run; upstream `libretro/opera-libretro` ad9d717 does not contain that auto-reset. Order is: swap disc first, then emulator reset, then continuation/resume. Seamless disc swapping without a reset is not claimed; reset is emulator-provided, not BIOS-provided. Not verified on RePlay3DO/original hardware. The Owner has also manually tested multi-disc disc swapping and reported no issues within the tested scope (procedure, emulator/version, reset involvement, and title count not recorded).
- RePlay3DO has a blocking issue after early OS startup around XBUS interrupt/completion behavior (cause details may evolve; see technical docs).
- Emulator-specific workarounds are not added to the BIOS; emulator defects should be fixed in the emulator.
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
