# Status and checkpoint

Date: 2026-12-23 (round 3). ROM SHA-256:
`e4c823ed870b50ff35c7fea8f026535996eeea163983455587d204cc5825c1c9`
(26,008 bytes used of 1 MiB).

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
| Commercial game starts | 5DO: GAME-A-DISC-01 reaches the title screen and the intro video |
| Input reaches the game | 5DO: START pauses the movie, A advances it |
| Ten minutes of continuous play | 5DO: 36,000 frames with scripted A presses; the game advanced through Disc 1 scenes and requested Disc 2 (`INSERT DISH 2`) |
| Audio output | 5DO: 83 s stereo 44.1 kHz WAV, 89% non-zero samples, peak 29951 (correctness not verified) |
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

* Menu navigation, save/load and audio correctness are not yet verified.
* Disc 2 swap was not exercised (the game asks for Disc 2 at the end of the
  ten-minute run).
* RePlay3DO now passes the XBUS discovery (its controller poll no longer
  reports the drive-only POLRE bit) and the disc OS starts, but it stalls in
  the Operator startup; the remaining gap is XBUS interrupt/completion
  modelling. Tracked in RePlay3DO PR #3.
* No real hardware test: `HARDWARE_UNVERIFIED`.

## Round 3

| Item | Result |
| --- | --- |
| XBUS FIFO width | decided from the FIFO fill level after 512 word reads, never from data values |
| XBUS replies | drained by protocol length, residue drained, incomplete replies reported as errors |
| RomTag parser | exact-capacity terminator accepted; overflow and missing terminator rejected; boundary tests |
| Build | `make test` works from a clean tree; `-MMD -MP` header dependencies |
| Privacy | current files use `GAME-A` identifiers and no personal paths; `tools/privacy_check.py` in `make test` |
| RePlay3DO | after fixing missing MEI commands (0x02/0x85/0x09, unknown-command error reply) the disc OS now boots through eventbroker; next blocker is multi-sector CD data consistency (the OS's volume metadata is repaired, not shell/game startup) |
| Disc swap | 5DO swapped to Disc 2 at frame 33500; the game stayed at the insert-disc prompt, consistent with the still-unimplemented dipir runtime re-entry |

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
