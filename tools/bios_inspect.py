#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Offline analysis support for the oss-3do-bios boot ROM.

Reads a built ELF (build/oss-3do-bios.elf) and/or the padded ROM
(build/oss-3do-bios.bin) and prints a structural report: ELF section
table with VMA/LMA, ROM layout and usage, SHA-256, entry point, the ARM
exception vector table, the boot RomTag table, the resident dipir service
table and the documented memory map.

Only the Python standard library is used and no file is ever written.
--json emits the same report as machine readable JSON, --map adds linker
map information, --diff compares two ROM builds and --selftest exercises
the parsers on small synthetic inputs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import struct
import sys
from pathlib import Path

# ---------------------------------------------------------------------------
# Hardware and image constants (see docs/BOOT.md and ld/rom.ld)
# ---------------------------------------------------------------------------

ROM_BASE = 0x03000000
ROM_SIZE = 1 << 20
DRAM_BASE = 0x00000000
STAGING_ADDR = 0x000A0000
LOADER_STACK_RESERVE = 0x00014000
RESIDENT_ADDR = 0x00000200
RESIDENT_PAGE_END = 0x00010000
TAG_BLOCK = 0x00001000
DIPIR_WORDS = 11
VECTOR_COUNT = 8
GAP_MIN = 0x100  # raw ROM: zero runs at least this long are reported as gaps

ELF_MAGIC = b"\x7fELF"
ELFCLASS32 = 1
ELFDATA2MSB = 2
EM_ARM = 40
PT_LOAD = 1
SHT_PROGBITS = 1
SHT_NOBITS = 8
SHF_WRITE = 0x1
SHF_ALLOC = 0x2
SHF_EXECINSTR = 0x4

SECTION_TYPES = {
    0: "NULL", 1: "PROGBITS", 2: "SYMTAB", 3: "STRTAB", 4: "RELA",
    5: "HASH", 6: "DYNAMIC", 7: "NOTE", 8: "NOBITS", 9: "REL",
    10: "SHLIB", 11: "DYNSYM", 14: "INIT_ARRAY", 15: "FINI_ARRAY",
    16: "PREINIT_ARRAY", 17: "GROUP", 18: "SYMTAB_SHNDX",
}
SECTION_FLAGS = [
    (SHF_WRITE, "W"), (SHF_ALLOC, "A"), (SHF_EXECINSTR, "X"),
    (0x10, "M"), (0x20, "S"), (0x40, "I"), (0x80, "L"),
    (0x100, "O"), (0x200, "G"), (0x400, "T"),
]
PROGRAM_TYPES = {0: "NULL", 1: "LOAD", 2: "DYNAMIC", 3: "INTERP",
                 4: "NOTE", 6: "PHDR", 7: "TLS", 0x6474E550: "GNU_EH_FRAME",
                 0x6474E551: "GNU_STACK", 0x6474E552: "GNU_RELRO"}
ELF_TYPES = {0: "NONE", 1: "REL", 2: "EXEC", 3: "DYN", 4: "CORE"}
ELF_MACHINES = {40: "ARM"}

VECTOR_NAMES = ["reset", "undef", "swi", "pabt", "dabt", "addr", "irq", "fiq"]
COND_NAMES = ["eq", "ne", "cs", "cc", "mi", "pl", "vs", "vc",
              "hi", "ls", "ge", "lt", "gt", "le", "", "nv"]

DIPIR_SERVICES = [
    "dipir entry", "RSA check", "gen RSA check", "query ROM sysinfo",
    "set ROM sysinfo", "sector ECC", "entry count", "open ROM file",
    "read ROM file", "close ROM file", "disc OS version",
]

ROMTAG_SUBSYSTEMS = {0x10: "boot ROM"}
ROMTAG_TYPES = {(0x10, 0x20): "ROM_DIPIR", (0x10, 0x31): "ROM_KERNEL_CD"}


class InspectError(Exception):
    """A malformed or unsupported input."""


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def be32(data: bytes, offset: int, what: str = "word") -> int:
    if offset < 0 or offset + 4 > len(data):
        raise InspectError(f"{what} at 0x{offset:x} is outside the input")
    return struct.unpack_from(">I", data, offset)[0]


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def c_string(data: bytes, offset: int) -> str:
    if offset < 0 or offset >= len(data):
        return ""
    end = data.find(b"\0", offset)
    if end < 0:
        end = len(data)
    return data[offset:end].decode("utf-8", "replace")


def section_flags_name(flags: int) -> str:
    return "".join(letter for bit, letter in SECTION_FLAGS if flags & bit)


def type_name(table: dict, value: int) -> str:
    return table.get(value, f"0x{value:x}")


# ---------------------------------------------------------------------------
# Minimal ELF32 big-endian parser
# ---------------------------------------------------------------------------

