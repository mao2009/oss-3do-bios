# oss-3do-bios

An independent, MIT-licensed 3DO boot ROM.

The 3DO boot process is a two-stage design: the boot ROM initializes the
machine, reads the CD, loads the operating system that is mastered on the
disc and transfers control to it. This project implements that boot ROM. It
does not contain Portfolio or provide an operating system of its own, and it
does not include any proprietary BIOS, boot ROM or game data.

## Design policy

- Independent MIT firmware; not a copy of the retail BIOS.
- **No RSA signature gate.** Signed and unsigned discs and Homebrew are all
  accepted. This is a deliberate product decision (O-02), not a missing
  feature. The BOOT ROM does not authenticate disc content and does not
  provide Secure Boot; the RSA services are compatibility stubs that report
  success. Data safety checks (bounds, overflow, header, transfer length,
  corrupted data) are implemented independently of signature checking.
- Targets real 3DO hardware and compatible machines. No emulator-specific
  workarounds in the BIOS; emulator defects are fixed in the emulator.
- 1 MiB ROM image. Kanji ROM is an external, optional asset.
- Physical hardware is not available here: `HARDWARE_UNVERIFIED`.

## Status

| Item | State |
| --- | --- |
| Builds a 1 MiB ROM image | yes |
| ARM60/ARMv3 instruction subset enforced at build time | yes |
| CD-ROM (XBUS/MEI) transport | yes, verified on two emulators |
| Volume label + RomTag parsing | yes |
| Disc OS / misc component loading and relocation | yes |
| Kernel handoff (`r6`/`r7`/`r8` ABI) | yes |
| Splash logo display | yes, verified on 5DO |
| Disc OS runs a game to playable state | **not yet** - see `docs/STATUS.md` |
| Real hardware | not verified (`HARDWARE_UNVERIFIED`) |

## Build

Requirements: `arm-none-eabi-gcc` (binutils + newlib), `make`, `python3`.

```sh
make          # build/oss-3do-bios.bin (1 MiB) and its SHA-256
make size     # section sizes
make disasm   # disassembly
make clean
```

The toolchain prefix defaults to `arm-none-eabi-`; override `TOOLCHAIN` if it
lives elsewhere (see the Makefile).

## Using the ROM

Load `build/oss-3do-bios.bin` as the BIOS of an emulator (for example 5DO or
RePlay3DO) and boot a 3DO disc. No retail BIOS is used or required.

## Layout

```
src/start.S      reset entry, DRAM sizing, stacks, boot cells
src/resident.S   dipir service table, linked for DRAM 0x200
src/romtags.S    boot ROM RomTag table at 0x03001000
src/main.c       boot flow and dipir services
src/xbus.c       XBUS/MEI CD-ROM transport
src/disc.c       disc discovery, volume label, RomTag table
src/loader.c     component relocation and bounds checks
src/display.c    3DO video init and splash drawing
src/logo_data.*  generated splash data (see docs/SPLASH.md)
ld/rom.ld        ROM image layout
tools/           ROM padding, ISA check, logo conversion, disc inspector
docs/            boot contract, provenance, splash, status
```

## License

MIT. See `LICENSE` and `docs/PROVENANCE.md` for the origin of every part.
