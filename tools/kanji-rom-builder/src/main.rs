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
const CHUNK_SIZE: u32 = 0x000E1E7F;
const COPYRIGHT_OFFSET: usize = 0xE1E44;

const UNIFONT_COPYRIGHT: &[u8] = b"Kanji ROM generated from Unifont (SIL OFL 1.1)";
const SHINONOME_COPYRIGHT: &[u8] = b"Kanji ROM generated from Shinonome 16 (Public Domain)";

/// Provenance of the generated ROM, selected explicitly via `--source`.
/// There is no auto-detection from the input contents.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
enum Source {
    #[default]
    Unifont,
    Shinonome,
}

impl Source {
    fn from_name(name: &str) -> Option<Source> {
        match name {
            "unifont" => Some(Source::Unifont),
            "shinonome" => Some(Source::Shinonome),
            _ => None,
        }
    }

    fn name(self) -> &'static str {
        match self {
            Source::Unifont => "unifont",
            Source::Shinonome => "shinonome",
        }
    }

    fn copyright(self) -> &'static [u8] {
        match self {
            Source::Unifont => UNIFONT_COPYRIGHT,
            Source::Shinonome => SHINONOME_COPYRIGHT,
        }
    }
}

/// `None` (no flag) selects the default Unifont provenance, preserving
/// the historical output bytes.
fn select_source(name: Option<&str>) -> Option<Source> {
    match name {
        None => Some(Source::default()),
        Some(name) => Source::from_name(name),
    }
}

/// The copyright string must leave room for its NUL terminator inside
/// the fixed-size chunk: `COPYRIGHT_OFFSET + len <= CHUNK_SIZE - 1`.
fn validate_copyright(copyright: &[u8]) -> Result<(), &'static str> {
    if COPYRIGHT_OFFSET + copyright.len() < CHUNK_SIZE as usize {
        Ok(())
    } else {
        Err("copyright string does not fit in chunk")
    }
}

/// Parse full argv (including program name at index 0).
///
/// Returns `(input, output, source)`. On any usage error (wrong
/// positional count, unknown flag, unknown/missing `--source` value)
/// returns `Err(2)`. `--source` may appear before, between, or after
/// the two positionals, in `--source <name>` or `--source=<name>` form.
fn parse_args(args: &[String]) -> Result<(String, String, Source), i32> {
    let mut positionals: Vec<String> = Vec::new();
    let mut requested: Option<&str> = None;
    let mut iter = args.iter().skip(1).peekable();
    while let Some(arg) = iter.next() {
        if arg == "--source" {
            if requested.is_some() {
                return Err(2);
            }
            let value = iter.next().ok_or(2)?;
            requested = Some(value.as_str());
        } else if let Some(value) = arg.strip_prefix("--source=") {
            if value.is_empty() || requested.is_some() {
                return Err(2);
            }
            requested = Some(value);
        } else if arg.starts_with('-') && arg.len() > 1 {
            return Err(2);
        } else {
            positionals.push(arg.clone());
        }
    }
    let source = select_source(requested).ok_or(2)?;
    if positionals.len() != 2 {
        return Err(2);
    }
    Ok((positionals[0].clone(), positionals[1].clone(), source))
}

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

/// Slots per JIS X 0208 ku row: ten runs 1..=94 within each row.
const SLOTS_PER_KU: usize = 94;
/// Included ku rows before the gap are ku 1..=8, so the second
/// included range (ku 16..) starts at block 8.
const FIRST_INCLUDED_ROWS: usize = 8;

