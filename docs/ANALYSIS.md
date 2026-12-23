# ROM analysis tool

`tools/bios_inspect.py` is a read-only, offline analysis helper for people
writing a 3DO BIOS, an emulator or Homebrew.  It reads a built ELF
(`build/oss-3do-bios.elf`) and/or the padded boot ROM
(`build/oss-3do-bios.bin`) and reports the image structure: the ELF section
table with VMA/LMA, the ROM layout and usage, SHA-256, the entry point, the
ARM exception vector table, the boot RomTag table, the resident dipir
service table, and the documented memory map.

It uses only the Python standard library and never writes to any file.

## Usage

```sh
# Full human readable report from the ELF
python3 tools/bios_inspect.py build/oss-3do-bios.elf

# The same report as JSON
python3 tools/bios_inspect.py build/oss-3do-bios.elf --json

# Inspect the padded ROM instead
python3 tools/bios_inspect.py build/oss-3do-bios.bin

# Add linker map information
python3 tools/bios_inspect.py build/oss-3do-bios.elf \
    --map build/oss-3do-bios.map

# Compare two builds (either input may be an ELF or a ROM)
python3 tools/bios_inspect.py build/oss-3do-bios.elf \
    --diff /path/to/other.rom

# Verify the parsers on synthetic inputs; no ROM or toolchain needed
python3 tools/bios_inspect.py --selftest
```

Exit status is `0` on success, `1` for an inspection error (unreadable or
malformed input) and `2` for a command line error.

## Inputs

| Input | How it is handled |
| --- | --- |
| ELF | Parsed directly. Only ELF32, big-endian, ARM is accepted. The ROM image is reconstructed from allocated, file-backed sections using their load addresses (LMA), so it matches the `objcopy -O binary` output. |
| ROM | Any byte image, normally the 1 MiB padded ROM. Structure is located through the fixed 3DO anchors (vectors at 0, RomTag table at `0x1000`, resident blob from the RomTag record). |
| `--map MAP` | Optional GNU ld map file. Memory regions and section placement lines are extracted and included in the report. |
| `--diff OTHER` | Optional second ELF or ROM. The primary report is still produced; a diff summary is added. |

An ELF input is reduced to the same 1 MiB ROM image before vectors,
RomTags, dipir and hashing are inspected, so ELF and ROM reports of the
same build agree on those fields.

## What is reported

| Field | Meaning |
| --- | --- |
| `input` | Path, kind (`elf` or `rom`), file size and SHA-256 of the input file. |
| `sha256` | SHA-256 of the reconstructed/padded ROM image (not the ELF file). |
| `entry_point` | ELF `e_entry` for an ELF input, otherwise the target decoded from vector 0. `entry_source` records which. |
| `elf` | ELF header summary, section table (VMA, LMA, size, flags, type) and program headers. `null` for a ROM input. |
| `rom.layout` | Ordered regions covering the image: section/region starts, gaps and trailing padding. |
| `rom.usage` | Data, gap and padding byte counts with the used percentage. |
| `rom.vectors` | The eight ARM exception vectors at address 0. |
| `rom.romtags` | Records of the boot RomTag table at ROM offset `0x1000`. |
| `rom.dipir` | The 11-word dipir service table at DRAM `0x200`. |
| `memory_map` | The documented 3DO address map relevant to the boot ROM. |
| `map` | Parsed linker map, or `null`. |
| `diff` | Diff summary, or `null`. |

### Section table

Every ELF section is listed with its index (matching the ELF), name, type,
flags, VMA (`sh_addr`), LMA and file offset/size.  The LMA is derived from
the `PT_LOAD` program header that contains the section (file offset first,
then virtual address for `NOBITS`), which is why `.resident` shows a VMA of
`0x200` and an LMA inside the ROM.  Flags use the usual `readelf` letters
(`W`, `A`, `X`, ...).

### ROM layout and usage

For an ELF input the layout is exact: one `data` entry per allocated
section that contributes bytes to the ROM, a `gap` entry between sections,
and one `padding` entry at the end.  Usage is then:

```
data    = sum of contributing section sizes
gap     = zero-filled space between sections (alignment/reserved areas)
padding = ROM size - end of the last section
```

