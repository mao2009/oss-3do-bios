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
/// CR09-03: arbitrary/synthetic fonts use the distinct `custom`
/// source so they can never be stamped as official Shinonome.
const CUSTOM_COPYRIGHT: &[u8] = b"Kanji ROM generated from custom font (check licence)";

/// Expected provenance-manifest fields for the Shinonome source
/// (CR-01). The converter (`tools/bdf_to_kanji_hex.py --manifest`)
/// emits exactly these values.
const EXPECTED_MANIFEST_FONT_NAME: &str = "Shinonome Gothic 16";
const EXPECTED_MANIFEST_LICENSE_ID: &str = "PublicDomain-Shinonome";
const EXPECTED_MANIFEST_FORMAT_VERSION: i64 = 1;
/// SHA-256 of the HEX file produced by `bdf_to_kanji_hex.py` from the
/// real Shinonome 0.9.11p1 BDFs (`shnmk16`, `shnm8x16a`,
/// `shnm8x16r`): 6,879 full + 95 half-ASCII + 63 half-katakana =
/// 7,037 lines. `--strict` requires the manifest to declare this pin.
const PINNED_SHINONOME_HEX_SHA256: &str =
    "9b45714b6445f4d6f5469fc161738f5d9d22fac3fd6e4edaa367bec570a0c764";
/// Per-role converted glyph counts `--strict` requires in the
/// manifest `inputs` list, for the pinned Shinonome 0.9.11p1 set.
const EXPECTED_STRICT_INPUT_GLYPHS: [(&str, i64, &str); 3] = [
    ("full", 6879, "shnmk16.bdf"),
    ("half-ascii", 95, "shnm8x16a.bdf"),
    ("half-katakana", 63, "shnm8x16r.bdf"),
];
/// CR10-08: SHA-256 of each official input BDF, computed
/// independently from the verified shinonome-0.9.11p1 archive
/// extraction. A manifest claiming any other input hash is a
/// forged provenance claim and is rejected; the pinned output
/// HEX hash alone was never sufficient to bind inputs.
const EXPECTED_INPUT_SHA256: [(&str, &str); 3] = [
    (
        "full",
        "9965accd5bdbe03bf9395b8dd26dfa4465f4ffa6e9f447c5cb8258644fa1f468",
    ),
    (
        "half-ascii",
        "41978f8654d341930dde4003b27c52792206a2b7b2b9099512e082bd083dd995",
    ),
    (
        "half-katakana",
        "26eae5a2a057c5756b26f6343f235c0967996e6c1316eff38b94ccc31396d078",
    ),
];
/// CR10-09: the exact structured licence text emitted by the
/// converter (tools/bdf_to_kanji_hex.py MANIFEST_LICENSE_TEXT).
/// Compared for equality — never by substring — so a manifest
/// merely mentioning "Public Domain" cannot pass.
const EXPECTED_MANIFEST_LICENSE_TEXT: &str = "Shinonome Gothic 16 glyphs are effectively Public Domain per the upstream LICENSE (the authors declare they will not exercise their rights); the glyphs are not relicensed as MIT.";

/// Provenance of the generated ROM, selected explicitly via `--source`.
/// There is no auto-detection from the input contents.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
enum Source {
    #[default]
    Unifont,
    Shinonome,
    Custom,
}

impl Source {
    fn from_name(name: &str) -> Option<Source> {
        match name {
            "unifont" => Some(Source::Unifont),
            "shinonome" => Some(Source::Shinonome),
            "custom" => Some(Source::Custom),
            _ => None,
        }
    }

    fn name(self) -> &'static str {
        match self {
            Source::Unifont => "unifont",
            Source::Shinonome => "shinonome",
            Source::Custom => "custom",
        }
    }

    fn copyright(self) -> &'static [u8] {
        match self {
            Source::Unifont => UNIFONT_COPYRIGHT,
            Source::Shinonome => SHINONOME_COPYRIGHT,
            Source::Custom => CUSTOM_COPYRIGHT,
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

/// SHA-256 of `data`, as lowercase hex, via the maintained
/// RustCrypto `sha2` crate (CR09-09; replaces the previous
/// hand-rolled FIPS 180-4 implementation).
pub fn sha256_hex(data: &[u8]) -> String {
    use sha2::Digest;
    let digest = sha2::Sha256::digest(data);
    let mut out = String::with_capacity(64);
    for b in digest {
        out.push_str(&format!("{b:02x}"));
    }
    out
}

/// Typed provenance manifest emitted by
/// `tools/bdf_to_kanji_hex.py --manifest` (CR09-04: parsed with
/// serde_json into this struct; unknown fields are rejected via
/// `deny_unknown_fields`, missing/type-mismatched fields fail
/// deserialization, so no hand-rolled string extraction remains).
#[derive(Debug, serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct ManifestInput {
    file: String,
    sha256: String,
    glyphs: i64,
    role: String,
}

#[derive(Debug, serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct Manifest {
    format_version: i64,
    font_name: String,
    font_version: String,
    license_id: String,
    license_text: String,
    inputs: Vec<ManifestInput>,
    output_sha256: String,
    output_lines: i64,
    format: String,
}

fn is_sha256_hex(s: &str) -> bool {
    s.len() == 64
        && s.bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}