def parse_elf(data: bytes) -> dict:
    if len(data) < 52:
        raise InspectError("ELF input is shorter than the 52-byte ELF32 header")
    if data[:4] != ELF_MAGIC:
        raise InspectError("not an ELF file (bad magic)")
    ei_class, ei_data = data[4], data[5]
    if ei_class != ELFCLASS32:
        raise InspectError("only ELF32 is supported")
    if ei_data != ELFDATA2MSB:
        raise InspectError("only big-endian ELF is supported")

    (e_type, e_machine, e_version, e_entry, e_phoff, e_shoff, e_flags,
     e_ehsize, e_phentsize, e_phnum, e_shentsize, e_shnum,
     e_shstrndx) = struct.unpack_from(">HHIIIIIHHHHHH", data, 16)

    if e_machine != EM_ARM:
        raise InspectError(
            f"ELF machine {type_name(ELF_MACHINES, e_machine)} is not ARM")
    if e_shnum and e_shentsize < 40:
        raise InspectError(f"unsupported section header size {e_shentsize}")
    if e_phnum and e_phentsize < 32:
        raise InspectError(f"unsupported program header size {e_phentsize}")
    if e_shnum and (e_shoff + e_shnum * e_shentsize > len(data)):
        raise InspectError("section header table is outside the file")
    if e_phnum and (e_phoff + e_phnum * e_phentsize > len(data)):
        raise InspectError("program header table is outside the file")

    segments = []
    for i in range(e_phnum):
        off = e_phoff + i * e_phentsize
        (p_type, p_offset, p_vaddr, p_paddr, p_filesz, p_memsz,
         p_flags, p_align) = struct.unpack_from(">IIIIIIII", data, off)
        segments.append({
            "index": i,
            "type": type_name(PROGRAM_TYPES, p_type),
            "type_id": p_type,
            "offset": p_offset,
            "vaddr": p_vaddr,
            "paddr": p_paddr,
            "filesz": p_filesz,
            "memsz": p_memsz,
            "flags": p_flags,
            "align": p_align,
        })

    raw_sections = []
    for i in range(e_shnum):
        off = e_shoff + i * e_shentsize
        (sh_name, sh_type, sh_flags, sh_addr, sh_offset, sh_size, sh_link,
         sh_info, sh_addralign, sh_entsize) = struct.unpack_from(
             ">IIIIIIIIII", data, off)
        raw_sections.append({
            "index": i,
            "name_offset": sh_name,
            "type_id": sh_type,
            "flags_id": sh_flags,
            "addr": sh_addr,
            "offset": sh_offset,
            "size": sh_size,
            "link": sh_link,
            "info": sh_info,
            "addralign": sh_addralign,
            "entsize": sh_entsize,
        })

    strtab = b""
    if 0 <= e_shstrndx < len(raw_sections):
        sh = raw_sections[e_shstrndx]
        if sh["offset"] + sh["size"] <= len(data):
            strtab = data[sh["offset"]:sh["offset"] + sh["size"]]

    sections = []
    section_data = {}
    for sh in raw_sections:
        sec = {
            "index": sh["index"],
            "name": c_string(strtab, sh["name_offset"]),
            "type_id": sh["type_id"],
            "type": type_name(SECTION_TYPES, sh["type_id"]),
            "flags_id": sh["flags_id"],
            "flags": section_flags_name(sh["flags_id"]),
            "vma": sh["addr"],
            "lma": None,
            "offset": sh["offset"],
            "size": sh["size"],
            "addralign": sh["addralign"],
            "entsize": sh["entsize"],
        }
        if (sh["type_id"] != SHT_NOBITS and sh["size"]
                and sh["offset"] + sh["size"] <= len(data)):
            section_data[sh["index"]] = data[sh["offset"]:sh["offset"] + sh["size"]]
        sections.append(sec)

    for sec in sections:
        sec["lma"] = section_lma(sec, segments, data)

    return {
        "header": {
            "class": "ELF32",
            "endian": "big",
            "type": type_name(ELF_TYPES, e_type),
            "type_id": e_type,
            "machine": type_name(ELF_MACHINES, e_machine),
            "machine_id": e_machine,
            "entry": e_entry,
            "flags": e_flags,
            "phoff": e_phoff,
            "shoff": e_shoff,
            "shstrndx": e_shstrndx,
        },
        "segments": segments,
        "sections": sections,
        "section_data": section_data,
    }


def section_lma(sec: dict, segments: list, data: bytes) -> int | None:
    """Load address of a section, derived from the PT_LOAD segment that
    contains it (file offset first, then virtual address for NOBITS)."""
    if sec["index"] == 0:
        return None
    for seg in segments:
        if seg["type_id"] != PT_LOAD:
            continue
        if (sec["type_id"] != SHT_NOBITS and sec["size"]
                and sec["offset"] >= seg["offset"]
                and sec["offset"] + sec["size"] <= seg["offset"] + seg["filesz"]):
            return seg["paddr"] + (sec["offset"] - seg["offset"])
    for seg in segments:
        if seg["type_id"] != PT_LOAD:
            continue
        if (seg["memsz"]
                and seg["vaddr"] <= sec["vma"] < seg["vaddr"] + seg["memsz"]):
            return seg["paddr"] + (sec["vma"] - seg["vaddr"])
    if ROM_BASE <= sec["vma"] < ROM_BASE + ROM_SIZE:
        return sec["vma"]
    return None


def public_elf(elf: dict) -> dict:
    """The ELF summary without internal section payloads."""
    return {
        "header": elf["header"],
        "sections": elf["sections"],
        "segments": elf["segments"],
    }


# ---------------------------------------------------------------------------
# ROM image from the ELF
# ---------------------------------------------------------------------------

def rom_sections(elf: dict) -> list:
    """Allocated, file-backed sections whose load address is in the ROM."""
    out = []
    for sec in elf["sections"]:
        if sec["type_id"] == SHT_NOBITS or sec["size"] == 0:
            continue
        if not (sec["flags_id"] & SHF_ALLOC):
            continue
        if sec["lma"] is None:
            continue
        if not (ROM_BASE <= sec["lma"] < ROM_BASE + ROM_SIZE):
            continue
        out.append(sec)
    return sorted(out, key=lambda s: s["lma"])


def rom_image_from_elf(elf: dict, size: int = ROM_SIZE) -> bytes:
    image = bytearray(size)
    placed = []
    for sec in rom_sections(elf):
        start = sec["lma"] - ROM_BASE
        end = start + sec["size"]
        if end > size:
            raise InspectError(
                f"section {sec['name']} ends at ROM offset 0x{end:x}, "
                f"beyond the {size}-byte image")
        for prev in placed:
            if start < prev[1] and prev[0] < end:
                raise InspectError(
                    f"ROM sections {prev[2]} and {sec['name']} overlap")
        payload = elf["section_data"].get(sec["index"])
        if payload is None or len(payload) != sec["size"]:
            raise InspectError(f"section {sec['name']} has no complete payload")
        image[start:end] = payload
        placed.append((start, end, sec["name"]))
    return bytes(image)


# ---------------------------------------------------------------------------
# Layout and usage
# ---------------------------------------------------------------------------

def make_layout_entry(kind: str, start: int, end: int, name: str | None = None,
                      approx: bool = False) -> dict:
    entry = {"kind": kind, "start": start, "end": end, "size": end - start,
             "approx": approx}
    if name:
        entry["name"] = name
    return entry


def usage_from_layout(layout: list, total: int, basis: str) -> dict:
    data = sum(e["size"] for e in layout if e["kind"] == "data")
    gap = sum(e["size"] for e in layout if e["kind"] == "gap")
    padding = sum(e["size"] for e in layout if e["kind"] == "padding")
    used = data + gap
    return {
        "basis": basis,
        "data_bytes": data,
        "gap_bytes": gap,
        "padding_bytes": padding,
        "used_bytes": used,
        "total_bytes": total,
        "percent_used": round(used * 100.0 / total, 2) if total else 0.0,
    }


def elf_layout(elf: dict, total: int = ROM_SIZE) -> tuple:
    layout = []
    cursor = 0
    for sec in rom_sections(elf):
        start = sec["lma"] - ROM_BASE
        end = start + sec["size"]
        if start > cursor:
            layout.append(make_layout_entry("gap", cursor, start))
        layout.append(make_layout_entry("data", start, end, sec["name"]))
        cursor = end
    if cursor < total:
        layout.append(make_layout_entry("padding", cursor, total))
    return layout, usage_from_layout(layout, total, "elf-sections")


def _runs(data: bytes, start: int, end: int) -> list:
    runs = []
    i = start
    while i < end:
        zero = data[i] == 0
        j = i + 1
        while j < end and (data[j] == 0) == zero:
            j += 1
        runs.append((i, j, zero))
        i = j
    return runs