For a ROM-only input the section table is unavailable, so the layout is
approximate. Known anchors (vector table, RomTag table, resident blob) are
labelled, and the remaining used span is split into content and zero runs of
at least 256 bytes (`GAP_MIN`); approximate entries are marked `~` in text
and `approx: true` in JSON.  Usage for a ROM input counts bytes instead:

```
data    = nonzero bytes in the used span
gap     = zero bytes in the used span
padding = ROM size - used span
```

The used span ends at the last nonzero byte.  This is why the raw-ROM data
figure is smaller than the ELF section-content figure: zeros inside real
code or data count as gaps when only the ROM image is available.  The
`basis` field (`elf-sections` or `rom-content`) always says which accounting
was used.

### Exception vectors

The eight words at `0x00000000` are decoded as ARM instructions:

* `b`/`bl` (with condition suffix): target = `address + 8 + sign_extend(imm24 << 2)`;
* `ldr pc, [pc, #-4]`: the following word is the load target and is marked
  as a literal;
* `mov pc, lr`, `subs pc, lr, #4`, `bx`;
* zero words are reported as `unused`, anything else as `data/other`.

The reset vector of the current build is `ldr pc, [pc, #-4]` followed by
the `rom_launcher` address, so the vectors after index 0 are still zero
until the C code installs the runtime table in DRAM.

### RomTag table

The table starts at ROM offset `0x1000`.  Each 32-byte record is decoded as:

| Word | Field |
| --- | --- |
| `+0` | byte 0 subsystem, byte 1 type, byte 2 version, byte 3 revision |
| `+4` | flags |
| `+8` | offset (relative to the `0x1000` table block) |
| `+12` | size |
| `+16` | type-specific word (for `ROM_DIPIR`, the DRAM destination) |
| `+20..+28` | three reserved words |

A record whose subsystem byte is zero terminates the table.  `target_offset`
is `0x1000 + offset`, which makes the resident blob location and the
kernel placeholder directly visible.  Known names are attached to subsystem
`0x10` (`ROM_DIPIR` type `0x20`, `ROM_KERNEL_CD` type `0x31`).

### dipir service table

The 11 words at DRAM `0x200` are read from the `.resident` section for an
ELF input, or from the `ROM_DIPIR` RomTag target for a ROM input.  Each word
is decoded as an ARM branch relative to its own address (target =
`address + 8 + sign_extend(imm24 << 2)`) or reported as a literal.  The
service name for each index comes from `docs/BOOT.md`; index 6 is the entry
count literal (`11`).

### Memory map

The map lists the fixed and runtime regions relevant to this ROM:

* ROM at `0x03000000`, 1 MiB, also aliased at address 0 until the overlay is
  released;
* DRAM at `0x00000000`, 1 MiB to 8 MiB decoded at reset (`DRAM_top`);
* the resident low page `0x00000000..0x00010000`;
* component staging at `0xA0000` up to `DRAM_top - 0x14000`;
* the banked stack reserve `DRAM_top - 0x14000..DRAM_top`.

Because `DRAM_top` is a runtime value, entries may carry `start_expr`,
`end_expr` or `size_expr` strings instead of numbers; numeric fields are
`null` when they only exist at runtime.

## JSON schema

`--json` prints one object.  Addresses and sizes are integers (use any
formatter to show them in hex); text mode formats them as hex.  A reduced
example:

```json
{
  "tool": "bios_inspect",
  "schema": 1,
  "input": {"path": "build/oss-3do-bios.elf", "kind": "elf",
            "file_size": 101744, "file_sha256": "8a07..."},
  "sha256": "f6e3...",
  "entry_point": 50331648,
  "entry_source": "ELF header",
  "elf": {
    "header": {"class": "ELF32", "endian": "big", "machine": "ARM",
               "type": "EXEC", "entry": 50331648, "flags": 83886592},
    "sections": [
      {"index": 6, "name": ".resident", "type": "PROGBITS",
       "flags": "AX", "vma": 512, "lma": 50361868,
       "offset": 37376, "size": 340}
    ],
    "segments": [
      {"index": 2, "type": "LOAD", "offset": 37376,
       "vaddr": 512, "paddr": 50361868, "filesz": 340, "memsz": 340}
    ]
  },
  "rom": {
    "size": 1048576, "expected_size": 1048576, "size_matches": true,
    "layout_basis": "elf-sections",
    "layout": [
      {"kind": "data", "start": 0, "end": 8, "size": 8,
       "approx": false, "name": ".boot"},
      {"kind": "gap", "start": 8, "end": 4096, "size": 4088,
       "approx": false},
      {"kind": "padding", "start": 30560, "end": 1048576, "size": 1018016,
       "approx": false}
    ],
    "usage": {"basis": "elf-sections", "data_bytes": 22472,
              "gap_bytes": 8088, "padding_bytes": 1018016,
              "used_bytes": 30560, "total_bytes": 1048576,
              "percent_used": 2.91},
    "vectors": [
      {"index": 0, "name": "reset", "address": 0, "word": 3844075524,
       "kind": "load-pc", "mnemonic": "ldr pc, [pc, #-4]",
       "literal": 50350348, "target": 50350348}
    ],
    "romtags": {
      "block_offset": 4096,
      "records": [
        {"index": 0, "offset": 4096, "subsystem": 16, "type": 32,
         "version": 0, "revision": 0, "flags": 0,
         "offset_field": 26124, "size": 340, "extra": 512,
         "target_offset": 30220}
      ],
      "terminator": {"present": true, "offset": 4160},
      "end_offset": 4192, "truncated": false
    },
    "dipir": {
      "source": ".resident section", "section": ".resident",
      "table_addr": 512, "rom_offset": 30220, "blob_size": 340,
      "entries": [
        {"index": 0, "address": 512, "word": 3925868553,
         "kind": "branch", "mnemonic": "b", "target": 556,
         "service": "dipir entry"},
        {"index": 6, "address": 536, "word": 11,
         "kind": "literal", "value": 11, "service": "entry count"}
      ]
    }
  },
  "memory_map": [
    {"name": "ROM", "kind": "rom", "start": 50331648, "end": 51380224,
     "size": 1048576, "start_expr": null, "end_expr": null,
     "size_expr": null, "note": "..."}
  ],
  "map": null,
  "diff": null
}
```

The full objects contain the same fields for every section, vector, tag,
dipir entry and memory region; the example is abbreviated with `...`.

## Diff mode

`--diff OTHER` compares the canonical ROM images of the two inputs:

* SHA-256 equality and ROM sizes;
* exact usage figures for each side plus deltas; `basis_equal` says whether
  the deltas are meaningful (an ELF and a raw ROM use different bases);
* section comparison (changed/added/removed/unchanged) when both inputs are
  ELFs, keyed by section name with VMA/LMA/size/content SHA-256;
* contiguous differing byte ranges (offset, length, hex preview of each
  side, truncated flag), capped at 64 ranges.

A size mismatch is reported as a trailing range so a truncated ROM is not
silently treated as identical.

## Selftest

`--selftest` builds a small synthetic ELF32 big-endian file in memory with
`.boot`, `.romtags`, `.text` and `.resident` sections, then checks the ELF
parser, LMA mapping, ROM image reconstruction, RomTag parsing, dipir
decoding, vector decoding, layout/usage accounting, raw-ROM layout, diff
mode (including a size mismatch and an ELF section diff) and JSON
serialisation.  It needs no ROM, toolchain or files and prints one line per
group plus the total check count.

## Limitations and gaps

* Only big-endian ELF32 ARM is supported; that is what this ROM is.
* A raw ROM cannot provide a section table, so its layout and data/gap
  split are approximate; use the ELF when exact accounting matters.
* The vector decoder covers the ARMv3 forms used here; unrecognised words
  are reported as `data/other` rather than disassembled.
* RomTag offsets are interpreted as relative to the `0x1000` table block,
  matching this boot ROM's contract; disc RomTag offsets (sectors relative
  to the disc table block) are a different structure and are not handled by
  this tool.
* The dipir decoder reports branch targets numerically; it does not resolve
  ELF symbols to function names.
* The memory map is the documented static map; DRAM size and therefore the
  staging capacity and stack reserve start are runtime values.