/// Verify a provenance manifest against the exact input HEX bytes
/// that will be parsed (CR09-05: the caller reads the input once;
/// hashing, verification and parsing all use this same slice).
///
/// CR09-03: for the Shinonome source the pinned HEX hash and the
/// 6879/95/63 input counts are enforced on *every* manifest path,
/// not only under `--strict`; a self-declared manifest whose
/// declared hash merely matches a substituted input still fails
/// the pin.
fn verify_manifest_bytes(
    manifest_bytes: &[u8],
    input_bytes: &[u8],
    pinned_hex_sha256: &str,
) -> Result<(), String> {
    let m: Manifest = serde_json::from_slice(manifest_bytes)
        .map_err(|e| format!("manifest: invalid JSON or schema: {e}"))?;
    if m.format_version != EXPECTED_MANIFEST_FORMAT_VERSION {
        return Err(format!(
            "manifest format_version mismatch: expected {EXPECTED_MANIFEST_FORMAT_VERSION}, got {}",
            m.format_version
        ));
    }
    if m.font_name != EXPECTED_MANIFEST_FONT_NAME {
        return Err(format!(
            "manifest font_name mismatch: expected {EXPECTED_MANIFEST_FONT_NAME:?}, got {:?}",
            m.font_name
        ));
    }
    if m.license_id != EXPECTED_MANIFEST_LICENSE_ID {
        return Err(format!(
            "manifest license_id mismatch: expected {EXPECTED_MANIFEST_LICENSE_ID:?}, got {:?}",
            m.license_id
        ));
    }
    if m.license_text != EXPECTED_MANIFEST_LICENSE_TEXT {
        return Err(format!(
            "manifest license_text mismatch: expected {:?}, got {:?}",
            EXPECTED_MANIFEST_LICENSE_TEXT, m.license_text
        ));
    }
    if m.font_version != "0.9.11p1" {
        return Err(format!(
            "manifest font_version mismatch: expected \"0.9.11p1\", got {:?}",
            m.font_version
        ));
    }
    if m.format != "unicode-hex-1bpp-rows" {
        return Err(format!(
            "manifest format mismatch: expected \"unicode-hex-1bpp-rows\", got {:?}",
            m.format
        ));
    }
    if !is_sha256_hex(&m.output_sha256) {
        return Err("manifest output_sha256 is not 64 lowercase hex chars".to_string());
    }
    // Inputs: exactly the three expected roles, each once, with
    // well-formed hashes and the strict glyph counts (pin path).
    if m.inputs.len() != EXPECTED_STRICT_INPUT_GLYPHS.len() {
        return Err(format!(
            "manifest inputs count mismatch: expected {}, got {}",
            EXPECTED_STRICT_INPUT_GLYPHS.len(),
            m.inputs.len()
        ));
    }
    for (role, expected, expected_file) in EXPECTED_STRICT_INPUT_GLYPHS {
        let mut matches = m.inputs.iter().filter(|i| i.role == role);
        let entry = matches
            .next()
            .ok_or_else(|| format!("manifest inputs missing role {role:?}"))?;
        if matches.next().is_some() {
            return Err(format!("manifest inputs duplicate role {role:?}"));
        }
        if entry.file != expected_file {
            return Err(format!(
                "manifest inputs[{role:?}] file mismatch: expected {expected_file:?}, got {:?}",
                entry.file
            ));
        }
        if !is_sha256_hex(&entry.sha256) {
            return Err(format!(
                "manifest inputs[{role:?}] sha256 is not 64 lowercase hex chars"
            ));
        }
        if entry.glyphs != expected {
            return Err(format!(
                "manifest inputs glyphs mismatch for role {role:?}: expected {expected}, got {}",
                entry.glyphs
            ));
        }
        let expected_hash = EXPECTED_INPUT_SHA256
            .iter()
            .find(|(r, _)| *r == role)
            .map(|(_, h)| *h)
            .unwrap_or("");
        if entry.sha256 != expected_hash {
            return Err(format!(
                "manifest inputs[{role:?}] sha256 mismatch: expected {expected_hash}, got {}",
                entry.sha256
            ));
        }
    }
    if m.output_lines != 7037 {
        return Err(format!(
            "manifest output_lines mismatch: expected 7037, got {}",
            m.output_lines
        ));
    }
    let actual = sha256_hex(input_bytes);
    if m.output_sha256 != actual {
        return Err(format!(
            "manifest output_sha256 mismatch: manifest declares {}, input bytes hash to {actual}",
            m.output_sha256
        ));
    }
    if m.output_sha256 != pinned_hex_sha256 {
        return Err(format!(
            "pin mismatch: manifest output_sha256 {} != pinned PINNED_SHINONOME_HEX_SHA256 {pinned_hex_sha256}",
            m.output_sha256
        ));
    }
    Ok(())
}

/// Write `bytes` to `path` atomically (CR09-11): write to a temp
/// file in the same directory, flush+sync, then rename over the
/// destination. On any failure the temp file is removed and a
/// pre-existing destination is left untouched.
fn write_atomic(path: &str, bytes: &[u8]) -> std::io::Result<()> {
    use std::io::Write;
    use std::sync::atomic::{AtomicU64, Ordering};
    static COUNTER: AtomicU64 = AtomicU64::new(0);
    // CR10-07: unique temp name (pid + process-wide counter +
    // sub-second time), created exclusively; only a file this
    // call created is ever removed on failure.
    let nanos = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_nanos() as u64)
        .unwrap_or(0);
    let mut created: Option<String> = None;
    let mut last_err: Option<std::io::Error> = None;
    for _ in 0..16 {
        let n = COUNTER.fetch_add(1, Ordering::Relaxed);
        let tmp = format!("{path}.tmp{}.{n}.{nanos}", process::id());
        match fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&tmp)
        {
            Ok(mut f) => {
                let result = f.write_all(bytes).and_then(|()| f.sync_all());
                drop(f);
                if result.is_ok() {
                    created = Some(tmp);
                } else {
                    let _ = fs::remove_file(&tmp);
                    return result;
                }
                break;
            }
            Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => {
                last_err = Some(e);
                continue;
            }
            Err(e) => return Err(e),
        }
    }
    let tmp = match created {
        Some(t) => t,
        None => {
            return Err(last_err.unwrap_or_else(|| {
                std::io::Error::new(std::io::ErrorKind::AlreadyExists, "temp file collision")
            }))
        }
    };
    if let Err(e) = fs::rename(&tmp, path) {
        let _ = fs::remove_file(&tmp);
        return Err(e);
    }
    // Best-effort parent-directory sync so the rename itself is
    // durable (POSIX/Linux). On platforms where directory sync is
    // unsupported this is a no-op error intentionally ignored:
    // the rename is still atomic w.r.t. concurrent readers.
    let parent = std::path::Path::new(path)
        .parent()
        .filter(|p| !p.as_os_str().is_empty())
        .map(|p| p.to_path_buf())
        .unwrap_or_else(|| std::path::PathBuf::from("."));
    if let Ok(dir) = fs::File::open(&parent) {
        let _ = dir.sync_all();
    }
    Ok(())
}

/// Parse full argv (including program name at index 0).
///
/// Returns `(input, output, source, manifest, strict)`. On any usage
/// error (wrong positional count, unknown flag, unknown/missing
/// `--source`/`--manifest` value, duplicated flag) returns `Err(2)`.
/// Flags may appear before, between, or after the two positionals,
/// in `--source <name>` / `--source=<name>` (and `--manifest`)
/// form. `--manifest` requires `--source shinonome`, and
/// `--source shinonome` requires `--manifest` (CR-01: no bare
/// self-declaration); `--strict` additionally requires both and
/// pins the manifest to the known HEX hash.
type ParsedArgs = (String, String, Source, Option<String>, bool);