def _append_content_scan(layout: list, data: bytes, start: int, end: int) -> None:
    """Split a region into content and long zero runs (approximate)."""
    for rstart, rend, zero in _runs(data, start, end):
        if zero and rend - rstart >= GAP_MIN:
            layout.append(make_layout_entry("gap", rstart, rend, approx=True))
        elif layout and layout[-1]["kind"] == "data" and layout[-1]["approx"] \
                and layout[-1]["end"] == rstart:
            layout[-1]["end"] = rend
            layout[-1]["size"] = rend - layout[-1]["start"]
        else:
            layout.append(make_layout_entry("data", rstart, rend, approx=True))


def rom_layout(rom: bytes, tags: dict, dipir: dict | None) -> tuple:
    """Approximate layout for a raw ROM: known anchors plus content scan."""
    used_end = 0
    for i in range(len(rom) - 1, -1, -1):
        if rom[i]:
            used_end = i + 1
            break

    anchors = []
    if used_end:
        anchors.append(("vectors", 0, min(0x20, used_end)))
    if tags["records"] and TAG_BLOCK < used_end:
        anchors.append(("romtag_table", TAG_BLOCK,
                        min(tags["end_offset"], used_end)))
    if dipir and dipir.get("rom_offset") is not None:
        start = dipir["rom_offset"]
        end = min(start + (dipir.get("blob_size") or dipir["size"]), used_end)
        if start < end:
            anchors.append(("resident", start, end))
    anchors.sort(key=lambda a: a[1])

    clean = []
    for name, start, end in anchors:
        if start >= end:
            continue
        if clean and start < clean[-1][2]:
            continue  # overlapping anchor: keep the first one
        clean.append((name, start, end))

    layout = []
    cursor = 0
    for name, start, end in clean:
        if start > cursor:
            _append_content_scan(layout, rom, cursor, start)
        layout.append(make_layout_entry("data", start, end, name))
        cursor = end
    if cursor < used_end:
        _append_content_scan(layout, rom, cursor, used_end)
    if used_end < len(rom):
        layout.append(make_layout_entry("padding", used_end, len(rom)))

    usage = usage_from_layout(layout, len(rom), "rom-content")
    # For a raw ROM "data" is the nonzero byte count, not section content.
    nonzero = sum(1 for b in rom[:used_end] if b)
    usage["data_bytes"] = nonzero
    usage["gap_bytes"] = used_end - nonzero
    usage["nonzero_bytes"] = nonzero
    return layout, usage


# ---------------------------------------------------------------------------
# Exception vectors
# ---------------------------------------------------------------------------

def decode_branch(word: int, address: int) -> dict | None:
    if (word >> 28) == 0xF:
        return None
    if (word & 0x0E000000) != 0x0A000000:
        return None
    cond = word >> 28
    link = bool(word & 0x01000000)
    imm = word & 0x00FFFFFF
    if imm & 0x00800000:
        imm -= 0x01000000
    target = (address + 8 + (imm << 2)) & 0xFFFFFFFF
    return {
        "kind": "branch",
        "mnemonic": ("bl" if link else "b") + COND_NAMES[cond],
        "condition": COND_NAMES[cond] or "al",
        "link": link,
        "target": target,
    }


def decode_vector_word(word: int, address: int, next_word: int | None) -> dict:
    branch = decode_branch(word, address)
    if branch:
        return branch
    if word == 0:
        return {"kind": "unused", "mnemonic": "(zero)"}
    if word == 0xE51FF004:  # ldr pc, [pc, #-4]
        out = {"kind": "load-pc", "mnemonic": "ldr pc, [pc, #-4]"}
        if next_word is not None:
            out["literal"] = next_word
            out["target"] = next_word
        return out
    if (word & 0x0FFFFFFF) == 0x01A0F00E:  # mov pc, lr
        return {"kind": "mov-pc", "mnemonic": "mov pc, lr"}
    if (word & 0x0FFFFFFF) == 0x025EF004:  # subs pc, lr, #4
        return {"kind": "subs-pc", "mnemonic": "subs pc, lr, #4"}
    if (word & 0x0FFFFFF0) == 0x012FFF10:  # bx rm
        return {"kind": "bx", "mnemonic": "bx"}
    return {"kind": "data", "mnemonic": "data/other"}


def decode_vectors(rom: bytes) -> list:
    vectors = []
    for i in range(VECTOR_COUNT):
        address = i * 4
        if address + 4 > len(rom):
            break
        word = be32(rom, address)
        next_word = be32(rom, address + 4) if address + 8 <= len(rom) else None
        entry = {"index": i, "name": VECTOR_NAMES[i], "address": address,
                 "word": word}
        entry.update(decode_vector_word(word, address, next_word))
        if i and vectors[i - 1].get("kind") == "load-pc":
            entry = {"index": i, "name": VECTOR_NAMES[i], "address": address,
                     "word": word, "kind": "literal", "mnemonic": "(literal)",
                     "value": word,
                     "referenced_by": VECTOR_NAMES[i - 1]}
        vectors.append(entry)
    return vectors


# ---------------------------------------------------------------------------
# RomTag table
# ---------------------------------------------------------------------------

def parse_romtags(rom: bytes, block: int = TAG_BLOCK, max_records: int = 128) -> dict:
    result = {
        "block_offset": block,
        "records": [],
        "terminator": {"present": False, "offset": None},
        "end_offset": block,
        "truncated": False,
    }
    if len(rom) < block + 32:
        result["truncated"] = True
        return result
    limit = min(len(rom), block + 0x1000)
    off = block
    while off + 32 <= limit and len(result["records"]) < max_records:
        first = be32(rom, off)
        subsystem = (first >> 24) & 0xFF
        if subsystem == 0:
            result["terminator"] = {"present": True, "offset": off}
            result["end_offset"] = min(off + 32, len(rom))
            return result
        rtype = (first >> 16) & 0xFF
        rec = {
            "index": len(result["records"]),
            "offset": off,
            "subsystem": subsystem,
            "subsystem_name": ROMTAG_SUBSYSTEMS.get(subsystem),
            "type": rtype,
            "type_name": ROMTAG_TYPES.get((subsystem, rtype)),
            "version": (first >> 8) & 0xFF,
            "revision": first & 0xFF,
            "flags": be32(rom, off + 4),
            "offset_field": be32(rom, off + 8),
            "size": be32(rom, off + 12),
            "extra": be32(rom, off + 16),
            "reserved": [be32(rom, off + 20), be32(rom, off + 24),
                         be32(rom, off + 28)],
        }
        rec["target_offset"] = block + rec["offset_field"]
        result["records"].append(rec)
        off += 32
    result["end_offset"] = off
    result["truncated"] = True  # no terminator was found
    return result


# ---------------------------------------------------------------------------
# dipir service table
# ---------------------------------------------------------------------------

