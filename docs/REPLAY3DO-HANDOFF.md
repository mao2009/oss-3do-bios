# Handoff to the RePlay3DO development session

SPDX-License-Identifier: MIT

This document shares technical observations only.  It changes nothing in
RePlay3DO and contains no RePlay3DO or 3DO proprietary code.

## Fixed BIOS artifact

| Item | Value |
| --- | --- |
| Repository / PR | `mao2009/oss-3do-bios` PR #2 |
| HEAD at handoff | PR #2 head (the commit that added this file) |
| ROM SHA-256 | `e65f24160f8e234b96af93033afe7c77a7c0ca79627556374c01f175e90ec276` |
| ELF SHA-256 | `d6436d77f447e8eca0e683007038961eb9add64a59d170f70bd3c17b4783de77` |
| Build | `make` with ARM GCC 13.2.1 / binutils 2.42 (Ubuntu 24.04) |

The ROM is reproducible with one toolchain, not across toolchains.  A newer
GCC/binutils produces a different but equally valid image.

## MEI READ command contract

Seven command bytes, binary (not BCD) MSF, absolute CD frame with no lead-in
subtraction:

```
10 <minute> <second> <frame> 00 00 <sector count>
```

The sector count is the **last** byte.  Writing it to byte 4 requests 65536
sectors.  Track 1 of a data disc starts at 00:02:00 (block 150).  The driver
currently requests one sector.

## DIPIR / CLIO contract

* Acknowledging media access (`POLL_MEDIA_ACCESS`) can latch DIPIR CURRENT
  for the selected unit.  While CURRENT is set, CLIO aborts FIFO accesses to
  that unit (data abort on the first command byte).
* Clear it with `CSTAT = 0x30` (soft reset | clear DIPIR).  The reset asserts
  the ARM reset input and preserves the interrupted context and DRAM.
* The reset entry resumes from a continuation published at boot cell `0x40`
  when boot cell `0x34` holds `0xB00710AD` and CSTAT has the DIPIR reset
  reason bit `0x40`.  The continuation clears `0x40`, writes `CSTAT = 0x20`,
  and returns with `mov pc, lr` (the CPU is already SVC with IRQ/FIQ masked;
  `xbus_exit()` restores the caller's CPSR).  Restoring CPSR from `SPSR_svc`
  is not assumed: a reset is not an exception entry.
* Re-establish unit selection (`XBUS_SEL = 0`) and FIFO framing after the
  CLIO reset; do not assume the XBUS registers survived it.
* 5DO does not model the DIPIR block, so it never aborts; that is not
  evidence that the latch is harmless.

## XBUS FIFO behaviour

* Status and data FIFOs are independent.  `POLL_RESET` clears both but does
  not stop the drive; there is no completion flag or transfer ID.
* `POLL_DATA_VALID` is level-held after a transfer on 5DO.
* One CPU access consumes one FIFO byte, independent of access width.
* A transfer is complete only after its status reply was consumed.
* The MEI data stream is 2048 bytes of cooked user data (the ISO volume
  label is at offset 40), so there is no sector address header, EDC or ECC
  to verify.  Short data phases cannot be detected while DATA_VALID is
  level-held.

## Exception and stop evidence

With the fixes, no exception is reached during boot.  Before them, the
first abort was a data abort at the first FIFO command write, with the
ABT trap at PC `0x320` and LR `0x03004b24`.

## Opera / 5DO comparison

| Emulator | Core | Result with the fixed BIOS |
| --- | --- | --- |
| Opera (unmodified, `opera-base` `805ac21`, no DIPIR fix) | base | Disc OS boots to eventbroker, game FMV runs (Psychic Detective Disc 1, 4000 frames) |
| 5DO 1.27.0 | - | Disc OS and game boot (regression kept) |

## Game verification

* Psychic Detective (Disc 1): disc OS shell, then in-game FMV on both
  emulators.
* D no Shokutaku (Disc 1): in-game video on 5DO.
* Audio was captured as non-null output in the Opera runs; correctness is
  not verified.  Input, save/load, NVRAM contents and disc swap are not
  verified.

## Unconfirmed specifications

* Real hardware (no hardware test; `HARDWARE_UNVERIFIED`).
* Whether the drive returns cooked or raw sectors for other commands.
* The MEI maximum sector count and the meaning of count 0.
* dipir runtime entry (index 0) ABI: no observed caller.