fn parse_args(args: &[String]) -> Result<ParsedArgs, i32> {
    let mut positionals: Vec<String> = Vec::new();
    let mut requested: Option<&str> = None;
    let mut manifest: Option<String> = None;
    let mut strict = false;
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
        } else if arg == "--manifest" {
            if manifest.is_some() {
                return Err(2);
            }
            let value = iter.next().ok_or(2)?;
            if value.is_empty() {
                return Err(2);
            }
            manifest = Some(value.clone());
        } else if let Some(value) = arg.strip_prefix("--manifest=") {
            if value.is_empty() || manifest.is_some() {
                return Err(2);
            }
            manifest = Some(value.to_string());
        } else if arg == "--strict" {
            if strict {
                return Err(2);
            }
            strict = true;
        } else if arg.starts_with('-') && arg.len() > 1 {
            return Err(2);
        } else {
            positionals.push(arg.clone());
        }
    }
    let source = select_source(requested).ok_or(2)?;
    if manifest.is_some() && source != Source::Shinonome {
        return Err(2);
    }
    // CR-01 reciprocal: Shinonome provenance always requires a
    // manifest (bare `--source shinonome` is self-declaration).
    if source == Source::Shinonome && manifest.is_none() {
        return Err(2);
    }
    if strict && (source != Source::Shinonome || manifest.is_none()) {
        return Err(2);
    }
    if positionals.len() != 2 {
        return Err(2);
    }
    Ok((
        positionals[0].clone(),
        positionals[1].clone(),
        source,
        manifest,
        strict,
    ))
}