def dipir_from_elf(elf: dict) -> dict | None:
    for sec in elf["sections"]:
        if sec["name"] != ".resident" or sec["size"] < 4 * DIPIR_WORDS:
            continue
        payload = elf["section_data"].get(sec["index"])
        if payload is None:
            continue
        table_addr = RESIDENT_ADDR
        if not (sec["vma"] <= table_addr
                and table_addr + 4 * DIPIR_WORDS <= sec["vma"] + sec["size"]):
            continue
        rel = table_addr - sec["vma"]
        return {
            "source": ".resident section",
            "section": ".resident",
            "table_addr": table_addr,
            "section_vma": sec["vma"],
            "section_lma": sec["lma"],
            "rom_offset": (sec["lma"] + rel - ROM_BASE
                           if sec["lma"] is not None
                           and sec["lma"] >= ROM_BASE
                           else None),
            "file_offset": sec["offset"] + rel,
            "size": 4 * DIPIR_WORDS,
            "blob_size": sec["size"],
            "data": payload[rel:rel + 4 * DIPIR_WORDS],
        }
    return None


def dipir_from_rom(rom: bytes, tags: dict) -> dict | None:
    for rec in tags["records"]:
        if rec["subsystem"] == 0x10 and rec["type"] == 0x20:
            start = rec["target_offset"]
            size = min(rec["size"], 4 * DIPIR_WORDS)
            if start + size > len(rom):
                return None
            return {
                "source": "RomTag ROM_DIPIR record",
                "section": None,
                "table_addr": rec["extra"] or RESIDENT_ADDR,
                "section_vma": rec["extra"] or RESIDENT_ADDR,
                "section_lma": start,
                "rom_offset": start,
                "file_offset": start,
                "size": size,
                "blob_size": rec["size"],
                "data": rom[start:start + size],
            }
    return None


