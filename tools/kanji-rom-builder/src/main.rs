use encoding_rs::SHIFT_JIS;
use std::collections::BTreeMap;
use std::env;
use std::fs;
use std::process;

const ROM_SIZE: usize = 1024 * 1024;
const HALF_GLYPH_BYTES: usize = 64; // 8x16, 4bpp
const FULL_GLYPH_BYTES: usize = 128; // 16x16, 4bpp
const HALF_COUNT: usize = 159;
const FULL_COUNT: usize = 7148;
const HALF_START: usize = 0x108;
const FULL_START: usize = 0x28C8;
const CHUNK_START: usize = 0x84;
const CHUNK_SIZE: u32 = 0x000E1E44;

fn parse_unifont_hex(path: &str) -> BTreeMap<u32, Vec<u8>> {
    let text = fs::read_to_string(path).unwrap_or_else(|e| {
        eprintln!("failed to read font hex: {e}");
        process::exit(1);
    });
    let mut map = BTreeMap::new();
    for line in text.lines() {
        let line = line.trim();
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        let mut parts = line.splitn(2, ':');
        let code = match parts.next() {
            Some(s) => u32::from_str_radix(s.trim(), 16).ok(),
            None => None,
        };
        let hex = match parts.next() {
            Some(s) => s.trim(),
            None => continue,
        };
        let cp = match code {
            Some(c) => c,
            None => continue,
        };
        if hex.len() != 32 && hex.len() != 64 {
            continue;
        }
        if !hex.is_ascii() {
            // Slicing by byte pairs below would panic on a multibyte char.
            continue;
        }
        let nbytes = hex.len() / 2;
        let mut glyph = vec![0u8; nbytes];
        let mut ok = true;
        for i in 0..nbytes {
            match u8::from_str_radix(&hex[i * 2..i * 2 + 2], 16) {
                Ok(v) => glyph[i] = v,
                Err(_) => {
                    ok = false;
                    break;
                }
            }
        }
        if ok {
            map.insert(cp, glyph);
        }
    }
    map
}

fn onebpp_to_4bpp(glyph: &[u8], width: usize) -> Vec<u8> {
    let bytes_per_row_in = width / 8;
    let bytes_per_row_out = width / 2;
    let mut out = vec![0u8; 16 * bytes_per_row_out];
    for row in 0..16usize {
        for x in 0..width {
            let bit = (glyph[row * bytes_per_row_in + x / 8] >> (7 - (x % 8))) & 1;
            let nibble: u8 = if bit == 1 { 0xF } else { 0 };
            let idx = row * bytes_per_row_out + x / 2;
            if x % 2 == 0 {
                out[idx] = nibble << 4;
            } else {
                out[idx] |= nibble;
            }
        }
    }
    out
}

fn sjis_full_index(high: u8, low: u8) -> Option<usize> {
    let c = ((high as u16) << 8) | low as u16;
    if !((0x81..=0x9F).contains(&high) || (0xE0..=0xFC).contains(&high)) {
        return None;
    }
    if !((0x40..=0x7E).contains(&low) || (0x80..=0xFC).contains(&low)) {
        return None;
    }
    let level2 = (0x989F..=0xEAFC).contains(&c);
    let i = if !level2 {
        if (0x8140..=0x84FC).contains(&c) {
            if low <= 0x7E {
                (high as usize - 0x81) * 188 + (low as usize - 0x40)
            } else {
                (high as usize - 0x81) * 188 + (low as usize - 0x41)
            }
        } else if (0x889F..=0x88FC).contains(&c) {
            c as usize - 34223
        } else if (0x8940..=0x987E).contains(&c) {
            if low <= 0x7E {
                (high as usize - 0x89) * 188 + (low as usize) + 782
            } else {
                (high as usize - 0x89) * 188 + (low as usize) + 781
            }
        } else {
            return None;
        }
    } else {
        if (0x989F..=0x98FC).contains(&c) {
            3760usize + (low as usize) - 159
        } else if (0x9940..=0x9FFC).contains(&c) {
            if low <= 0x7E {
                (high as usize - 0x99) * 188 + (low as usize) + 3790
            } else {
                (high as usize - 0x99) * 188 + (low as usize) + 3789
            }
        } else if (0xE040..=0xEAFC).contains(&c) {
            if low <= 0x7E {
                (high as usize - 0xE0) * 188 + (low as usize) + 5106
            } else {
                (high as usize - 0xE0) * 188 + (low as usize) + 5105
            }
        } else {
            return None;
        }
    };
    if i >= FULL_COUNT {
        None
    } else {
        Some(i)
    }
}