fn parse_unifont_hex(input_bytes: &[u8]) -> BTreeMap<u32, Vec<u8>> {
    // CR09-05: parse from the same in-memory bytes that were
    // hashed/verified; the input path is never re-read.
    let text = std::str::from_utf8(input_bytes).unwrap_or_else(|e| {
        eprintln!("failed to read font hex: not valid UTF-8: {e}");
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

// Standard ROM2 filesystem layout. The DiscLabel occupies the 132-byte
// prefix before JFNT; four 128-byte pages occupy the unused ROM tail.
const PAGE_SIZE: usize = 128;
const PAGE_COUNT: usize = 4;
const DISC_LABEL_RECORD_TYPE: u8 = 1;
const VOLUME_SYNC_BYTE: u8 = 0x5A;
const VOLUME_STRUCTURE_VERSION: u8 = 1;
const DIRECTORY_COUNT: usize = 3;
const DISCLABEL_OFFSET: usize = 0;
const DISCLABEL_SIZE: usize = 132;
const DL_RECORD_TYPE: usize = 0;
const DL_SYNC_BYTES: usize = 1;
const DL_SYNC_BYTES_LEN: usize = 5;
const DL_VERSION: usize = 6;
const DL_FLAGS: usize = 7;
const DL_COMMENTARY: usize = 8;
const DL_COMMENTARY_SIZE: usize = 32;
const DL_VOLUME_ID: usize = 40;
const DL_VOLUME_ID_SIZE: usize = 32;
const DL_VOLUME_UNIQUE_ID: usize = 72;
const DL_VOLUME_BLOCK_SIZE: usize = 76;
const DL_VOLUME_BLOCK_COUNT: usize = 80;
const DL_ROOT_UNIQUE_ID: usize = 84;
const DL_ROOT_BLOCK_COUNT: usize = 88;
const DL_ROOT_BLOCK_SIZE: usize = 92;
const DL_ROOT_LAST_AVATAR: usize = 96;
const DL_ROOT_AVATARS: usize = 100;
const DL_ROOT_AVATAR_COUNT: usize = 8;
const DIRECTORY_HEADER_SIZE: usize = 20;
const DH_NEXT_BLOCK: usize = 0;
const DH_PREV_BLOCK: usize = 4;
const DH_FLAGS: usize = 8;
const DH_FIRST_FREE_BYTE: usize = 12;
const DH_FIRST_ENTRY_OFFSET: usize = 16;
const DIRECTORY_RECORD_SIZE: usize = 72;
const DR_FLAGS: usize = 0;
const DR_UNIQUE_ID: usize = 4;
const DR_TYPE: usize = 8;
const DR_BLOCK_SIZE: usize = 12;
const DR_BYTE_COUNT: usize = 16;
const DR_BLOCK_COUNT: usize = 20;
const DR_BURST: usize = 24;
const DR_GAP: usize = 28;
const DR_NAME: usize = 32;
const DR_NAME_SIZE: usize = 32;
const DR_LAST_AVATAR: usize = 64;
const DR_AVATARS: usize = 68;
const FILE_TYPE_DIRECTORY: u32 = 0x2a646972;
const FILE_TYPE_GENERIC: u32 = 0;
const DIRECTORY_LAST_IN_DIR: u32 = 0x80000000;
const DIRECTORY_LAST_IN_BLOCK: u32 = 0x40000000;
// Public Portfolio OS filesystem.h defines the low bits as directory (0x1),
// read-only (0x2), and for-filesystem (0x4); the following two bits are
// supports-dirscan (0x8) and info-not-cached (0x20). Runtime ablation showed
// low flags 0x7 allow the directory path/open, while 0x2f does not.
const FILE_IS_DIRECTORY: u32 = 0x00000001;
const FILE_IS_READONLY: u32 = 0x00000002;
const FILE_IS_FOR_FILESYSTEM: u32 = 0x00000004;
const DIRECTORY_LOW_FLAGS: u32 = FILE_IS_DIRECTORY | FILE_IS_READONLY | FILE_IS_FOR_FILESYSTEM;
const FILE_LOW_FLAGS: u32 = FILE_IS_READONLY;
// Stable synthetic identifiers only; none are copied from external media.
const VOLUME_UNIQUE_ID: u32 = 0x524F4D32;
const ROOT_UNIQUE_ID: u32 = 0x524F4F54;
const SYSTEM_UNIQUE_ID: u32 = 0x53595354;
const GRAPHICS_UNIQUE_ID: u32 = 0x47524150;
const FONTS_UNIQUE_ID: u32 = 0x464F4E54;
const FONT_FILE_UNIQUE_ID: u32 = 0x4A464E54;

fn write_standard_fs(rom: &mut [u8]) {
    let d = DISCLABEL_OFFSET;
    rom[d + DL_RECORD_TYPE] = DISC_LABEL_RECORD_TYPE;
    rom[d + DL_SYNC_BYTES..d + DL_SYNC_BYTES + DL_SYNC_BYTES_LEN].fill(VOLUME_SYNC_BYTE);
    rom[d + DL_VERSION] = VOLUME_STRUCTURE_VERSION;
    rom[d + DL_FLAGS] = 0;
    rom[d + DL_COMMENTARY..d + DL_COMMENTARY + DL_COMMENTARY_SIZE].fill(0);
    rom[d + DL_VOLUME_ID..d + DL_VOLUME_ID + DL_VOLUME_ID_SIZE].fill(0);
    rom[d + DL_VOLUME_ID..d + DL_VOLUME_ID + 4].copy_from_slice(b"ROM2");
    write_u32_be(rom, d + DL_VOLUME_UNIQUE_ID, VOLUME_UNIQUE_ID);
    write_u32_be(rom, d + DL_VOLUME_BLOCK_SIZE, 1);
    write_u32_be(rom, d + DL_VOLUME_BLOCK_COUNT, ROM_SIZE as u32);
    write_u32_be(rom, d + DL_ROOT_UNIQUE_ID, ROOT_UNIQUE_ID);
    write_u32_be(rom, d + DL_ROOT_BLOCK_COUNT, 1);
    write_u32_be(rom, d + DL_ROOT_BLOCK_SIZE, PAGE_SIZE as u32);
    write_u32_be(rom, d + DL_ROOT_LAST_AVATAR, 0);
    let first_page_off = ROM_SIZE - PAGE_COUNT * PAGE_SIZE;
    let jfnt_end = CHUNK_START + CHUNK_SIZE as usize;
    assert!(first_page_off >= jfnt_end);
    assert!(first_page_off + PAGE_COUNT * PAGE_SIZE <= ROM_SIZE);
    let first_page_block = first_page_off as u32; // volume block size is one byte
    for avatar in 0..DL_ROOT_AVATAR_COUNT {
        write_u32_be(rom, d + DL_ROOT_AVATARS + avatar * 4, first_page_block);
    }

    const NAMES: [&[u8]; PAGE_COUNT] = [b"System", b"Graphics", b"Fonts", b"Kanji16.4"];
    const IDS: [u32; PAGE_COUNT] = [
        SYSTEM_UNIQUE_ID,
        GRAPHICS_UNIQUE_ID,
        FONTS_UNIQUE_ID,
        FONT_FILE_UNIQUE_ID,
    ];
    for page in 0..PAGE_COUNT {
        let page_off = first_page_off + page * PAGE_SIZE;
        rom[page_off..page_off + PAGE_SIZE].fill(0);
        write_u32_be(rom, page_off + DH_NEXT_BLOCK, u32::MAX);
        write_u32_be(rom, page_off + DH_PREV_BLOCK, u32::MAX);
        write_u32_be(rom, page_off + DH_FLAGS, 0);
        write_u32_be(
            rom,
            page_off + DH_FIRST_FREE_BYTE,
            (DIRECTORY_HEADER_SIZE + DIRECTORY_RECORD_SIZE) as u32,
        );
        write_u32_be(
            rom,
            page_off + DH_FIRST_ENTRY_OFFSET,
            DIRECTORY_HEADER_SIZE as u32,
        );

        let record = page_off + DIRECTORY_HEADER_SIZE;
        let is_directory = page < DIRECTORY_COUNT;
        let flags = DIRECTORY_LAST_IN_DIR
            | DIRECTORY_LAST_IN_BLOCK
            | if is_directory {
                DIRECTORY_LOW_FLAGS
            } else {
                FILE_LOW_FLAGS
            };
        write_u32_be(rom, record + DR_FLAGS, flags);
        write_u32_be(rom, record + DR_UNIQUE_ID, IDS[page]);
        write_u32_be(
            rom,
            record + DR_TYPE,
            if is_directory {
                FILE_TYPE_DIRECTORY
            } else {
                FILE_TYPE_GENERIC
            },
        );
        write_u32_be(
            rom,
            record + DR_BLOCK_SIZE,
            if is_directory { PAGE_SIZE as u32 } else { 1 },
        );
        write_u32_be(
            rom,
            record + DR_BYTE_COUNT,
            if is_directory {
                PAGE_SIZE as u32
            } else {
                CHUNK_SIZE
            },
        );
        write_u32_be(
            rom,
            record + DR_BLOCK_COUNT,
            if is_directory { 1 } else { CHUNK_SIZE },
        );
        write_u32_be(rom, record + DR_BURST, 1);
        write_u32_be(rom, record + DR_GAP, 0);
        let name = NAMES[page];
        assert!(name.len() < DR_NAME_SIZE);
        rom[record + DR_NAME..record + DR_NAME + name.len()].copy_from_slice(name);
        write_u32_be(rom, record + DR_LAST_AVATAR, 0);
        let avatar = if is_directory {
            (first_page_off + (page + 1) * PAGE_SIZE) as u32
        } else {
            CHUNK_START as u32
        };
        write_u32_be(rom, record + DR_AVATARS, avatar);
    }
    assert_eq!(DISCLABEL_SIZE, CHUNK_START);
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
    let (input_path, output_path, source, manifest_path, strict) = match parse_args(&args) {
        Ok(parsed) => parsed,
        Err(code) => {
            let prog = args
                .first()
                .map(String::as_str)
                .unwrap_or("kanji-rom-builder");
            eprintln!(
                "usage: {} <unifont.hex> <output.bin> [--source unifont|shinonome|custom] [--manifest <path> [--strict]]",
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
    // CR09-05 (TOCTOU): read the input HEX exactly once. Hashing,
    // manifest verification and parsing all use this same byte
    // slice; the input path is never re-read afterwards.
    let input_bytes = fs::read(&input_path).unwrap_or_else(|e| {
        eprintln!("failed to read font hex: {e}");
        process::exit(1);
    });
    let _ = strict; // pin+counts are always enforced for Shinonome (CR09-03)
    if let Some(manifest_path) = &manifest_path {
        let manifest_bytes = fs::read(manifest_path).unwrap_or_else(|e| {
            eprintln!("error: manifest: cannot read {manifest_path}: {e}");
            process::exit(1);
        });
        if let Err(e) =
            verify_manifest_bytes(&manifest_bytes, &input_bytes, PINNED_SHINONOME_HEX_SHA256)
        {
            eprintln!("error: {e}");
            process::exit(1);
        }
    }
    let font = parse_unifont_hex(&input_bytes);
    if let Err(e) = reject_empty_font(font.len()) {
        eprintln!("error: {e}");
        process::exit(1);
    }
    eprintln!("loaded {} glyphs from font", font.len());

    let mut rom = vec![0u8; ROM_SIZE];
    write_jfnt_header(&mut rom);
    write_standard_fs(&mut rom);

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

    // CR09-11: atomic replace; a failed write preserves any
    // pre-existing output file.
    write_atomic(&output_path, &rom).unwrap_or_else(|e| {
        eprintln!("failed to write rom: {e}");
        process::exit(1);
    });

    println!("wrote {} bytes to {}", rom.len(), output_path);
    println!("source: {}", source.name());
    println!("copyright: {} bytes", copyright.len());
    println!("included glyphs: {}", included);
    println!("missing glyphs: {}", missing);
    println!("sha256: {}", sha256_hex(&rom));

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
        const {
            assert!(158 < HALF_COUNT);
        }
        assert_eq!(halfwidth_katakana_slot(0xE0), None);
        assert_eq!(halfwidth_katakana_slot(0x9F), None);
        // The final slot is the last half-width slot, still in bounds.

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
        let map = parse_unifont_hex(&std::fs::read(&path).unwrap());
        let _ = std::fs::remove_file(&path);
        assert!(map.is_empty());
    }
    #[test]
    fn empty_input_rejected() {
        let mut path = std::env::temp_dir();
        path.push("kanji-builder-empty-test.hex");
        std::fs::write(&path, "").unwrap();
        let map = parse_unifont_hex(&std::fs::read(&path).unwrap());
        let _ = std::fs::remove_file(&path);
        assert!(map.is_empty());
        assert!(reject_empty_font(map.len()).is_err());
    }
    #[test]
    fn all_invalid_input_rejected() {
        let mut path = std::env::temp_dir();
        path.push("kanji-builder-allinvalid-test.hex");
        std::fs::write(&path, "# comment\nnot-a-glyph\nZZZZ:00\n0041:xyz\n").unwrap();
        let map = parse_unifont_hex(&std::fs::read(&path).unwrap());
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
        let map = parse_unifont_hex(&std::fs::read(&path).unwrap());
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
        let map = parse_unifont_hex(&std::fs::read(&path).unwrap());
        let _ = std::fs::remove_file(&path);
        assert_eq!(map.len(), 1);
        assert!(reject_empty_font(map.len()).is_ok());
        assert!(half_glyph_to_4bpp(&map[&0x41]).is_some());
        assert!(reject_no_stored_glyphs(1).is_ok());
    }
    #[test]
    fn glyph_length_exactness() {
        assert!(half_glyph_to_4bpp(&[0u8; 16]).is_some());
        assert!(half_glyph_to_4bpp(&[0u8; 32]).is_none());
        assert!(full_glyph_to_4bpp(&[0u8; 32]).is_some());
        assert!(full_glyph_to_4bpp(&[0u8; 16]).is_none());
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
            Ok((
                "in.hex".to_string(),
                "out.bin".to_string(),
                Source::Unifont,
                None,
                false
            ))
        );
        // --source <name> before, between, and after the positionals
        // (always paired with --manifest: CR-01 reciprocal rule).
        for args in [
            argv(&[
                "prog",
                "--source",
                "shinonome",
                "--manifest",
                "m.json",
                "in.hex",
                "out.bin",
            ]),
            argv(&[
                "prog",
                "in.hex",
                "--source",
                "shinonome",
                "out.bin",
                "--manifest",
                "m.json",
            ]),
            argv(&[
                "prog",
                "in.hex",
                "out.bin",
                "--source",
                "shinonome",
                "--manifest",
                "m.json",
            ]),
            argv(&[
                "prog",
                "--source=shinonome",
                "--manifest=m.json",
                "in.hex",
                "out.bin",
            ]),
            argv(&[
                "prog",
                "in.hex",
                "--source=shinonome",
                "out.bin",
                "--manifest=m.json",
            ]),
            argv(&[
                "prog",
                "in.hex",
                "out.bin",
                "--source=shinonome",
                "--manifest=m.json",
            ]),
        ] {
            assert_eq!(
                parse_args(&args),
                Ok((
                    "in.hex".to_string(),
                    "out.bin".to_string(),
                    Source::Shinonome,
                    Some("m.json".to_string()),
                    false
                )),
                "args: {args:?}"
            );
        }
        // Bare --source shinonome (no manifest) is rejected, both forms.
        assert_eq!(
            parse_args(&argv(&[
                "prog",
                "--source",
                "shinonome",
                "in.hex",
                "out.bin"
            ])),
            Err(2)
        );
        assert_eq!(
            parse_args(&argv(&["prog", "in.hex", "out.bin", "--source=shinonome"])),
            Err(2)
        );
        // Explicit unifont, both forms.
        assert_eq!(
            parse_args(&argv(&["prog", "in.hex", "out.bin", "--source", "unifont"])),
            Ok((
                "in.hex".to_string(),
                "out.bin".to_string(),
                Source::Unifont,
                None,
                false
            ))
        );
        assert_eq!(
            parse_args(&argv(&["prog", "--source=unifont", "in.hex", "out.bin"])),
            Ok((
                "in.hex".to_string(),
                "out.bin".to_string(),
                Source::Unifont,
                None,
                false
            ))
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
    #[test]
    fn sha256_known_vectors() {
        assert_eq!(
            sha256_hex(b""),
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
        );
        assert_eq!(
            sha256_hex(b"abc"),
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        );
        // 56-byte FIPS example: padding spills into a second block.
        // Block-boundary lengths cross-checked against an external
        // implementation (Python hashlib) (CR09-09).
        for (n, expected) in [
            (
                55,
                "9f4390f8d30c2dd92ec9f095b65e2b9ae9b0a925a5258e241c9f1e910f734318",
            ),
            (
                56,
                "b35439a4ac6f0948b6d6f9e3c6af0f5f590ce20f1bde7090ef7970686ec6738a",
            ),
            (
                63,
                "7d3e74a05d7db15bce4ad9ec0658ea98e3f06eeecf16b4c6fff2da457ddc2f34",
            ),
            (
                64,
                "ffe054fe7ae0cb6dc65c3af9b61d5209f439851db43d0ba5997337df154668eb",
            ),
            (
                65,
                "635361c48bb9eab14198e76ea8ab7f1a41685d6ad62aa9146d301d4f17eb0ae0",
            ),
            (
                119,
                "31eba51c313a5c08226adf18d4a359cfdfd8d2e816b13f4af952f7ea6584dcfb",
            ),
            (
                120,
                "2f3d335432c70b580af0e8e1b3674a7c020d683aa5f73aaaedfdc55af904c21c",
            ),
            (
                1000,
                "41edece42d63e8d9bf515a9ba6932e1c20cbc9f5a5d134645adb5db1b9737ea3",
            ),
        ] {
            assert_eq!(sha256_hex(&vec![b'a'; n]), expected, "len {n}");
        }
        assert_eq!(
            sha256_hex(b"abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq"),
            "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1"
        );
    }
    #[test]
    fn parser_manifest_and_strict_rules() {
        // Valid: shinonome + manifest (both forms, any position).
        for args in [
            argv(&[
                "prog",
                "--source",
                "shinonome",
                "--manifest",
                "m.json",
                "in.hex",
                "out.bin",
            ]),
            argv(&[
                "prog",
                "in.hex",
                "out.bin",
                "--source=shinonome",
                "--manifest=m.json",
            ]),
            argv(&[
                "prog",
                "in.hex",
                "--manifest",
                "m.json",
                "out.bin",
                "--source",
                "shinonome",
            ]),
        ] {
            assert_eq!(
                parse_args(&args),
                Ok((
                    "in.hex".to_string(),
                    "out.bin".to_string(),
                    Source::Shinonome,
                    Some("m.json".to_string()),
                    false
                )),
                "args: {args:?}"
            );
        }
        // Valid: + --strict.
        assert_eq!(
            parse_args(&argv(&[
                "prog",
                "in.hex",
                "out.bin",
                "--source",
                "shinonome",
                "--manifest",
                "m.json",
                "--strict"
            ])),
            Ok((
                "in.hex".to_string(),
                "out.bin".to_string(),
                Source::Shinonome,
                Some("m.json".to_string()),
                true
            ))
        );
        // --manifest requires --source shinonome (explicit or default).
        for args in [
            argv(&["prog", "in.hex", "out.bin", "--manifest", "m.json"]),
            argv(&[
                "prog",
                "in.hex",
                "out.bin",
                "--source",
                "unifont",
                "--manifest",
                "m.json",
            ]),
            argv(&[
                "prog",
                "in.hex",
                "out.bin",
                "--source=unifont",
                "--manifest=m.json",
            ]),
        ] {
            assert_eq!(parse_args(&args), Err(2), "args: {args:?}");
        }
        // --strict requires shinonome AND --manifest.
        for args in [
            argv(&["prog", "in.hex", "out.bin", "--strict"]),
            argv(&[
                "prog",
                "in.hex",
                "out.bin",
                "--source",
                "shinonome",
                "--strict",
            ]),
            argv(&[
                "prog",
                "in.hex",
                "out.bin",
                "--source",
                "unifont",
                "--manifest",
                "m.json",
                "--strict",
            ]),
            argv(&[
                "prog",
                "in.hex",
                "out.bin",
                "--manifest",
                "m.json",
                "--strict",
            ]),
        ] {
            assert_eq!(parse_args(&args), Err(2), "args: {args:?}");
        }
        // Duplicated / malformed manifest flags.
        for args in [
            argv(&[
                "prog",
                "in.hex",
                "out.bin",
                "--source",
                "shinonome",
                "--manifest",
                "a.json",
                "--manifest",
                "b.json",
            ]),
            argv(&[
                "prog",
                "in.hex",
                "out.bin",
                "--source",
                "shinonome",
                "--manifest=a.json",
                "--manifest=b.json",
            ]),
            argv(&[
                "prog",
                "in.hex",
                "out.bin",
                "--source",
                "shinonome",
                "--manifest",
            ]),
            argv(&[
                "prog",
                "in.hex",
                "out.bin",
                "--source",
                "shinonome",
                "--manifest=",
            ]),
            argv(&[
                "prog",
                "in.hex",
                "out.bin",
                "--source",
                "shinonome",
                "--manifest",
                "m.json",
                "--strict",
                "--strict",
            ]),
        ] {
            assert_eq!(parse_args(&args), Err(2), "args: {args:?}");
        }
    }
    fn synthetic_manifest(
        output_sha256: &str,
        font_name: &str,
        license_id: &str,
        format_version: i64,
        glyphs: [i64; 3],
    ) -> String {
        let h0 = EXPECTED_INPUT_SHA256[0].1;
        let h1 = EXPECTED_INPUT_SHA256[1].1;
        let h2 = EXPECTED_INPUT_SHA256[2].1;
        format!(
            "{{\"format_version\": {format_version}, \"font_name\": \"{font_name}\", \"font_version\": \"0.9.11p1\", \"license_id\": \"{license_id}\", \"license_text\": \"{}\", \"inputs\": [{{\"file\": \"shnmk16.bdf\", \"sha256\": \"{h0}\", \"glyphs\": {}, \"role\": \"full\"}}, {{\"file\": \"shnm8x16a.bdf\", \"sha256\": \"{h1}\", \"glyphs\": {}, \"role\": \"half-ascii\"}}, {{\"file\": \"shnm8x16r.bdf\", \"sha256\": \"{h2}\", \"glyphs\": {}, \"role\": \"half-katakana\"}}], \"output_sha256\": \"{output_sha256}\", \"output_lines\": 7037, \"format\": \"unicode-hex-1bpp-rows\"}}",
            EXPECTED_MANIFEST_LICENSE_TEXT, glyphs[0], glyphs[1], glyphs[2]
        )
    }
    #[test]
    fn manifest_verification_ok_and_rejections() {
        let hex_bytes = b"0041:00112233445566778899AABBCCDDEEFF\n";
        let good_sha = sha256_hex(hex_bytes);
        let good = synthetic_manifest(
            &good_sha,
            "Shinonome Gothic 16",
            "PublicDomain-Shinonome",
            1,
            [6879, 95, 63],
        );
        // Pin injected == actual hash: the only way the Shinonome
        // path passes (CR09-03: pin is always enforced).
        assert!(verify_manifest_bytes(good.as_bytes(), hex_bytes, &good_sha).is_ok());
        // Tampered declared hash: rejected by name even before pin.
        let tampered = synthetic_manifest(
            &sha256_hex(b"different"),
            "Shinonome Gothic 16",
            "PublicDomain-Shinonome",
            1,
            [6879, 95, 63],
        );
        let err = verify_manifest_bytes(tampered.as_bytes(), hex_bytes, &good_sha).unwrap_err();
        assert!(err.contains("output_sha256 mismatch"), "{err}");
        // Correctly self-declared hash of a substituted input still
        // fails the pin (forged-manifest / arbitrary-font case).
        let fake_hex = b"0041:FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF\n";
        let fake_sha = sha256_hex(fake_hex);
        let forged = synthetic_manifest(
            &fake_sha,
            "Shinonome Gothic 16",
            "PublicDomain-Shinonome",
            1,
            [6879, 95, 63],
        );
        let err = verify_manifest_bytes(forged.as_bytes(), fake_hex, &good_sha).unwrap_err();
        assert!(err.contains("pin mismatch"), "{err}");
        // Wrong font_name / license_id / format_version.
        for (manifest, needle) in [
            (
                synthetic_manifest(
                    &good_sha,
                    "Unifont",
                    "PublicDomain-Shinonome",
                    1,
                    [6879, 95, 63],
                ),
                "font_name mismatch",
            ),
            (
                synthetic_manifest(&good_sha, "Shinonome Gothic 16", "MIT", 1, [6879, 95, 63]),
                "license_id mismatch",
            ),
            (
                synthetic_manifest(
                    &good_sha,
                    "Shinonome Gothic 16",
                    "PublicDomain-Shinonome",
                    2,
                    [6879, 95, 63],
                ),
                "format_version mismatch",
            ),
            ("{}".to_string(), "invalid JSON or schema"),
            ("not json".to_string(), "invalid JSON or schema"),
        ] {
            let err = verify_manifest_bytes(manifest.as_bytes(), hex_bytes, &good_sha).unwrap_err();
            assert!(err.contains(needle), "{needle}: {err}");
        }
        // Wrong per-role glyph counts rejected (always, CR09-03).
        let bad_counts = synthetic_manifest(
            &good_sha,
            "Shinonome Gothic 16",
            "PublicDomain-Shinonome",
            1,
            [1, 2, 3],
        );
        let err = verify_manifest_bytes(bad_counts.as_bytes(), hex_bytes, &good_sha).unwrap_err();
        assert!(err.contains("glyphs mismatch for role"), "{err}");
        // Duplicate JSON key rejected by the typed parser (CR09-04).
        let dup_key = good.replacen(
            "\"font_name\": \"Shinonome Gothic 16\"",
            "\"font_name\": \"Shinonome Gothic 16\", \"font_name\": \"Unifont\"",
            1,
        );
        let err = verify_manifest_bytes(dup_key.as_bytes(), hex_bytes, &good_sha).unwrap_err();
        assert!(err.contains("invalid JSON or schema"), "{err}");
        // Unknown field rejected (deny_unknown_fields).
        let extra = good.replacen(
            "\"format_version\": 1",
            "\"format_version\": 1, \"surprise_extra\": true",
            1,
        );
        let err = verify_manifest_bytes(extra.as_bytes(), hex_bytes, &good_sha).unwrap_err();
        assert!(err.contains("invalid JSON or schema"), "{err}");
        // Duplicate role rejected.
        let dup_role = good.replace("\"role\": \"half-ascii\"", "\"role\": \"full\"");
        let err = verify_manifest_bytes(dup_role.as_bytes(), hex_bytes, &good_sha).unwrap_err();
        assert!(err.contains("duplicate role"), "{err}");
        // Malformed declared hash format rejected.
        let bad_hash = synthetic_manifest(
            "XYZ",
            "Shinonome Gothic 16",
            "PublicDomain-Shinonome",
            1,
            [6879, 95, 63],
        );
        let err = verify_manifest_bytes(bad_hash.as_bytes(), hex_bytes, &good_sha).unwrap_err();
        assert!(err.contains("not 64 lowercase hex"), "{err}");
    }
    #[test]
    fn manifest_forged_input_hash_rejected() {
        // CR10-08: a manifest claiming invented input hashes (even
        // with the correct pinned output hash declared) is rejected.
        let hex_bytes = b"0041:00112233445566778899AABBCCDDEEFF\n";
        let good_sha = sha256_hex(hex_bytes);
        let good = synthetic_manifest(
            &good_sha,
            "Shinonome Gothic 16",
            "PublicDomain-Shinonome",
            1,
            [6879, 95, 63],
        );
        let forged = good.replace(EXPECTED_INPUT_SHA256[0].1, &"f".repeat(64));
        let err = verify_manifest_bytes(forged.as_bytes(), hex_bytes, &good_sha).unwrap_err();
        assert!(err.contains("inputs[\"full\"] sha256 mismatch"), "{err}");
        // Substring-only licence text (mentions Public Domain but is
        // not the exact structured text) is rejected (CR10-09).
        let loose = good.replace(EXPECTED_MANIFEST_LICENSE_TEXT, "Public Domain");
        let err = verify_manifest_bytes(loose.as_bytes(), hex_bytes, &good_sha).unwrap_err();
        assert!(err.contains("license_text mismatch"), "{err}");
    }
    #[test]
    fn custom_source_selector_and_copyright() {
        assert_eq!(select_source(Some("custom")), Some(Source::Custom));
        assert_eq!(Source::Custom.name(), "custom");
        assert_eq!(
            Source::Custom.copyright(),
            b"Kanji ROM generated from custom font (check licence)"
        );
        // Custom without manifest parses; custom with manifest is
        // rejected at parse level (manifest is Shinonome-only).
        assert_eq!(
            parse_args(&argv(&["prog", "--source", "custom", "in.hex", "out.bin"])),
            Ok((
                "in.hex".to_string(),
                "out.bin".to_string(),
                Source::Custom,
                None,
                false
            ))
        );
        assert_eq!(
            parse_args(&argv(&[
                "prog",
                "--source",
                "custom",
                "--manifest",
                "m.json",
                "in.hex",
                "out.bin"
            ])),
            Err(2)
        );
    }

    #[test]
    fn standard_rom2_filesystem_tree_layout() {
        let mut rom = vec![0xA5; ROM_SIZE];
        let chunk_before = rom[CHUNK_START..CHUNK_START + CHUNK_SIZE as usize].to_vec();
        write_standard_fs(&mut rom);
        let u32_at =
            |offset: usize| u32::from_be_bytes(rom[offset..offset + 4].try_into().unwrap());

        assert_eq!(DISCLABEL_SIZE, CHUNK_START);
        assert_eq!(rom[DL_RECORD_TYPE], DISC_LABEL_RECORD_TYPE);
        assert_eq!(
            &rom[DL_SYNC_BYTES..DL_SYNC_BYTES + DL_SYNC_BYTES_LEN],
            &[VOLUME_SYNC_BYTE; DL_SYNC_BYTES_LEN]
        );
        assert_eq!(rom[DL_VERSION], VOLUME_STRUCTURE_VERSION);
        assert_eq!(rom[DL_FLAGS], 0);
        assert!(rom[DL_COMMENTARY..DL_COMMENTARY + DL_COMMENTARY_SIZE]
            .iter()
            .all(|byte| *byte == 0));
        assert_eq!(&rom[DL_VOLUME_ID..DL_VOLUME_ID + 4], b"ROM2");
        assert!(rom[DL_VOLUME_ID + 4..DL_VOLUME_ID + DL_VOLUME_ID_SIZE]
            .iter()
            .all(|byte| *byte == 0));
        assert_eq!(u32_at(DL_VOLUME_UNIQUE_ID), VOLUME_UNIQUE_ID);
        assert_eq!(u32_at(DL_VOLUME_BLOCK_SIZE), 1);
        assert_eq!(u32_at(DL_VOLUME_BLOCK_COUNT), ROM_SIZE as u32);
        assert_eq!(u32_at(DL_ROOT_UNIQUE_ID), ROOT_UNIQUE_ID);
        assert_eq!(u32_at(DL_ROOT_BLOCK_COUNT), 1);
        assert_eq!(u32_at(DL_ROOT_BLOCK_SIZE), PAGE_SIZE as u32);
        assert_eq!(u32_at(DL_ROOT_LAST_AVATAR), 0);

        let first_page = ROM_SIZE - PAGE_COUNT * PAGE_SIZE;
        assert!(first_page + PAGE_COUNT * PAGE_SIZE <= ROM_SIZE);
        assert!(first_page >= CHUNK_START + CHUNK_SIZE as usize);
        assert_eq!(u32_at(DL_ROOT_AVATARS), first_page as u32);
        for index in 1..DL_ROOT_AVATAR_COUNT {
            assert_eq!(u32_at(DL_ROOT_AVATARS + index * 4), first_page as u32);
        }

        let ids = [
            VOLUME_UNIQUE_ID,
            ROOT_UNIQUE_ID,
            SYSTEM_UNIQUE_ID,
            GRAPHICS_UNIQUE_ID,
            FONTS_UNIQUE_ID,
            FONT_FILE_UNIQUE_ID,
        ];
        for left in 0..ids.len() {
            for right in left + 1..ids.len() {
                assert_ne!(ids[left], ids[right]);
            }
        }

        let names: [&[u8]; PAGE_COUNT] = [b"System", b"Graphics", b"Fonts", b"Kanji16.4"];
        for page in 0..PAGE_COUNT {
            let page_off = first_page + page * PAGE_SIZE;
            assert_eq!(u32_at(page_off + DH_NEXT_BLOCK), u32::MAX);
            assert_eq!(u32_at(page_off + DH_PREV_BLOCK), u32::MAX);
            assert_eq!(u32_at(page_off + DH_FLAGS), 0);
            assert_eq!(
                u32_at(page_off + DH_FIRST_FREE_BYTE),
                (DIRECTORY_HEADER_SIZE + DIRECTORY_RECORD_SIZE) as u32
            );
            assert_eq!(
                u32_at(page_off + DH_FIRST_ENTRY_OFFSET),
                DIRECTORY_HEADER_SIZE as u32
            );

            let record = page_off + DIRECTORY_HEADER_SIZE;
            let is_directory = page < DIRECTORY_COUNT;
            let expected_flags = DIRECTORY_LAST_IN_DIR
                | DIRECTORY_LAST_IN_BLOCK
                | if is_directory {
                    DIRECTORY_LOW_FLAGS
                } else {
                    FILE_LOW_FLAGS
                };
            assert_eq!(u32_at(record + DR_FLAGS), expected_flags);
            assert_eq!(u32_at(record + DR_UNIQUE_ID), ids[page + 2]);
            assert_eq!(
                u32_at(record + DR_TYPE),
                if is_directory {
                    FILE_TYPE_DIRECTORY
                } else {
                    FILE_TYPE_GENERIC
                }
            );
            assert_eq!(
                u32_at(record + DR_BLOCK_SIZE),
                if is_directory { PAGE_SIZE as u32 } else { 1 }
            );
            assert_eq!(
                u32_at(record + DR_BYTE_COUNT),
                if is_directory {
                    PAGE_SIZE as u32
                } else {
                    CHUNK_SIZE
                }
            );
            assert_eq!(
                u32_at(record + DR_BLOCK_COUNT),
                if is_directory { 1 } else { CHUNK_SIZE }
            );
            assert_eq!(u32_at(record + DR_BURST), 1);
            assert_eq!(u32_at(record + DR_GAP), 0);
            let mut expected_name = [0; DR_NAME_SIZE];
            expected_name[..names[page].len()].copy_from_slice(names[page]);
            assert_eq!(
                &rom[record + DR_NAME..record + DR_NAME + DR_NAME_SIZE],
                &expected_name
            );
            assert_eq!(u32_at(record + DR_LAST_AVATAR), 0);
            let expected_avatar = if is_directory {
                (first_page + (page + 1) * PAGE_SIZE) as u32
            } else {
                CHUNK_START as u32
            };
            assert_eq!(u32_at(record + DR_AVATARS), expected_avatar);
            assert!(page_off + PAGE_SIZE <= ROM_SIZE);
        }
        assert_eq!(
            &rom[CHUNK_START..CHUNK_START + CHUNK_SIZE as usize],
            &chunk_before
        );
        assert_eq!(
            parse_args(&argv(&["prog", "--management-header", "in.hex", "out.bin"])),
            Err(2)
        );
    }
}