def decode_dipir(source: dict) -> dict:
    data = source["data"]
    table = source["table_addr"]
    entries = []
    for i in range(min(DIPIR_WORDS, len(data) // 4)):
        word = be32(data, i * 4)
        address = table + i * 4
        entry = {
            "index": i,
            "address": address,
            "word": word,
            "service": DIPIR_SERVICES[i] if i < len(DIPIR_SERVICES) else None,
        }
        branch = decode_branch(word, address)
        if branch:
            entry.update({"kind": "branch", "mnemonic": branch["mnemonic"],
                          "target": branch["target"]})
        else:
            entry.update({"kind": "literal", "mnemonic": "(literal)",
                          "value": word})
        entries.append(entry)
    return {
        "source": source["source"],
        "section": source["section"],
        "table_addr": table,
        "section_vma": source["section_vma"],
        "section_lma": source["section_lma"],
        "rom_offset": source["rom_offset"],
        "file_offset": source["file_offset"],
        "size": len(entries) * 4,
        "blob_size": source.get("blob_size"),
        "entries": entries,
    }


# ---------------------------------------------------------------------------
# Memory map
# ---------------------------------------------------------------------------

def memory_map() -> list:
    return [
        {
            "name": "ROM",
            "kind": "rom",
            "start": ROM_BASE,
            "end": ROM_BASE + ROM_SIZE,
            "size": ROM_SIZE,
            "start_expr": None,
            "end_expr": None,
            "size_expr": None,
            "note": "1 MiB boot ROM; also aliased at 0 until the overlay is released",
        },
        {
            "name": "DRAM",
            "kind": "ram",
            "start": DRAM_BASE,
            "end": None,
            "size": None,
            "start_expr": None,
            "end_expr": "DRAM_top",
            "size_expr": "1 MiB..8 MiB (decoded from MADAM MSYS at reset)",
            "note": "main memory; DRAM_top is the decoded size",
        },
        {
            "name": "resident low page",
            "kind": "ram",
            "start": 0,
            "end": RESIDENT_PAGE_END,
            "size": RESIDENT_PAGE_END,
            "start_expr": None,
            "end_expr": None,
            "size_expr": None,
            "note": "vectors, boot cells, dipir table at 0x200, boot log at 0x3000",
        },
        {
            "name": "component staging",
            "kind": "ram",
            "start": STAGING_ADDR,
            "end": None,
            "size": None,
            "start_expr": None,
            "end_expr": "DRAM_top - 0x14000",
            "size_expr": "DRAM_top - 0x14000 - 0xA0000",
            "note": "disc OS components are read here before being copied",
        },
        {
            "name": "stack reserve",
            "kind": "reserve",
            "start": None,
            "end": None,
            "size": LOADER_STACK_RESERVE,
            "start_expr": "DRAM_top - 0x14000",
            "end_expr": "DRAM_top",
            "size_expr": None,
            "note": "FIQ/IRQ/ABT/UND stacks below the top, SVC at DRAM_top - 16",
        },
    ]


# ---------------------------------------------------------------------------
# Optional linker map
# ---------------------------------------------------------------------------

MAP_REGION_RE = re.compile(
    r"^(\S+)\s+0x([0-9a-fA-F]+)\s+0x([0-9a-fA-F]+)\s*(\S*)$")
MAP_SECTION_RE = re.compile(
    r"^(\.[\w.$]+)\s+0x([0-9a-fA-F]+)\s+0x([0-9a-fA-F]+)"
    r"(?:\s+load address 0x([0-9a-fA-F]+))?")


def parse_map_file(path: str) -> dict:
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise InspectError(f"cannot read map file {path}: {exc}") from exc

    regions = []
    sections = []
    seen = set()
    in_memory = False
    for line in text.splitlines():
        if line.startswith("Memory Configuration"):
            in_memory = True
            continue
        if in_memory and line.startswith("Linker script"):
            in_memory = False
        if in_memory:
            m = MAP_REGION_RE.match(line)
            if m and m.group(1) not in ("Name", "*default*"):
                region = {
                    "name": m.group(1),
                    "origin": int(m.group(2), 16),
                    "length": int(m.group(3), 16),
                    "attributes": m.group(4),
                }
                key = (region["name"], region["origin"], region["length"])
                if key not in seen:
                    seen.add(key)
                    regions.append(region)
            continue
        m = MAP_SECTION_RE.match(line)
        if m:
            name = m.group(1)
            addr = int(m.group(2), 16)
            size = int(m.group(3), 16)
            lma = int(m.group(4), 16) if m.group(4) else None
            key = (name, addr, size, lma)
            if key not in seen:
                seen.add(key)
                sections.append({"name": name, "addr": addr, "size": size,
                                 "lma": lma})
    return {"path": path, "memory_regions": regions, "sections": sections}


# ---------------------------------------------------------------------------
# Input loading and report assembly
# ---------------------------------------------------------------------------

def load_input(path: str) -> dict:
    try:
        data = Path(path).read_bytes()
    except OSError as exc:
        raise InspectError(f"cannot read {path}: {exc}") from exc
    if data[:4] == ELF_MAGIC:
        elf = parse_elf(data)
        rom = rom_image_from_elf(elf)
        kind = "elf"
    else:
        elf = None
        rom = data
        kind = "rom"
    return {
        "path": path,
        "kind": kind,
        "file_size": len(data),
        "file_sha256": sha256_hex(data),
        "elf": elf,
        "rom": rom,
    }


def effective_entry(src: dict, vectors: list) -> int | None:
    if src["elf"]:
        return src["elf"]["header"]["entry"]
    # The reset vector is vector 0; later vectors are not entry points.
    # None means "unknown": address 0 is a valid reset entry, so it cannot
    # double as the unknown marker.
    if vectors and vectors[0].get("target") is not None:
        return vectors[0]["target"]
    return None


def build_report(path: str, map_path: str | None = None,
                 diff_path: str | None = None) -> dict:
    src = load_input(path)
    rom = src["rom"]
    elf = src["elf"]

    vectors = decode_vectors(rom)
    tags = parse_romtags(rom)

    if elf:
        dipir_source = dipir_from_elf(elf)
    else:
        dipir_source = None
    if dipir_source is None:
        dipir_source = dipir_from_rom(rom, tags)
    dipir = decode_dipir(dipir_source) if dipir_source else None

    if elf:
        layout, usage = elf_layout(elf, len(rom))
        layout_basis = "elf-sections"
    else:
        layout, usage = rom_layout(rom, tags, dipir)
        layout_basis = "rom-content"

    entry = effective_entry(src, vectors)

    report = {
        "tool": "bios_inspect",
        "schema": 1,
        "input": {
            "path": src["path"],
            "kind": src["kind"],
            "file_size": src["file_size"],
            "file_sha256": src["file_sha256"],
        },
        "sha256": sha256_hex(rom),
        "entry_point": entry,
        "entry_source": ("ELF header" if elf else
                         "vector[0]" if entry is not None else "unknown"),
        "elf": public_elf(elf) if elf else None,
        "rom": {
            "size": len(rom),
            "expected_size": ROM_SIZE,
            "size_matches": len(rom) == ROM_SIZE,
            "layout_basis": layout_basis,
            "layout": layout,
            "usage": usage,
            "vectors": vectors,
            "romtags": tags,
            "dipir": dipir,
        },
        "memory_map": memory_map(),
        "map": parse_map_file(map_path) if map_path else None,
        "diff": None,
    }
    if diff_path:
        other = load_input(diff_path)
        report["diff"] = diff_inputs(src, other)
    return report


# ---------------------------------------------------------------------------
# Diff mode
# ---------------------------------------------------------------------------

MAX_DIFF_RANGES = 64
DIFF_PREVIEW = 16


def diff_inputs(a: dict, b: dict) -> dict:
    ra, rb = a["rom"], b["rom"]
    a_hash, b_hash = sha256_hex(ra), sha256_hex(rb)

    ranges = []
    total = 0
    common = min(len(ra), len(rb))
    for i in range(common):
        if ra[i] != rb[i]:
            total += 1
            if ranges and i == ranges[-1][1]:
                ranges[-1][1] = i + 1
            else:
                ranges.append([i, i + 1])
    if len(ra) != len(rb):
        start = common
        end = max(len(ra), len(rb))
        total += end - start
        if ranges and start == ranges[-1][1]:
            ranges[-1][1] = end
        else:
            ranges.append([start, end])

    entries = []
    for start, end in ranges[:MAX_DIFF_RANGES]:
        ca = ra[start:min(end, start + DIFF_PREVIEW)]
        cb = rb[start:min(end, start + DIFF_PREVIEW)]
        entries.append({
            "offset": start,
            "length": end - start,
            "a_hex": ca.hex(),
            "b_hex": cb.hex(),
            "a_present": start < len(ra),
            "b_present": start < len(rb),
            "truncated": end - start > DIFF_PREVIEW,
        })

    section_diff = {
        "comparable": bool(a["elf"] and b["elf"]),
        "changed": [],
        "added": [],
        "removed": [],
        "unchanged": [],
        "note": None,
    }
    if section_diff["comparable"]:
        sa = section_view(a["elf"])
        sb = section_view(b["elf"])
        for name in sorted(set(sa) | set(sb)):
            if name not in sa:
                section_diff["added"].append(sb[name])
            elif name not in sb:
                section_diff["removed"].append(sa[name])
            elif sa[name] != sb[name]:
                section_diff["changed"].append(
                    {"name": name, "a": sa[name], "b": sb[name]})
            else:
                section_diff["unchanged"].append(name)
    else:
        section_diff["note"] = "section comparison needs two ELF inputs"

    layout_a = layout_summary(a)
    layout_b = layout_summary(b)
    return {
        "other": {
            "path": b["path"],
            "kind": b["kind"],
            "file_size": b["file_size"],
            "file_sha256": b["file_sha256"],
        },
        "sha256": {"a": a_hash, "b": b_hash, "equal": a_hash == b_hash},
        "identical": a_hash == b_hash and len(ra) == len(rb),
        "rom_size": {"a": len(ra), "b": len(rb)},
        "sections": section_diff,
        "usage": {
            "a": layout_a["usage"],
            "b": layout_b["usage"],
            "basis_equal": layout_a["usage"]["basis"] == layout_b["usage"]["basis"],
            "delta": {
                key: layout_b["usage"][key] - layout_a["usage"][key]
                for key in ("data_bytes", "gap_bytes", "padding_bytes",
                            "used_bytes")
            },
        },
        "differing_bytes": total,
        "range_count": len(ranges),
        "ranges": entries,
        "ranges_truncated": len(ranges) > MAX_DIFF_RANGES,
    }


def layout_summary(src: dict) -> dict:
    rom = src["rom"]
    tags = parse_romtags(rom)
    dipir_source = dipir_from_elf(src["elf"]) if src["elf"] else None
    if dipir_source is None:
        dipir_source = dipir_from_rom(rom, tags)
    dipir = decode_dipir(dipir_source) if dipir_source else None
    if src["elf"]:
        _layout, usage = elf_layout(src["elf"], len(rom))
    else:
        _layout, usage = rom_layout(rom, tags, dipir)
    return {"usage": usage}


def section_view(elf: dict) -> dict:
    view = {}
    for sec in elf["sections"]:
        if sec["index"] == 0 or sec["size"] == 0:
            continue
        if not (sec["flags_id"] & SHF_ALLOC):
            continue
        payload = elf["section_data"].get(sec["index"], b"")
        view[sec["name"]] = {
            "vma": sec["vma"],
            "lma": sec["lma"],
            "size": sec["size"],
            "sha256": sha256_hex(payload),
        }
    return view


# ---------------------------------------------------------------------------
# Text rendering
# ---------------------------------------------------------------------------

def hx(value: int | None, width: int = 8) -> str:
    if value is None:
        return "-"
    return f"0x{value:0{width}x}"


def render_text(report: dict) -> str:
    out = []
    inp = report["input"]
    out.append(f"bios_inspect: {inp['path']} ({inp['kind']}, "
               f"{inp['file_size']} bytes)")
    out.append(f"file SHA-256:     {inp['file_sha256']}")
    out.append(f"ROM image SHA-256:{report['sha256']}")
    entry = report["entry_point"]
    out.append(f"entry point:      "
               f"{hx(entry) if entry is not None else 'unknown'} "
               f"({report['entry_source']})")

    elf = report["elf"]
    if elf:
        hdr = elf["header"]
        out.append(f"ELF: {hdr['class']} {hdr['endian']}-endian "
                   f"{hdr['machine']} {hdr['type']} flags {hx(hdr['flags'])}")
        out.append("Sections:")
        for sec in elf["sections"]:
            out.append(
                f"  [{sec['index']:2d}] {sec['name']:<18} "
                f"VMA {hx(sec['vma'])} LMA {hx(sec['lma']):>10} "
                f"size {sec['size']:#08x} flags {sec['flags'] or '-':<3} "
                f"{sec['type']}"
            )

    rom = report["rom"]
    out.append("")
    out.append(f"ROM image: {rom['size']} bytes ({hx(rom['size'])})")
    if not rom["size_matches"]:
        out.append(f"  WARNING: not the expected {ROM_SIZE}-byte padded image")
    out.append(f"Layout ({rom['layout_basis']}):")
    for entry in rom["layout"]:
        mark = "~" if entry.get("approx") else " "
        name = entry.get("name", "")
        out.append(f"  {mark}{hx(entry['start'])}..{hx(entry['end'])} "
                   f"{entry['size']:#08x} {entry['kind']:<7} {name}")
    usage = rom["usage"]
    out.append(f"Usage ({usage['basis']}): data {usage['data_bytes']}, "
               f"gaps {usage['gap_bytes']}, padding {usage['padding_bytes']}, "
               f"used {usage['used_bytes']}/{usage['total_bytes']} "
               f"({usage['percent_used']}%)")
    if usage["basis"] == "rom-content":
        out.append("  (raw ROM: data = nonzero bytes, gaps = zero bytes "
                   "inside the used span; ELF input gives the exact split)")

    out.append("")
    out.append("Exception vectors at 0x00000000:")
    for vec in rom["vectors"]:
        target = ""
        if vec.get("target") is not None:
            target = f"-> {hx(vec['target'])}"
        elif vec.get("value") is not None:
            target = f"= {hx(vec['value'])}"
        out.append(f"  [{vec['index']}] {vec['name']:<5} @ {hx(vec['address'])} "
                   f"{hx(vec['word'])}  {vec['mnemonic']:<20} {target}")

    tags = rom["romtags"]
    out.append("")
    out.append(f"RomTag table at {hx(tags['block_offset'])}:")
    for rec in tags["records"]:
        tname = f" ({rec['type_name']})" if rec["type_name"] else ""
        sname = f" ({rec['subsystem_name']})" if rec["subsystem_name"] else ""
        out.append(f"  [{rec['index']}] @ {hx(rec['offset'])} "
                   f"subsystem 0x{rec['subsystem']:02x}{sname} "
                   f"type 0x{rec['type']:02x}{tname} "
                   f"version {rec['version']} revision {rec['revision']} "
                   f"flags {hx(rec['flags'])}")
        out.append(f"      offset 0x{rec['offset_field']:08x} -> "
                   f"{hx(rec['target_offset'])} size "
                   f"0x{rec['size']:08x} extra {hx(rec['extra'])}")
    term = tags["terminator"]
    if term["present"]:
        out.append(f"  terminator (zero subsystem) at {hx(term['offset'])}")
    else:
        out.append("  WARNING: no terminator found")

    dipir = rom["dipir"]
    out.append("")
    if dipir:
        where = dipir["section"] or dipir["source"]
        out.append(f"dipir service table at {hx(dipir['table_addr'])} "
                   f"({where}, ROM offset {hx(dipir['rom_offset'])}):")
        for entry in dipir["entries"]:
            if entry["kind"] == "branch":
                detail = f"-> {hx(entry['target'])}"
            else:
                detail = f"= {entry['value']} ({hx(entry['value'])})"
            out.append(f"  [{entry['index']:2d}] {hx(entry['address'])} "
                       f"{hx(entry['word'])} {entry['mnemonic']:<8} "
                       f"{detail:<16} {entry['service']}")
    else:
        out.append("dipir service table: not found")

    out.append("")
    out.append("Memory map:")
    for region in report["memory_map"]:
        span = memory_span(region)
        out.append(f"  {region['name']:<20} {span:<34} {region['note']}")

    if report["map"]:
        mp = report["map"]
        out.append("")
        out.append(f"Linker map: {mp['path']}")
        for region in mp["memory_regions"]:
            out.append(f"  region {region['name']:<8} "
                       f"origin {hx(region['origin'])} "
                       f"length {hx(region['length'])} {region['attributes']}")
        out.append(f"  {len(mp['sections'])} section lines parsed")

    if report["diff"]:
        out.extend(render_diff(report["diff"]))
    return "\n".join(out)


def memory_span(region: dict) -> str:
    if region["start"] is not None and region["end"] is not None:
        return f"{hx(region['start'])}..{hx(region['end'])}"
    if region["start_expr"] and region["end_expr"]:
        return f"{region['start_expr']}..{region['end_expr']}"
    if region["start"] is not None:
        return f"{hx(region['start'])}..{region['end_expr']}"
    if region["end"] is not None:
        return f"{region['start_expr']}..{hx(region['end'])}"
    return f"{region['start_expr']}..{region['end_expr']}"


def render_diff(diff: dict) -> list:
    out = ["", f"Diff against {diff['other']['path']} "
              f"({diff['other']['kind']}):"]
    h = diff["sha256"]
    out.append(f"  SHA-256: {'equal' if h['equal'] else 'different'}")
    out.append(f"    a {h['a']}")
    out.append(f"    b {h['b']}")
    sz = diff["rom_size"]
    out.append(f"  ROM size: {sz['a']} -> {sz['b']}")
    sec = diff["sections"]
    if sec["comparable"]:
        out.append(f"  sections: {len(sec['changed'])} changed, "
                   f"{len(sec['added'])} added, {len(sec['removed'])} removed, "
                   f"{len(sec['unchanged'])} unchanged")
        for item in sec["changed"]:
            out.append(f"    changed {item['name']}: "
                       f"{hx(item['a']['lma'])}/{item['a']['size']:#x} -> "
                       f"{hx(item['b']['lma'])}/{item['b']['size']:#x}")
        for item in sec["added"]:
            out.append(f"    added   {item['name']} @ {hx(item['lma'])} "
                       f"size {item['size']:#x}")
        for item in sec["removed"]:
            out.append(f"    removed {item['name']} @ {hx(item['lma'])} "
                       f"size {item['size']:#x}")
    else:
        out.append(f"  sections: {sec['note']}")
    u = diff["usage"]
    if not u["basis_equal"]:
        out.append("  usage: the two inputs use different accounting bases; "
                   "deltas are not comparable")
    out.append(f"  usage ({u['a']['basis']} -> {u['b']['basis']}): "
               f"data {u['a']['data_bytes']} -> {u['b']['data_bytes']} "
               f"({u['delta']['data_bytes']:+d}), "
               f"gaps {u['a']['gap_bytes']} -> {u['b']['gap_bytes']} "
               f"({u['delta']['gap_bytes']:+d}), "
               f"padding {u['a']['padding_bytes']} -> {u['b']['padding_bytes']} "
               f"({u['delta']['padding_bytes']:+d})")
    out.append(f"  differing bytes: {diff['differing_bytes']} in "
               f"{diff['range_count']} range(s)")
    for rng in diff["ranges"]:
        out.append(f"    {hx(rng['offset'])}+{rng['length']:#x} "
                   f"a={rng['a_hex'] or '-'} b={rng['b_hex'] or '-'}"
                   f"{' ...' if rng['truncated'] else ''}")
    if diff["ranges_truncated"]:
        out.append("    (further ranges omitted)")
    return out


# ---------------------------------------------------------------------------
# Selftest
# ---------------------------------------------------------------------------

def _align(value: int, alignment: int) -> int:
    return (value + alignment - 1) // alignment * alignment


def _arm_b(src: int, dst: int) -> int:
    return 0xEA000000 | (((dst - (src + 8)) >> 2) & 0x00FFFFFF)


def _make_test_elf() -> bytes:
    boot = struct.pack(">II", 0xE51FF004, ROM_BASE + 8)
    tags = struct.pack(">8I", 0x10200000, 0, 0x2000, 0x2C, RESIDENT_ADDR,
                       0, 0, 0)
    tags += struct.pack(">8I", 0x10310000, 0, 0x1E000, 0x100, 0, 0, 0, 0)
    tags += b"\0" * 32
    text = bytes(range(32))
    resident = bytearray()
    for i in range(DIPIR_WORDS):
        if i == 6:
            resident += struct.pack(">I", DIPIR_WORDS)
        else:
            resident += struct.pack(">I", _arm_b(RESIDENT_ADDR + i * 4,
                                               0x22C + i * 4))

    defs = [
        {"name": ".boot", "addr": ROM_BASE, "lma": ROM_BASE,
         "data": boot, "flags": SHF_ALLOC | SHF_EXECINSTR},
        {"name": ".romtags", "addr": ROM_BASE + TAG_BLOCK,
         "lma": ROM_BASE + TAG_BLOCK, "data": tags, "flags": SHF_ALLOC},
        {"name": ".text", "addr": ROM_BASE + 0x2000,
         "lma": ROM_BASE + 0x2000, "data": text,
         "flags": SHF_ALLOC | SHF_EXECINSTR},
        {"name": ".resident", "addr": RESIDENT_ADDR, "lma": ROM_BASE + 0x3000,
         "data": bytes(resident), "flags": SHF_ALLOC | SHF_EXECINSTR},
    ]

    names = [""] + [d["name"] for d in defs] + [".shstrtab"]
    shstr = b"\0"
    name_off = {}
    for name in names[1:]:
        name_off[name] = len(shstr)
        shstr += name.encode() + b"\0"

    ehsize, phentsize, shentsize = 52, 32, 40
    phnum = len(defs)
    data_off = ehsize + phnum * phentsize
    offsets = []
    cursor = data_off
    for d in defs:
        cursor = _align(cursor, 4)
        offsets.append(cursor)
        cursor += len(d["data"])
    shstr_off = cursor
    cursor += len(shstr)
    shoff = _align(cursor, 4)
    shnum = len(names)

    ident = ELF_MAGIC + bytes([ELFCLASS32, ELFDATA2MSB, 1, 0]) + b"\0" * 8
    ehdr = ident + struct.pack(">HHIIIIIHHHHHH",
                               2, EM_ARM, 1, ROM_BASE,
                               ehsize, shoff, 0x5000200,
                               ehsize, phentsize, phnum,
                               shentsize, shnum, shnum - 1)
    phdrs = b""
    for d, off in zip(defs, offsets):
        flags = 4 | (1 if d["flags"] & SHF_EXECINSTR else 0)
        phdrs += struct.pack(">IIIIIIII", PT_LOAD, off, d["addr"], d["lma"],
                             len(d["data"]), len(d["data"]), flags, 4)

    body = bytearray()
    body += ehdr + phdrs
    body += b"\0" * (data_off - len(body))
    for d, off in zip(defs, offsets):
        body += b"\0" * (off - len(body))
        body += d["data"]
    body += b"\0" * (shstr_off - len(body))
    body += shstr
    body += b"\0" * (shoff - len(body))

    shdrs = b"\0" * shentsize
    for d, off in zip(defs, offsets):
        shdrs += struct.pack(">IIIIIIIIII", name_off[d["name"]],
                             SHT_PROGBITS, d["flags"], d["addr"], off,
                             len(d["data"]), 0, 0, 4, 0)
    shdrs += struct.pack(">IIIIIIIIII", name_off[".shstrtab"], 3, 0, 0,
                         shstr_off, len(shstr), 0, 0, 1, 0)
    body += shdrs
    return bytes(body)


def run_selftest() -> int:
    checks = 0
    lines = []

    def check(condition: bool, label: str) -> None:
        nonlocal checks
        if not condition:
            raise AssertionError(label)
        checks += 1

    elf_bytes = _make_test_elf()
    elf = parse_elf(elf_bytes)
    check(elf["header"]["class"] == "ELF32", "ELF32 class")
    check(elf["header"]["endian"] == "big", "big-endian ELF")
    check(elf["header"]["machine"] == "ARM", "ARM machine")
    check(elf["header"]["entry"] == ROM_BASE, "ELF entry")
    check(len(elf["sections"]) == 6, "ELF section count")
    by_name = {s["name"]: s for s in elf["sections"]}
    check(by_name[".resident"]["lma"] == ROM_BASE + 0x3000,
          ".resident LMA from PT_LOAD")
    check(by_name[".boot"]["flags"] == "AX", ".boot flags")
    lines.append("selftest: ELF32 big-endian parser ok")

    image = rom_image_from_elf(elf)
    check(len(image) == ROM_SIZE, "ROM image size")
    check(image[0x3000:0x302c] == by_name_resident(elf), ".resident placed by LMA")

    tags = parse_romtags(image)
    check(len(tags["records"]) == 2, "RomTag record count")
    check(tags["records"][0]["subsystem"] == 0x10, "RomTag subsystem")
    check(tags["records"][0]["type"] == 0x20, "RomTag type")
    check(tags["records"][0]["target_offset"] == 0x3000, "RomTag target")
    check(tags["terminator"]["present"], "RomTag terminator")
    lines.append("selftest: RomTag table ok")

    dipir_source = dipir_from_elf(elf)
    check(dipir_source is not None, "dipir source found")
    dipir = decode_dipir(dipir_source)
    check(len(dipir["entries"]) == DIPIR_WORDS, "dipir entry count")
    check(dipir["entries"][0]["kind"] == "branch", "dipir[0] is a branch")
    check(dipir["entries"][0]["target"] == 0x22C, "dipir[0] target")
    check(dipir["entries"][6]["kind"] == "literal", "dipir[6] is a literal")
    check(dipir["entries"][6]["value"] == DIPIR_WORDS, "dipir[6] value")
    lines.append("selftest: dipir service table ok")

    vectors = decode_vectors(image)
    check(len(vectors) == VECTOR_COUNT, "vector count")
    check(vectors[0]["kind"] == "load-pc", "vector[0] load-pc")
    check(vectors[0]["target"] == ROM_BASE + 8, "vector[0] target")
    check(vectors[1]["kind"] == "literal", "vector[1] literal")
    lines.append("selftest: exception vector table ok")

    layout, usage = elf_layout(elf)
    check(usage["basis"] == "elf-sections", "ELF usage basis")
    check(usage["data_bytes"] == 8 + 96 + 32 + 44, "ELF data bytes")
    check(usage["used_bytes"] == 0x302C, "ELF used end")
    check(usage["padding_bytes"] == ROM_SIZE - 0x302C, "ELF padding")
    kinds = [e["kind"] for e in layout]
    check(kinds.count("gap") == 3, "ELF gap count")
    lines.append("selftest: ROM layout and usage ok")

    raw_layout, raw_usage = rom_layout(image, tags, dipir)
    check(raw_usage["basis"] == "rom-content", "raw usage basis")
    check(raw_usage["used_bytes"] == 0x302C, "raw used end")
    check(raw_usage["padding_bytes"] == ROM_SIZE - 0x302C, "raw padding")
    check(any(e.get("name") == "romtag_table" for e in raw_layout),
          "raw layout has the RomTag anchor")
    check(any(e.get("name") == "resident" for e in raw_layout),
          "raw layout has the resident anchor")

    modified = bytearray(image)
    modified[0x2000] ^= 0xFF
    src_a = {"path": "a.rom", "kind": "rom", "file_size": len(image),
             "file_sha256": sha256_hex(image), "elf": None,
             "rom": bytes(image)}
    src_b = {"path": "b.rom", "kind": "rom", "file_size": len(modified),
             "file_sha256": sha256_hex(bytes(modified)), "elf": None,
             "rom": bytes(modified)}
    diff = diff_inputs(src_a, src_b)
    check(not diff["identical"], "diff detects a change")
    check(diff["differing_bytes"] == 1, "diff differing byte count")
    check(diff["range_count"] == 1, "diff range count")
    check(diff["ranges"][0]["offset"] == 0x2000, "diff range offset")

    shorter = bytes(image[:0x3000])
    src_c = {"path": "c.rom", "kind": "rom", "file_size": len(shorter),
             "file_sha256": sha256_hex(shorter), "elf": None, "rom": shorter}
    diff2 = diff_inputs(src_a, src_c)
    check(diff2["rom_size"] == {"a": ROM_SIZE, "b": 0x3000}, "diff sizes")
    check(diff2["differing_bytes"] > 0, "diff size mismatch detected")

    elf2_bytes = bytearray(elf_bytes)
    text_sec = by_name[".text"]
    elf2_bytes[text_sec["offset"]] ^= 0xFF
    elf2 = parse_elf(bytes(elf2_bytes))
    src_elf_a = {"path": "a.elf", "kind": "elf", "file_size": len(elf_bytes),
                 "file_sha256": sha256_hex(elf_bytes), "elf": elf,
                 "rom": image}
    src_elf_b = {"path": "b.elf", "kind": "elf", "file_size": len(elf2_bytes),
                 "file_sha256": sha256_hex(bytes(elf2_bytes)), "elf": elf2,
                 "rom": rom_image_from_elf(elf2)}
    diff3 = diff_inputs(src_elf_a, src_elf_b)
    check(diff3["sections"]["comparable"], "ELF section diff comparable")
    check([item["name"] for item in diff3["sections"]["changed"]] == [".text"],
          "ELF section diff finds .text")
    check(diff3["usage"]["basis_equal"], "ELF usage bases match")
    lines.append("selftest: diff mode ok")

    report = build_report_from_sources(src_a, src_b)
    json.dumps(report)
    check(report["diff"]["range_count"] == 1, "report diff serialisable")
    lines.append("selftest: JSON report serialisable")

    for line in lines:
        print(line)
    print(f"selftest: PASS ({checks} checks)")
    return 0


def by_name_resident(elf: dict) -> bytes:
    for sec in elf["sections"]:
        if sec["name"] == ".resident":
            return elf["section_data"][sec["index"]]
    raise AssertionError("missing .resident")


def build_report_from_sources(a: dict, b: dict) -> dict:
    return {
        "tool": "bios_inspect",
        "schema": 1,
        "input": {k: a[k] for k in ("path", "kind", "file_size",
                                   "file_sha256")},
        "sha256": sha256_hex(a["rom"]),
        "entry_point": None,
        "entry_source": "unknown (diff mode)",
        "elf": None,
        "rom": {"size": len(a["rom"])},
        "memory_map": memory_map(),
        "map": None,
        "diff": diff_inputs(a, b),
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="bios_inspect.py",
        description="Offline structural analysis of the oss-3do-bios ELF/ROM.")
    parser.add_argument("input", nargs="?",
                        help="ELF or ROM image (e.g. build/oss-3do-bios.elf)")
    parser.add_argument("--map", dest="map_path", metavar="MAP",
                        help="optional linker map file")
    parser.add_argument("--json", action="store_true",
                        help="emit the report as JSON")
    parser.add_argument("--diff", metavar="OTHER",
                        help="compare against another ELF or ROM build")
    parser.add_argument("--selftest", action="store_true",
                        help="run parser selftests on synthetic inputs")
    args = parser.parse_args(argv)

    try:
        if args.selftest:
            return run_selftest()
        if not args.input:
            parser.error("an input ELF or ROM is required (or use --selftest)")
        report = build_report(args.input, args.map_path, args.diff)
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            print(render_text(report))
        return 0
    except BrokenPipeError:
        return 0
    except InspectError as exc:
        print(f"bios_inspect: error: {exc}", file=sys.stderr)
        return 1
    except (AssertionError, struct.error) as exc:
        print(f"bios_inspect: internal error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
