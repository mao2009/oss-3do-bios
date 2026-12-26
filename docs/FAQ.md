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

Compatibility is currently best on 5DO. RePlay3DO has partial support with known
issues. See [COMPATIBILITY.md](COMPATIBILITY.md).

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

Disc swap continuation and in-game save/load are not fully verified. See
[STATUS.md](STATUS.md) and [COMPATIBILITY.md](COMPATIBILITY.md).

## Where can I download a ROM?

There are no prebuilt release binaries yet. Build from source:

```sh
make
```

## How can I contribute?

See [../CONTRIBUTING.md](../CONTRIBUTING.md).

## How can I support the project?

GitHub Sponsors: https://github.com/sponsors/mao2009
