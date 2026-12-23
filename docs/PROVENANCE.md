# Provenance and licensing

The project is MIT licensed (`LICENSE`, Copyright (c) 2026 loach — holder name
contested; see Open questions). This record states where each part came from.
It is not a legal opinion.

## Code

All source in `src/`, `ld/` and `tools/` was written for this project, except
where a file header says otherwise:

* `tools/logo_convert.py` contains a PNG decoder adapted from
  oss-pce-cd-bios `tools/logo_convert.py` (MIT, Copyright (c) 2026 mao2009).
* `tools/inspect_disc.py` is this project's own tool.

No code was copied from a proprietary BIOS, from Portfolio, or from
opera-boot, Opera or FreeDO.  The DIPIR media-access/warm-resume contract was
derived from black-box observation and independently written; the Opera Boot
disassembly was consulted only to confirm the externally visible protocol
(cell and register use), not as a source of instruction sequences.

## Facts and specifications

Hardware and boot-protocol facts were learned from:

| Source | License | Use |
| --- | --- | --- |
| 3DO hardware documentation and the 3DO ARM60/MADAM/CLIO public descriptions | public | register map, memory map, CPU ISA |
| opera-libretro (Opera, a fork of 4DO/FreeDO) sources | GPL-2.0 | studied for hardware behaviour only; no code copied |
| opera-boot documentation and sources | GPL-2.0-only | studied for the boot contract only; no code copied |
| RePlay3DO (Owner project) | license pending Owner decision | hardware models and emulator behaviour |
| 5DO | proprietary binary | used as a black-box reference emulator |
| Owned 3DO game discs | commercial media, not redistributed | observed volume label, RomTag table and disc OS layout |

The boot ROM contains no proprietary BIOS bytes, no Portfolio code and no
game data. The disc OS is loaded from the user's own disc at runtime and is
never embedded in the ROM.

The logo asset is shared with oss-pce-cd-bios (MIT, original Owner-provided
branding); see `SPLASH.md`.

## Open questions

* The 3DO name and its compatibility implications are an Owner/legal
  question, not resolved by this document.
* `LICENSE` says "Copyright (c) 2026 loach" while this document and the logo
  asset name `mao2009` (README.md carries no copyright-holder line).  Which
  holder is correct is an Owner decision; no holder is changed by guesswork
  here.
* RePlay3DO's own license is an Owner decision tracked in that project; this
  document does not change it.
