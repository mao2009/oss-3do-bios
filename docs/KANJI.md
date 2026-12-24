# Kanji ROM (ROM2) compatibility notes

This project treats the 3DO Kanji ROM (ROM2) as an external, optional asset.

- ROM size: 1 MiB (1,048,576 bytes).
- Address base: 0x03000000 normally; 0x03800000 on ANVIL.
- Access: selected via CLIO ADBIO OTHERROM/ROM2SEL; 32-bit words, big-endian on hardware.
- Encoding: Shift-JIS (JIS X 0208) for full-width characters.
- Glyph size: half-width 8x16 and full-width 16x16, 4bpp, 64/128 bytes per glyph, row-major, MSB-first nibbles.
- Internal format: JFNT chunk at ROM offset 0x84; header 132 bytes.

The `kanji-rom-builder` tool generates a compatible ROM from a Unifont
`.hex` file. The generated ROM is experimental and derived from Unifont
(SIL OFL 1.1), so it is not MIT-licensed.
