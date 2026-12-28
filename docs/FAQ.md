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

Multi-disc game support has been verified on supported emulators, including
disc swapping (Disc 1 to Disc 2, and Disc 2 standalone boot) and continued
operation after an emulator reset. Persistent NVRAM and in-game save/load have
also been verified.

The reset is provided by the emulator, not by the BIOS alone: automatic in
Opera (opera-libretro) on media change, and manual in 5DO after swap. This has
not been verified on RePlay3DO.

Owner manual practical acceptance is recorded in
[CD Boot Compatibility Phase 3](CD_BOOT_COMPAT_PHASE3.md) (CR-CD-36,
HUMAN_VERIFIED). Automated evidence remains PARTIALLY_VERIFIED and no
exhaustive guarantee is claimed. These flows were not re-verified end-to-end on
the current ROM in the latest round.

Disc swapping behavior may depend on the emulator. Seamless disc swapping
without a reset is not claimed or guaranteed. Compatibility with all
multi-disc titles and original hardware has not been established. See
[COMPATIBILITY.md](COMPATIBILITY.md).

## Where can I download a ROM?

There are no prebuilt release binaries yet. Build from source:

```sh
make
```

## How can I contribute?

See [../CONTRIBUTING.md](../CONTRIBUTING.md).

## How can I support the project?

GitHub Sponsors: https://github.com/sponsors/mao2009