fn half_glyph_to_4bpp(glyph: &[u8]) -> Option<Vec<u8>> {
    // A 16-byte source is 8x16x1bpp; a 32-byte source is 16-wide and
    // slicing its first 16 bytes with width 8 would mis-slice rows.
    if glyph.len() != 16 {
        return None;
    }
    Some(onebpp_to_4bpp(glyph, 8))
}

fn full_glyph_to_4bpp(glyph: &[u8]) -> Option<Vec<u8>> {
    if glyph.len() != 32 {
        return None;
    }
    Some(onebpp_to_4bpp(glyph, 16))
}

fn halfwidth_katakana_slot(code: u8) -> Option<usize> {
    // JFNT half-width physical layout (Owner-conveyed functional spec,
    // Round 8): the half-width region covers codes 0xA0..=0xDF at slots
    // 95..=158, i.e. slot = 95 + (code - 0xA0). A physical slot existing
    // does not imply a valid glyph: code 0xA0 has a slot (95) but no
    // Unicode source glyph, so that slot always stays blank.
    match code {
        0xA0..=0xDF => Some(95usize + (code as usize - 0xA0)),
        _ => None,
    }
}

fn halfwidth_katakana_codepoint(code: u8) -> Option<u32> {
    // Standard SJIS half-width katakana glyph sources:
    // 0xA1..=0xDF -> U+FF61..=U+FF9F. 0xA0 has no valid source glyph.
    match code {
        0xA1..=0xDF => Some(0xFF61u32 + (code as u32 - 0xA1)),
        _ => None,
    }
}

fn sjis_decode(high: u8, low: u8) -> Option<char> {
    let bytes = [high, low];
    let (s, _, had_errors) = SHIFT_JIS.decode(&bytes);
    if had_errors {
        return None;
    }
    s.chars().next()
}

fn write_u32_be(rom: &mut [u8], off: usize, val: u32) {
    rom[off..off + 4].copy_from_slice(&val.to_be_bytes());
}