fn sjis_full_index(high: u8, low: u8) -> Option<usize> {
    // Validate the lead byte and compute the first (odd) ku of its
    // pair. Each lead encodes two consecutive ku rows: leads
    // 0x81..=0x9F start at ku 1, 3, 5, ... and leads 0xE0..=0xFC
    // start at ku 63, 65, 67, ... .
    let first_ku: usize = match high {
        0x81..=0x9F => 1 + 2 * (high - 0x81) as usize,
        0xE0..=0xFC => 63 + 2 * (high - 0xE0) as usize,
        _ => return None,
    };

    // Validate the trail byte and select ten plus the odd/even ku.
    // 0x40..=0x7E -> odd ku, ten = low - 0x3F (1..=63)
    // 0x80..=0x9E -> odd ku, ten = low - 0x40 (64..=94)
    // 0x9F..=0xFC -> even ku, ten = low - 0x9E (1..=94)
    // 0x7F and all other trail bytes are invalid.
    let (ku, ten): (usize, usize) = match low {
        0x40..=0x7E => (first_ku, (low - 0x3F) as usize),
        0x80..=0x9E => (first_ku, (low - 0x40) as usize),
        0x9F..=0xFC => (first_ku + 1, (low - 0x9E) as usize),
        _ => return None,
    };

    // Ku 47 ten 64..=94 have no valid code in this layout; their
    // physical slots exist in the numbering below but stay blank.
    if ku == 47 && (64..=94).contains(&ten) {
        return None;
    }

    // Physical slots are ordered by ku, then ten, 94 per ku, but
    // only ku 1..=8 and 16..=84 have slots; ku 9..=15 and ku above
    // 84 have none. The block index therefore counts included rows
    // only: the second range starts at block 8, the row count of
    // the first range.
    let block: usize = match ku {
        1..=8 => ku - 1,
        16..=84 => FIRST_INCLUDED_ROWS + (ku - 16),
        _ => return None,
    };

    // Slot index, capped at the physical slot count (FULL_COUNT).
    // Ku 84 starts at block 76 (slot 7144), so only ten 1..=4 fit.
    let slot = block * SLOTS_PER_KU + (ten - 1);
    if slot >= FULL_COUNT {
        return None;
    }
    Some(slot)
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

fn write_jfnt_header(rom: &mut [u8]) {
    // JFNT chunk header at 0x84. Field offsets/values follow the
    // experimental compatibility layout used by this generator
    // (chunk-relative, big-endian u32 words); this layout is not an
    // Owner-approved specification. chunk_size covers header +
    // bitmaps + copyright string + terminator, and offsetCopyright
    // points at the copyright string inside the chunk.
    let magic = b"JFNT";
    rom[CHUNK_START..CHUNK_START + 4].copy_from_slice(magic);
    let fields: [(usize, u32); 28] = [
        (0x04, CHUNK_SIZE),              // chunk_size
        (0x08, 0),                       // version
        (0x0C, 132),                     // headerLength
        (0x10, 0),                       // fontType
        (0x14, 1),                       // fontSubType
        (0x18, 0),                       // fontFlags
        (0x1C, 16),                      // fontCharWidth
        (0x20, 16),                      // fontCharHeight
        (0x24, 4),                       // bitsPerPixel
        (0x28, 4),                       // grayScaleBit
        (0x2C, 0),                       // cornerWeightBit
        (0x30, 0x20),                    // hmincode
        (0x34, 0xDF),                    // hmaxcode
        (0x38, 0x8140),                  // zmincode
        (0x3C, 0xEAFC),                  // zmaxcode
        (0x40, 159),                     // hcharNum
        (0x44, 7148),                    // zcharNum
        (0x48, 0),                       // offsetHcodetbl
        (0x4C, 0),                       // offsetZcodetbl
        (0x50, 0),                       // offsetHwidthtbl
        (0x54, 0),                       // offsetZwidthtbl
        (0x58, 0x84),                    // offsetHbitmap (chunk-relative)
        (0x5C, 0x2844),                  // offsetZbitmap (chunk-relative)
        (0x60, COPYRIGHT_OFFSET as u32), // offsetCopyright (chunk-relative)
        (0x64, 0),                       // offsetTypeFaceName
        (0x68, 0x07C90C0A),              // revision (provisional value; semantics unconfirmed)
        (0x6C, 0),                       // compression
        (0x70, 0),                       // charCode
    ];
    for (off, val) in fields {
        write_u32_be(rom, CHUNK_START + off, val);
    }
}

fn write_u32_be(rom: &mut [u8], off: usize, val: u32) {
    rom[off..off + 4].copy_from_slice(&val.to_be_bytes());
}

/// Reject input from which no glyph could be parsed at all.
fn reject_empty_font(parsed: usize) -> Result<(), &'static str> {
    if parsed == 0 {
        Err("no valid glyphs parsed from input font")
    } else {
        Ok(())
    }
}

