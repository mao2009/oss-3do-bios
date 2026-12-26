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

## Is disc swap / save / load supported?

Not confirmed end-to-end. A disc-change prompt was reached in tests, but
continuation after swap was not confirmed. NVRAM image persistence across
emulator runs has been observed, but in-game save/load behavior and NVRAM
content were not verified. See [STATUS.md](STATUS.md) and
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
