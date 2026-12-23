# Status and checkpoint

Date: 2026-12-23. ROM SHA-256: `0b5fb68b2e661a694f6cac752d8e0de55249bea67e7bce6f096a8f58c0fc1a5b` (25404 bytes used of 1 MiB).

license-analyzer 0.1.0 on this tree: 0 merge blockers (2 diagnostics: no-SPDX info for non-source files, binary asset). This file records what was actually verified, what was not,
and where the next session should start.

## Verified

| Check | Evidence |
| --- | --- |
| ROM builds and is exactly 1 MiB | `make`; `build/oss-3do-bios.bin` |
| No ARMv4+ instructions | `tools/check_isa.py` on the disassembly |
| CD commands, label, RomTag parse | boot log on 5DO and RePlay3DO |
| OS + misc component load and relocation | boot log: records `0x14000`, `0x18000`, `0x28000`, `0x38000` |
| Kernel handoff | boot log `handoff`; disc OS prints `Sherry`, `Operator`, `FileSystem` |
| Splash logo | 5DO screenshot, centred; see `SPLASH.md` |
| Reference works on the same emulator | opera-boot (GPL, local only) boots the same disc to the shell on 5DO |

## Not verified / blocked

* **The disc OS does not finish booting with this ROM.** After
  `FS cache enabled` the OS faults:
  * 5DO: `Illegal Instruction task=1fc4b0 addr=2b0080`
  * RePlay3DO: `Illegal Instruction task=... addr=3410100`
    (RePlay3DO additionally reports `LCCD: Could not find xbus device`,
    which 5DO does not; that is an emulator XBUS modelling gap.)
* No commercial game has been started, played or verified.
* No real hardware test: `HARDWARE_UNVERIFIED`.

## Investigation notes

* With the reference boot ROM on 5DO the same disc OS reaches the shell
  (`operamath`, `graphics`, `audio`, `lmadm`, `eventbroker`,
  `Press STOP to quit`), so the disc OS itself can run on 5DO.
* Both boot ROMs return `-2` for the OS's `QueryROMSysInfo` tags
  (`0x10002`, `0x30002`, `0x10007`, `0x10006`); this is not the difference.
* The OS queries `0x10006` in a loop in both cases (that tag reads ADBIO).
* The fault is an indirect call through a folio vector table whose entry
  resolves to a VRAM address. The vector table / folio structure appears
  corrupted by the time the OS dispatches it.
* Ruled out by A/B tests: splash enabled/disabled, gap clearing, old vs new
  handoff ABI, POLL interrupt-enable bits, SVC stack top reset, ROM tag
  offset encoding, 1 MiB vs 2 MiB VRAM.
* RePlay3DO changes made locally for testing (not part of this repository):
  MADAM `MSYS` now uses the hardware encoding (`0x29` for 2 MiB DRAM +
  1 MiB VRAM), and writes to the MADAM ID register are captured as the
  debug character channel.

## Next steps

1. Compare the folio vector table and its owning folio structure between the
   reference boot and this ROM at the same dispatch point (GDB stub works:
   `set endian big` is required).
2. Check whether the disc OS expects the old-misc resident routines at
   `0xC000` even with a modern misc component.
3. Implement runtime disc re-entry / warm reset and the remaining dipir
   behaviour.
4. Once the OS reaches the shell, launch `launchme` and work through the
   game boot blockers on the way to playable state.

## Reproduce

```sh
make
# 5DO
~/opt/5do/FiveDo.Cli run "GAME.cue" --bios build/oss-3do-bios.bin \
    --frames 1500 --kprint /tmp/kp.txt
# RePlay3DO
replay3do run --bios build/oss-3do-bios.bin --disc GAME.cue --frames 400 --json
```
