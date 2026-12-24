# Splash logo

The splash reuses the OSS BIOS branding logo from oss-pce-cd-bios so the
OSS BIOS family shares one identity.

## Source asset

| Item | Value |
| --- | --- |
| Original | oss-pce-cd-bios `assets/branding/logo-pce.png` |
| Format | PNG, indexed, 4 bpp, 128x128 |
| SHA-256 | `14f6345580c3603589a77c5c6259b36100404451c6a2b1e4191912824d2fa581` |
| License | MIT (oss-pce-cd-bios `LICENSE`, Copyright (c) 2026 mao2009) |
| Provenance | Owner-provided original branding asset; see that repo's `assets/branding/README.md` |

The image is not modified. Only derived data is generated.

## Conversion

`tools/logo_convert.py` pins the asset SHA-256, decodes the indexed PNG and
emits `src/logo_data.c`:

* 4 colours as `0xRRGGBB` (the PCE palette expanded to 8 bits),
* pixels packed 4 bpp, two per byte, row major (8192 bytes).

Regenerate and verify:

```sh
python3 tools/logo_convert.py          # write src/logo_data.c
python3 tools/logo_convert.py --check   # fail if stale
```

## 3DO representation

The 3DO framebuffer is 320x240 at 16 bpp in paired-line order. The logo is
centred at `(96, 56)` and drawn with 32-bit word stores only (the ARM60 has
no halfword transfers). Each logo colour `k` is mapped to CLUT index `k+1`;
the 16-bit pixel is the composite index `(i << 10) | (i << 5) | i`, which
selects the same palette entry for the red, green and blue CLUT banks.
Index 0 is the black background. The 32-entry CLUT and the VDL entry that
displays 240 bitmap lines are programmed before video DMA is enabled.

## Verification

| Emulator | Result |
| --- | --- |
| 5DO | Logo displayed centred, correct colours and aspect ratio |
| RePlay3DO | Logo drawn, but the emulator's partial VDL/bitmap model renders it offset and scaled; attributed to that emulator, not the data |

No real hardware verification (`HARDWARE_UNVERIFIED`).
