use encoding_rs::SHIFT_JIS;
use std::collections::BTreeMap;
use std::env;
use std::fs;
use std::process;

const ROM_SIZE: usize = 1024 * 1024;
const GLYPH_BYTES: usize = 32; // 16x16, 1bpp
const SLOT_COUNT: usize = ROM_SIZE / GLYPH_BYTES; // 32768

fn parse_unifont_hex(path: &str) -> BTreeMap<u32, [u8; GLYPH_BYTES]> {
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
        if hex.len() != GLYPH_BYTES * 2 {
            continue;
        }
        let mut glyph = [0u8; GLYPH_BYTES];
        let mut ok = true;
        for i in 0..GLYPH_BYTES {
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

fn sjis_to_jis_index(high: u8, low: u8) -> Option<usize> {
    // Standard Shift-JIS -> JIS X 0208
    let mut sjis = ((high as u16) << 8) | low as u16;
    if !((0x8140..=0x9FFC).contains(&sjis) || (0xE040..=0xFCFC).contains(&sjis)) {
        return None;
    }
    if sjis >= 0xE000 {
        sjis -= 0x4000;
    }
    let mut row = ((sjis >> 8) as i32 - 0x81) * 2;
    let low = (sjis & 0xFF) as i32;
    let col = if low >= 0x9F {
        row += 1;
        low - 0x9F
    } else if low >= 0x80 {
        low - 0x80 + 63
    } else {
        low - 0x40
    };

    if !(0..=93).contains(&row) || !(0..=93).contains(&col) {
        return None;
    }
    Some((row as usize) * 94 + (col as usize))
}

fn sjis_decode(high: u8, low: u8) -> Option<char> {
    let bytes = [high, low];
    let (s, _, had_errors) = SHIFT_JIS.decode(&bytes);
    if had_errors {
        return None;
    }
    s.chars().next()
}

fn blank_glyph() -> [u8; GLYPH_BYTES] {
    [0u8; GLYPH_BYTES]
}

fn main() {
    let args: Vec<String> = env::args().collect();
    // args: input_hex output_bin
    if args.len() < 3 {
        eprintln!("usage: {} <unifont.hex> <output.bin>", args[0]);
        process::exit(2);
    }
    let font = parse_unifont_hex(&args[1]);
    eprintln!("loaded {} glyphs from font", font.len());

    let mut rom = vec![0u8; ROM_SIZE];
    let mut included = 0usize;
    let mut missing = 0usize;

    // Slot 0..127: ASCII (U+0000..U+007F)
    for code in 0u32..0x80 {
        let slot = code as usize;
        if let Some(g) = font.get(&code) {
            rom[slot * GLYPH_BYTES..(slot + 1) * GLYPH_BYTES].copy_from_slice(g);
            included += 1;
        } else {
            missing += 1;
        }
    }

    // Slot 0x80..0xBF: half-width katakana (Shift-JIS 0xA1..0xDF) -> U+FF61..
    for sjis in 0xA1u8..=0xDF {
        let slot = 0x80usize + (sjis as usize - 0xA1);
        let cp = 0xFF61u32 + (sjis as u32 - 0xA1);
        if let Some(g) = font.get(&cp) {
            rom[slot * GLYPH_BYTES..(slot + 1) * GLYPH_BYTES].copy_from_slice(g);
            included += 1;
        } else {
            missing += 1;
        }
    }

    // Full-width Shift-JIS (JIS X 0208): slot = 0x100 + jis_index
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
            let idx = match sjis_to_jis_index(high, low) {
                Some(i) => i,
                None => continue,
            };
            let slot = 0x100 + idx;
            if slot >= SLOT_COUNT {
                continue;
            }
            let cp = match sjis_decode(high, low) {
                Some(c) => c as u32,
                None => continue,
            };
            if let Some(g) = font.get(&cp) {
                rom[slot * GLYPH_BYTES..(slot + 1) * GLYPH_BYTES].copy_from_slice(g);
                included += 1;
            } else {
                // leave blank but count as missing
                missing += 1;
            }
        }
    }

    // Ensure any leftover slots blank (already zero)
    let _ = blank_glyph();

    fs::write(&args[2], &rom).unwrap_or_else(|e| {
        eprintln!("failed to write rom: {e}");
        process::exit(1);
    });

    // SHA-256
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
    let _ = SLOT_COUNT;
}


#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn jis_index_basic() {
        // Shift-JIS full-width space 0x8140 -> JIS 1-1 => index 0
        assert_eq!(sjis_to_jis_index(0x81, 0x40), Some(0));
    }
    #[test]
    fn rom_size() {
        assert_eq!(ROM_SIZE % GLYPH_BYTES, 0);
    }
}