/// Reject input whose parsed glyphs could not be stored in the ROM
/// at all (e.g. only unusable codepoints or wrong glyph sizes).
/// Partial fonts with at least one stored glyph remain accepted.
fn reject_no_stored_glyphs(included: usize) -> Result<(), &'static str> {
    if included == 0 {
        Err("no glyphs could be stored from input font")
    } else {
        Ok(())
    }
}

fn main() {
    let args: Vec<String> = env::args().collect();
    let (input_path, output_path, source) = match parse_args(&args) {
        Ok(parsed) => parsed,
        Err(code) => {
            let prog = args
                .first()
                .map(String::as_str)
                .unwrap_or("kanji-rom-builder");
            eprintln!(
                "usage: {} <unifont.hex> <output.bin> [--source unifont|shinonome]",
                prog
            );
            process::exit(code);
        }
    };
    let copyright = source.copyright();
    if let Err(e) = validate_copyright(copyright) {
        eprintln!("error: {e}");
        process::exit(1);
    }
    let font = parse_unifont_hex(&input_path);
    if let Err(e) = reject_empty_font(font.len()) {
        eprintln!("error: {e}");
        process::exit(1);
    }
    eprintln!("loaded {} glyphs from font", font.len());

    let mut rom = vec![0u8; ROM_SIZE];
    write_jfnt_header(&mut rom);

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

    if let Err(e) = reject_no_stored_glyphs(included) {
        eprintln!("error: {e}");
        process::exit(1);
    }

    // Copyright string (guard already checked before any output).
    let cstart = CHUNK_START + COPYRIGHT_OFFSET;
    if cstart + copyright.len() <= ROM_SIZE {
        rom[cstart..cstart + copyright.len()].copy_from_slice(copyright);
        // ROM is zero-initialised; write the terminator explicitly.
        rom[cstart + copyright.len()] = 0;
    }

    fs::write(&output_path, &rom).unwrap_or_else(|e| {
        eprintln!("failed to write rom: {e}");
        process::exit(1);
    });

    // SHA-256 via sha256sum
    use std::process::Command;
    let sha = Command::new("sha256sum")
        .arg(&output_path)
        .output()
        .ok()
        .and_then(|o| String::from_utf8(o.stdout).ok())
        .unwrap_or_default();
    println!("wrote {} bytes to {}", rom.len(), output_path);
    println!("source: {}", source.name());
    println!("copyright: {} bytes", copyright.len());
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
    fn full_index_ku_ten_boundaries() {
        // Ku/ten conversion edges: ku 1 ten 63/64/94, ku 2 ten 1/94.
        assert_eq!(sjis_full_index(0x81, 0x7E), Some(62));
        assert_eq!(sjis_full_index(0x81, 0x80), Some(63));
        assert_eq!(sjis_full_index(0x81, 0x9E), Some(93));
        assert_eq!(sjis_full_index(0x81, 0x9F), Some(94));
        assert_eq!(sjis_full_index(0x81, 0xFC), Some(187));
        // Block gap: ku 8 ends at slot 751, ku 16 starts at 752,
        // and ku 9..=15 have no slots.
        assert_eq!(sjis_full_index(0x84, 0xFC), Some(751));
        assert_eq!(sjis_full_index(0x88, 0x9F), Some(752));
        assert_eq!(sjis_full_index(0x85, 0x40), None);
        assert_eq!(sjis_full_index(0x88, 0x40), None);
        assert_eq!(sjis_full_index(0x87, 0x9F), None);
    }
    #[test]
    fn full_index_exclusions_and_limits() {
        // Ku 47 ten 64..=94 excluded; ku 48 follows at slot 3760.
        assert_eq!(sjis_full_index(0x98, 0x7E), Some(3728));
        assert_eq!(sjis_full_index(0x98, 0x80), None);
        assert_eq!(sjis_full_index(0x98, 0x9E), None);
        assert_eq!(sjis_full_index(0x98, 0x9F), Some(3760));
        // Physical limit 7148: ku 84 ten 1..=4 fit, ten 5 does not.
        assert_eq!(sjis_full_index(0xEA, 0x9F), Some(7144));
        assert_eq!(sjis_full_index(0xEA, 0xA2), Some(7147));
        assert_eq!(sjis_full_index(0xEA, 0xA3), None);
        assert_eq!(sjis_full_index(0xEA, 0xFC), None);
        // Ku above 84 have no slots.
        assert_eq!(sjis_full_index(0xEB, 0x40), None);
        assert_eq!(sjis_full_index(0xEB, 0x9F), None);
    }
    #[test]
    fn full_index_invalid_bytes() {
        assert_eq!(sjis_full_index(0x80, 0x40), None);
        assert_eq!(sjis_full_index(0xA0, 0x40), None);
        assert_eq!(sjis_full_index(0xFD, 0x40), None);
        assert_eq!(sjis_full_index(0x81, 0x3F), None);
        assert_eq!(sjis_full_index(0x81, 0x7F), None);
        assert_eq!(sjis_full_index(0x81, 0xFD), None);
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
    fn empty_input_rejected() {
        let mut path = std::env::temp_dir();
        path.push("kanji-builder-empty-test.hex");
        std::fs::write(&path, "").unwrap();
        let map = parse_unifont_hex(path.to_str().unwrap());
        let _ = std::fs::remove_file(&path);
        assert!(map.is_empty());
        assert!(reject_empty_font(map.len()).is_err());
    }
    #[test]
    fn all_invalid_input_rejected() {
        let mut path = std::env::temp_dir();
        path.push("kanji-builder-allinvalid-test.hex");
        std::fs::write(&path, "# comment\nnot-a-glyph\nZZZZ:00\n0041:xyz\n").unwrap();
        let map = parse_unifont_hex(path.to_str().unwrap());
        let _ = std::fs::remove_file(&path);
        assert!(map.is_empty());
        assert!(reject_empty_font(map.len()).is_err());
    }
    #[test]
    fn no_storable_glyph_rejected() {
        assert!(reject_no_stored_glyphs(0).is_err());
        assert!(reject_no_stored_glyphs(1).is_ok());
        // A parsed glyph of the wrong size for its slot is not storable.
        let mut path = std::env::temp_dir();
        path.push("kanji-builder-wrongsize-test.hex");
        std::fs::write(&path, format!("0041:{}\n", "00".repeat(32))).unwrap();
        let map = parse_unifont_hex(path.to_str().unwrap());
        let _ = std::fs::remove_file(&path);
        assert_eq!(map.len(), 1);
        assert!(reject_empty_font(map.len()).is_ok());
        assert!(half_glyph_to_4bpp(&map[&0x41]).is_none());
    }
    #[test]
    fn partial_font_accepted() {
        // Invalid lines are skipped; one storable glyph is enough.
        let mut path = std::env::temp_dir();
        path.push("kanji-builder-partial-test.hex");
        std::fs::write(&path, format!("garbage\n0041:{}\n", "00".repeat(16))).unwrap();
        let map = parse_unifont_hex(path.to_str().unwrap());
        let _ = std::fs::remove_file(&path);
        assert_eq!(map.len(), 1);
        assert!(reject_empty_font(map.len()).is_ok());
        assert!(half_glyph_to_4bpp(&map[&0x41]).is_some());
        assert!(reject_no_stored_glyphs(1).is_ok());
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
        // Bitmaps end exactly where the copyright string begins.
        assert_eq!(full_end - CHUNK_START, COPYRIGHT_OFFSET);
        assert_eq!(CHUNK_START + COPYRIGHT_OFFSET, 0xE1EC8);
        // In this layout, chunk_size additionally covers the copyright string and its
        // terminator, so the copyright lies inside the chunk.
        assert_eq!(CHUNK_SIZE, 0xE1E7F);
        assert!(CHUNK_START + CHUNK_SIZE as usize > 0xE1EC8);
        assert!(CHUNK_START + CHUNK_SIZE as usize <= ROM_SIZE);
        assert!(full_end <= ROM_SIZE);
    }
    #[test]
    fn jfnt_header_matches_layout_offsets() {
        // Expected offsets/values are literals of the experimental
        // compatibility layout, written out here independently of the
        // generator's own constants.
        fn u32be(rom: &[u8], off: usize) -> u32 {
            u32::from_be_bytes([rom[off], rom[off + 1], rom[off + 2], rom[off + 3]])
        }
        let mut rom = vec![0u8; ROM_SIZE];
        write_jfnt_header(&mut rom);
        let base = 0x84;
        assert_eq!(&rom[base..base + 4], b"JFNT");
        let expect: [(usize, u32); 25] = [
            (0x04, 0xE1E7F),    // chunk_size
            (0x08, 0),          // version
            (0x0C, 132),        // headerLength
            (0x10, 0),          // fontType
            (0x14, 1),          // fontSubType
            (0x18, 0),          // fontFlags
            (0x1C, 16),         // fontCharWidth
            (0x20, 16),         // fontCharHeight
            (0x24, 4),          // bitsPerPixel
            (0x28, 4),          // grayScaleBit
            (0x2C, 0),          // cornerWeightBit
            (0x30, 0x20),       // hmincode
            (0x34, 0xDF),       // hmaxcode
            (0x38, 0x8140),     // zmincode
            (0x3C, 0xEAFC),     // zmaxcode
            (0x40, 159),        // hcharNum
            (0x44, 7148),       // zcharNum
            (0x58, 0x84),       // offsetHbitmap (chunk-relative)
            (0x5C, 0x2844),     // offsetZbitmap (chunk-relative)
            (0x60, 0xE1E44),    // offsetCopyright (chunk-relative)
            (0x64, 0),          // offsetTypeFaceName
            (0x68, 0x07C90C0A), // revision (provisional value; semantics unconfirmed)
            (0x6C, 0),          // compression
            (0x70, 0),          // charCode
            (0x48, 0),          // offsetHcodetbl (sampled zero fields)
        ];
        for (off, val) in expect {
            assert_eq!(u32be(&rom, base + off), val, "header field at +{off:#x}");
        }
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
    #[test]
    fn unifont_copyright_exact_bytes() {
        assert_eq!(
            Source::Unifont.copyright(),
            b"Kanji ROM generated from Unifont (SIL OFL 1.1)"
        );
        assert_eq!(UNIFONT_COPYRIGHT.len(), 46);
    }
    #[test]
    fn shinonome_copyright_exact_bytes() {
        assert_eq!(
            Source::Shinonome.copyright(),
            b"Kanji ROM generated from Shinonome 16 (Public Domain)"
        );
        assert_eq!(SHINONOME_COPYRIGHT.len(), 53);
    }
    #[test]
    fn copyright_strings_fit_chunk_with_terminator() {
        // Available bytes from copyright start to chunk end, incl. NUL.
        assert_eq!(CHUNK_SIZE as usize - COPYRIGHT_OFFSET, 59);
        for copyright in [UNIFONT_COPYRIGHT, SHINONOME_COPYRIGHT] {
            assert!(
                COPYRIGHT_OFFSET + copyright.len() < CHUNK_SIZE as usize,
                "copyright must fit with terminator"
            );
            assert!(copyright.len() < CHUNK_SIZE as usize - COPYRIGHT_OFFSET);
            assert!(validate_copyright(copyright).is_ok());
        }
        // Guard boundary: 58 bytes fit (leaving room for NUL), 59 do not.
        assert!(validate_copyright(&[0u8; 58]).is_ok());
        assert!(validate_copyright(&[0u8; 59]).is_err());
    }
    #[test]
    fn source_selector() {
        assert_eq!(select_source(None), Some(Source::Unifont));
        assert_eq!(select_source(Some("unifont")), Some(Source::Unifont));
        assert_eq!(select_source(Some("shinonome")), Some(Source::Shinonome));
        assert_eq!(Source::from_name("unifont"), Some(Source::Unifont));
        assert_eq!(Source::from_name("shinonome"), Some(Source::Shinonome));
        assert_eq!(select_source(Some("bogus")), None);
        assert_eq!(Source::from_name(""), None);
        assert_eq!(Source::from_name("Shinonome"), None);
        assert_eq!(Source::default(), Source::Unifont);
        assert_eq!(Source::Unifont.name(), "unifont");
        assert_eq!(Source::Shinonome.name(), "shinonome");
    }
    fn argv(items: &[&str]) -> Vec<String> {
        items.iter().map(|s| s.to_string()).collect()
    }
    #[test]
    fn parser_flag_positions_and_forms() {
        // No flag: default Unifont (backward compatible invocation).
        assert_eq!(
            parse_args(&argv(&["prog", "in.hex", "out.bin"])),
            Ok(("in.hex".to_string(), "out.bin".to_string(), Source::Unifont))
        );
        // --source <name> before, between, and after the positionals.
        for args in [
            argv(&["prog", "--source", "shinonome", "in.hex", "out.bin"]),
            argv(&["prog", "in.hex", "--source", "shinonome", "out.bin"]),
            argv(&["prog", "in.hex", "out.bin", "--source", "shinonome"]),
            argv(&["prog", "--source=shinonome", "in.hex", "out.bin"]),
            argv(&["prog", "in.hex", "--source=shinonome", "out.bin"]),
            argv(&["prog", "in.hex", "out.bin", "--source=shinonome"]),
        ] {
            assert_eq!(
                parse_args(&args),
                Ok((
                    "in.hex".to_string(),
                    "out.bin".to_string(),
                    Source::Shinonome
                )),
                "args: {args:?}"
            );
        }
        // Explicit unifont, both forms.
        assert_eq!(
            parse_args(&argv(&["prog", "in.hex", "out.bin", "--source", "unifont"])),
            Ok(("in.hex".to_string(), "out.bin".to_string(), Source::Unifont))
        );
        assert_eq!(
            parse_args(&argv(&["prog", "--source=unifont", "in.hex", "out.bin"])),
            Ok(("in.hex".to_string(), "out.bin".to_string(), Source::Unifont))
        );
    }
    #[test]
    fn parser_rejects_bad_invocations() {
        // Unknown flag (long and short forms).
        assert_eq!(
            parse_args(&argv(&["prog", "--bogus", "in.hex", "out.bin"])),
            Err(2)
        );
        assert_eq!(
            parse_args(&argv(&["prog", "in.hex", "out.bin", "--bogus"])),
            Err(2)
        );
        assert_eq!(
            parse_args(&argv(&["prog", "-x", "in.hex", "out.bin"])),
            Err(2)
        );
        // Unknown source, both forms, and empty =value.
        assert_eq!(
            parse_args(&argv(&["prog", "--source", "bogus", "in.hex", "out.bin"])),
            Err(2)
        );
        assert_eq!(
            parse_args(&argv(&["prog", "--source=bogus", "in.hex", "out.bin"])),
            Err(2)
        );
        assert_eq!(
            parse_args(&argv(&["prog", "--source=", "in.hex", "out.bin"])),
            Err(2)
        );
        // Duplicated --source (same or conflicting value, either form):
        // ambiguous provenance must not silently last-win.
        assert_eq!(
            parse_args(&argv(&[
                "prog",
                "--source",
                "unifont",
                "--source",
                "shinonome",
                "in.hex",
                "out.bin"
            ])),
            Err(2)
        );
        assert_eq!(
            parse_args(&argv(&[
                "prog",
                "--source=shinonome",
                "in.hex",
                "out.bin",
                "--source=shinonome"
            ])),
            Err(2)
        );
        // Missing --source value.
        assert_eq!(
            parse_args(&argv(&["prog", "in.hex", "out.bin", "--source"])),
            Err(2)
        );
        // Extra positional.
        assert_eq!(
            parse_args(&argv(&["prog", "in.hex", "out.bin", "extra"])),
            Err(2)
        );
        assert_eq!(
            parse_args(&argv(&[
                "prog", "--source", "unifont", "in.hex", "out.bin", "extra"
            ])),
            Err(2)
        );
        // Too few positionals (incl. the old args.len() < 3 case).
        assert_eq!(parse_args(&argv(&[])), Err(2));
        assert_eq!(parse_args(&argv(&["prog"])), Err(2));
        assert_eq!(parse_args(&argv(&["prog", "in.hex"])), Err(2));
    }
}