fn main() {
    let args: Vec<String> = env::args().collect();
    if args.len() < 3 {
        eprintln!("usage: {} <unifont.hex> <output.bin>", args[0]);
        process::exit(2);
    }
    let font = parse_unifont_hex(&args[1]);
    eprintln!("loaded {} glyphs from font", font.len());

    let mut rom = vec![0u8; ROM_SIZE];

    // JFNT chunk header at 0x84
    let magic = b"JFNT";
    rom[CHUNK_START..CHUNK_START + 4].copy_from_slice(magic);
    write_u32_be(&mut rom, CHUNK_START + 4, CHUNK_SIZE);

    let fields: [(usize, u32); 18] = [
        (0, 16),      // fontCharWidth
        (1, 16),      // fontCharHeight
        (2, 4),       // bitsPerPixel
        (3, 4),       // grayScaleBit
        (4, 0),       // cornerWeightBit
        (5, 0x20),    // hmincode
        (6, 0xDF),    // hmaxcode
        (7, 0x8140),  // zmincode
        (8, 0xEAFC),  // zmaxcode
        (9, 159),     // hcharNum
        (10, 7148),   // zcharNum
        (11, 0x84),   // offsetHbitmap
        (12, 0x2844), // offsetZbitmap
        (13, 0),      // offsetHcodetbl
        (14, 0),      // offsetZcodetbl
        (15, 0),      // offsetHwidthtbl
        (16, 0),      // offsetZwidthtbl
        (17, 0),      // compression
    ];
    for (i, (_idx, val)) in fields.iter().enumerate() {
        write_u32_be(&mut rom, CHUNK_START + 8 + i * 4, *val);
    }

    let mut included = 0usize;
    let mut missing = 0usize;

    // Half-width: ASCII 0x20..0x7E -> index 0..94
    for code in 0x20u32..=0x7E {
        let idx = (code - 0x20) as usize;
        let cp = code;
        if let Some(g) = font.get(&cp) {
            match half_glyph_to_4bpp(g) {
                Some(conv) => {
                    let off = HALF_START + idx * HALF_GLYPH_BYTES;
                    rom[off..off + HALF_GLYPH_BYTES].copy_from_slice(&conv);
                    included += 1;
                }
                None => missing += 1,
            }
        } else {
            missing += 1;
        }
    }
    // Half-width katakana codes 0xA0..0xDF -> physical slots 95..158.
    // Slot 95 (code 0xA0) has no Unicode source glyph and stays blank.
    for code in 0xA0u8..=0xDF {
        let idx = halfwidth_katakana_slot(code).unwrap();
        let cp = match halfwidth_katakana_codepoint(code) {
            Some(cp) => cp,
            None => {
                missing += 1;
                continue;
            }
        };
        if let Some(g) = font.get(&cp) {
            match half_glyph_to_4bpp(g) {
                Some(conv) => {
                    let off = HALF_START + idx * HALF_GLYPH_BYTES;
                    rom[off..off + HALF_GLYPH_BYTES].copy_from_slice(&conv);
                    included += 1;
                }
                None => missing += 1,
            }
        } else {
            missing += 1;
        }
    }

    // Full-width Shift-JIS
    for high in 0x81u8..=0xFC {
        if !((0x81..=0x9F).contains(&high) || (0xE0..=0xFC).contains(&high)) {
            continue;
        }
        for low in 0x40u8..=0xFC {
            if low == 0x7F {
                continue;
            }
            if !((0x40..=0x7E).contains(&low) || (0x80..=0xFC).contains(&low)) {
                continue;
            }
            let idx = match sjis_full_index(high, low) {
                Some(i) => i,
                None => continue,
            };
            if idx >= FULL_COUNT {
                continue;
            }
            let cp = match sjis_decode(high, low) {
                Some(c) => c as u32,
                None => continue,
            };
            if let Some(g) = font.get(&cp) {
                match full_glyph_to_4bpp(g) {
                    Some(conv) => {
                        let off = FULL_START + idx * FULL_GLYPH_BYTES;
                        rom[off..off + FULL_GLYPH_BYTES].copy_from_slice(&conv);
                        included += 1;
                    }
                    None => missing += 1,
                }
            } else {
                missing += 1;
            }
        }
    }

    // Copyright string
    let copyright = b"Kanji ROM generated from Unifont (SIL OFL 1.1)";
    let cstart = 0xE1EC8usize;
    if cstart + copyright.len() <= ROM_SIZE {
        rom[cstart..cstart + copyright.len()].copy_from_slice(copyright);
    }

    fs::write(&args[2], &rom).unwrap_or_else(|e| {
        eprintln!("failed to write rom: {e}");
        process::exit(1);
    });

    // SHA-256 via sha256sum
    use std::process::Command;
    let sha = Command::new("sha256sum")
        .arg(&args[2])
        .output()
        .ok()
        .and_then(|o| String::from_utf8(o.stdout).ok())
        .unwrap_or_default();
    println!("wrote {} bytes to {}", rom.len(), args[2]);
    println!("included glyphs: {}", included);
    println!("missing glyphs: {}", missing);
    println!("sha256: {}", sha.trim());

    let _ = (HALF_COUNT, FULL_COUNT);
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn jis_index_basic() {
        assert_eq!(sjis_full_index(0x81, 0x40), Some(0));
    }
    #[test]
    fn rom_size() {
        assert_eq!(ROM_SIZE % HALF_GLYPH_BYTES, 0);
        assert_eq!(ROM_SIZE % FULL_GLYPH_BYTES, 0);
    }
    #[test]
    fn half_index_count() {
        // ensure 159 half slots
        assert_eq!(HALF_COUNT, 95 + 64);
    }
    #[test]
    fn halfwidth_katakana_mapping() {
        // Physical JFNT slots: 95 + (code - 0xA0), covering 0xA0..=0xDF.
        assert_eq!(halfwidth_katakana_slot(0xA0), Some(95));
        assert_eq!(halfwidth_katakana_slot(0xA1), Some(96));
        assert_eq!(halfwidth_katakana_slot(0xDF), Some(158));
        assert_eq!(halfwidth_katakana_slot(0xE0), None);
        assert_eq!(halfwidth_katakana_slot(0x9F), None);
        // The final slot is the last half-width slot, still in bounds.
        assert!(158 < HALF_COUNT);
        // Glyph sources: 0xA0 has a physical slot but no valid glyph.
        assert_eq!(halfwidth_katakana_codepoint(0xA0), None);
        assert_eq!(halfwidth_katakana_codepoint(0xA1), Some(0xFF61));
        assert_eq!(halfwidth_katakana_codepoint(0xDF), Some(0xFF9F));
        assert_eq!(halfwidth_katakana_codepoint(0xE0), None);
        // ASCII boundaries: 0x20 -> slot 0 (valid, not a sentinel), 0x7E -> 94.
        assert_eq!(0x20u32 - 0x20, 0);
        assert_eq!((0x7Eu32 - 0x20) as usize, 94);
    }
    #[test]
    fn nonascii_hex_rejected_without_panic() {
        // Byte length 32 but containing a multibyte char: must be skipped,
        // not panic on byte-pair slicing (Round 7 review finding).
        let glyph = format!("a\u{e9}{}", "b".repeat(29));
        assert_eq!(glyph.len(), 32);
        let mut path = std::env::temp_dir();
        path.push("kanji-builder-nonascii-test.hex");
        std::fs::write(&path, format!("0041:{glyph}\n")).unwrap();
        let map = parse_unifont_hex(path.to_str().unwrap());
        let _ = std::fs::remove_file(&path);
        assert!(map.is_empty());
    }
    #[test]
    fn glyph_length_exactness() {
        assert!(half_glyph_to_4bpp(&vec![0u8; 16]).is_some());
        assert!(half_glyph_to_4bpp(&vec![0u8; 32]).is_none());
        assert!(full_glyph_to_4bpp(&vec![0u8; 32]).is_some());
        assert!(full_glyph_to_4bpp(&vec![0u8; 16]).is_none());
    }
    #[test]
    fn chunk_layout() {
        // Offsets are chunk-relative: CHUNK_START + offsetH/Zbitmap
        // lands exactly on the bitmap starts.
        assert_eq!(CHUNK_START + 0x84, HALF_START);
        assert_eq!(CHUNK_START + 0x2844, FULL_START);
        assert_eq!(HALF_START + HALF_COUNT * HALF_GLYPH_BYTES, FULL_START);
        let full_end = FULL_START + FULL_COUNT * FULL_GLYPH_BYTES;
        assert_eq!(full_end - CHUNK_START, CHUNK_SIZE as usize);
        // Copyright follows the chunk; it is outside [start, start+size).
        assert_eq!(CHUNK_START + CHUNK_SIZE as usize, 0xE1EC8);
        assert!(full_end <= ROM_SIZE);
    }
    #[test]
    fn conversion_size() {
        let g = vec![0u8; 16];
        let c = onebpp_to_4bpp(&g, 8);
        assert_eq!(c.len(), 64);
        let g2 = vec![0u8; 32];
        let c2 = onebpp_to_4bpp(&g2, 16);
        assert_eq!(c2.len(), 128);
    }
}
