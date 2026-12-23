# Status and checkpoint

Date: 2026-12-23 (round 2). ROM SHA-256:
`ade4ffd1aa3cc9f1e58dbb3af6dbfbcfafe1ea3e5ba3d1328a7bc65b0327fe88`
(25,636 bytes used of 1 MiB).

## Verified

| Check | Evidence |
| --- | --- |
| ROM builds and is exactly 1 MiB | `make`; `build/oss-3do-bios.bin` |
| No ARMv4+ instructions | `tools/check_isa.py` on the disassembly |
| ROM structure | `tools/check_rom.py` (reset entry, RomTag records, dipir range) |
| Host unit tests | `make test` (disc label and RomTag parsers) |
| CD commands, label, RomTag parse | boot log on 5DO and RePlay3DO |
| OS + misc component load and relocation | boot log: records `0x14000`, `0x18000`, `0x28000`, `0x38000` |
| Kernel handoff | boot log `handoff`; disc OS prints `Sherry`, `Operator`, `FileSystem` |
| Disc OS boots to the shell | 5DO: `operamath`, `graphics`, `audio`, `lmadm`, `eventbroker`, `Press STOP to quit` |
| Commercial game starts | 5DO: Psychic Detective Disc 1 reaches the title screen and the intro video |
| Input reaches the game | 5DO: START pauses the movie, A advances it |
| Splash logo | 5DO screenshot, centred; see `SPLASH.md` |

## Round 2 root cause (folio fault)

The disc OS faulted during early folio startup. The boot ROM's
`QueryROMSysInfo` dipir service was implemented as a C function. The disc OS
calls dipir services from a tightly bounded context, and the C prologue and
spilling corrupted the caller state; the OS then dispatched a folio vector
that resolved into VRAM and raised an illegal instruction.

Replacing the service with a stackless leaf ARM routine in the resident blob
(`src/resident.S`) removed the fault: the disc OS now boots fully and launches
the game on 5DO.

## Not verified / blocked

* Ten minutes of continuous play, menu navigation, save/load and audio
  correctness are not yet verified.
* RePlay3DO still reports `LCCD: Could not find xbus device` for the disc OS
  because of its XBUS device-discovery model; the same disc boots on 5DO.
  Tracked as a RePlay3DO issue (see PR #3 there).
* No real hardware test: `HARDWARE_UNVERIFIED`.

## Next steps

1. Drive the game through menus and confirm sustained gameplay, audio and
   NVRAM save/load.
2. Fix RePlay3DO's XBUS discovery so both emulators can boot the game.
3. Implement runtime disc re-entry and warm reset in dipir.
4. Improve the splash presentation and error screens.

## Reproduce

```sh
make
# 5DO
~/opt/5do/FiveDo.Cli run "GAME.cue" --bios build/oss-3do-bios.bin \
    --frames 4000 --kprint /tmp/kp.txt
# RePlay3DO
replay3do run --bios build/oss-3do-bios.bin --disc GAME.cue --frames 400 --json
```
