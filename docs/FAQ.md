# FAQ

## Is this an official 3DO BIOS?

No. `oss-3do-bios` is an independent, MIT-licensed boot ROM project. It is not
an official manufacturer product.

## Does it include a retail BIOS, Portfolio, or game data?

No. The repository does not include proprietary BIOS/boot ROM code, Portfolio,
or game data.

## Can I use it without a retail BIOS?

Yes. The ROM is built from this source and can be loaded directly by a
compatible emulator.

## Which emulators are supported?

Compatibility evidence currently exists for 5DO (best current evidence), Opera
(opera-libretro, limited verification on an unmodified base core documented in
STATUS), and RePlay3DO (partial, blocking issue remains). Behavior differs by
emulator/core version. See [COMPATIBILITY.md](COMPATIBILITY.md).

## Does it run all games?

No. Compatibility is still in progress. There is no claim of complete
compatibility.

## Does it work on real hardware?

Not verified. Real hardware testing is currently unverified
(`HARDWARE_UNVERIFIED`).

## Does it support homebrew / unsigned discs?

The boot ROM intentionally does not enforce RSA signature checks. Signed discs,
unsigned discs, and homebrew are accepted by design. This is not a secure-boot
feature.

## Is multi-disc support / disc swap / save / load supported?

Multi-disc behavior is partially verified and depends on emulator/core. Order: swap disc first, then perform an emulator-provided reset, then continuation/resume. Seamless disc swapping without a reset is not claimed.

Latest-main-OSS-BIOS (7bf65d6) limited re-verification (this round): 5DO 1.27.0 CLI swap without reset stayed at the disc-change prompt (no continuation). A segmented 5DO process restart with preserved NVRAM showed continuation-like behavior (not an in-session manual reset; 5DO CLI has no in-session reset command). The `mao2009/opera-libretro` fork (PR #21, ff400465) auto-reset on disc change was observed, but continuation after auto-reset was not observed in this run; the same segmented NVRAM restart showed continuation-like behavior in that fork. Upstream `libretro/opera-libretro` (ad9d717) does not contain that auto-reset.

Owner manual practical acceptance is recorded in [CD Boot Compatibility Phase 3](CD_BOOT_COMPAT_PHASE3.md) (CR-CD-36, HUMAN_VERIFIED, historical). Automated evidence remains PARTIALLY_VERIFIED and no exhaustive guarantee is claimed.

The Owner has also manually tested multi-disc disc swapping and reported no issues within the tested scope (procedure, emulator/version, reset involvement, and title count not recorded).

Disc swapping behavior may depend on the emulator. Not verified on RePlay3DO or original hardware. See [COMPATIBILITY.md](COMPATIBILITY.md).

## Where can I download a ROM?

There are no prebuilt release binaries yet. Build from source:

```sh
make
```

## How can I contribute?

See [../CONTRIBUTING.md](../CONTRIBUTING.md).

## How can I support the project?

GitHub Sponsors: https://github.com/sponsors/mao2009
