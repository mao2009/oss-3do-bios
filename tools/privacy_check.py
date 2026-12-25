#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Privacy scanner for oss-3do-bios.

Scans for personal absolute paths and (strict/release) owner denylist terms.
Safe output: never prints matched text, file names, denylist contents/path/hash,
commit author names, or metadata contents.
"""
from __future__ import annotations

import argparse
import functools
import json
import os
import re
import subprocess
import sys
import unicodedata
import urllib.parse
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

TOOL_VERSION = "privacy-check/2.0.0"
DEFAULT_MAX_BYTES = 32 * 1024 * 1024

# Exit codes
EXIT_PASS = 0
EXIT_FAIL = 1
EXIT_INCOMPLETE = 2
EXIT_CONFIG = 3
EXIT_INPUT = 4
EXIT_EXEC = 5

# Verdict labels
VERDICTS = {
    ("general", False): "GENERAL_PASS",
    ("strict", False): "STRICT_PASS",
    ("release", False): "RELEASE_PRIVACY_PASS",
    ("general", True): "DUMMY_GENERAL_PASS",  # not used (dummy disallowed for general)
    ("strict", True): "DUMMY_STRICT_PASS",
    ("release", True): "DUMMY_RELEASE_PRIVACY_PASS",
}


class ScanError(Exception):
    def __init__(self, exit_code: int, message: str, category: str = "error"):
        super().__init__(message)
        self.exit_code = exit_code
        self.message = message
        self.category = category


def _eprint(msg: str) -> None:
    print(msg, file=sys.stderr)


# --- Pattern construction (fragmented to avoid self-matching in repo scans) ---

def _ci_bytes(s: bytes) -> bytes:
    out = b""
    for b in s:
        ch = bytes([b])
        lo = ch.lower()
        up = ch.upper()
        if lo == up:
            out += re.escape(ch)
        else:
            out += b"[" + re.escape(up) + re.escape(lo) + b"]"
    return out


def _build_path_patterns() -> List[re.Pattern]:
    # Username segment: 1..80 bytes, no space at start/end, spaces allowed
    # inside. Brackets/quotes and other regex-source punctuation are excluded
    # so that historical scanner regex literals (e.g. a character class
    # following a path prefix) do not self-match as false positives.
    _seg_excl = rb"\x00-\x1f\x7f/\\:*?\"<>|()\[\]{};,'`=+ \n\r\t"
    _seg_excl_mid = rb"\x00-\x1f\x7f/\\:*?\"<>|()\[\]{};,'`=+\n\r\t"
    not_space = rb"[^" + _seg_excl + rb"]"
    mid = rb"[^" + _seg_excl_mid + rb"]"
    seg = not_space + rb"(?:" + mid + rb"{0,78}" + not_space + rb")?"

    bs = b"\x5c"  # backslash byte
    bss = re.escape(bs)      # single backslash in regex
    bss2 = re.escape(bs + bs)  # two backslashes in regex
    bss_multi = bss + b"+"
    slash = b"/"
    drive = b"[A-Za-z]:"

    # Terminator: end-of-token or separator or whitespace/quote/punctuation.
    # Used to match path forms where the username segment is the final token
    # (no trailing directory separator). Space is an allowed terminator because
    # the segment itself cannot end with a space.
    # Double-quote accepted as terminator; single-quote omitted to avoid
    # false positives on source escape sequences like b'\\xff\\xfe'.
    term_end = rb"(?=$|[\s\".,;:)\]}])"
    sep_or_end = b"(?:" + bss + b"{1,4}" + b"|/" + b"|" + term_end + b")"

    # Build names from fragments to avoid literal self-match in this source.
    home_name = b"ho" + b"me"
    users_name = b"Us" + b"ers"
    home_ci = b"/" + _ci_bytes(home_name) + b"/"
    users_ci = _ci_bytes(users_name)

    patterns: List[bytes] = []
    # Linux: /home/<seg>/ and bare /home/<seg> at end-ish
    patterns.append(home_ci + seg + b"/")
    # R19-01: allow space as terminator (segment cannot end in space).
    patterns.append(home_ci + seg + rb"(?=$|[^A-Za-z0-9._\-\x80-\xff])")
    # macOS: /Users/<seg>/ or end-of-token terminated
    patterns.append(b"/" + users_ci + b"/" + seg + b"(?:" + b"/" + b"|" + term_end + b")")
    # Windows backslash: C:\Users\<seg>\ (single backslash) or end-of-token
    patterns.append(drive + bss + users_ci + bss + seg + b"(?:" + bss + b"|" + term_end + b")")
    # repeated backslashes (1-4) or end-of-token
    patterns.append(drive + bss + b"{1,4}" + users_ci + bss + b"{1,4}" + seg + b"(?:" + bss + b"{1,4}" + b"|" + term_end + b")")
    # JSON-escaped double backslashes (\\Users\\) i.e. two backslash chars in bytes
    patterns.append(drive + bss2 + users_ci + bss2 + seg + b"(?:" + bss2 + b"|" + term_end + b")")
    # Windows slash: C:/Users/<seg>/ or end-of-token
    patterns.append(drive + slash + users_ci + slash + seg + b"(?:" + slash + b"|" + term_end + b")")
    # C:\Users with forward slashes mixed
    patterns.append(drive + bss + users_ci + slash + seg + b"(?:" + slash + b"|" + term_end + b")")
    patterns.append(drive + slash + users_ci + bss + seg + b"(?:" + bss + b"|" + term_end + b")")
    # Also mixed repeated backslashes with slashes / end-of-token
    patterns.append(drive + bss + b"{1,4}" + users_ci + slash + seg + b"(?:" + slash + b"|" + term_end + b")")
    patterns.append(drive + slash + users_ci + bss + b"{1,4}" + seg + b"(?:" + bss + b"{1,4}" + b"|" + term_end + b")")
    # UNC: \\<seg>\<seg>\ (double backslash prefix) or end-of-token
    # Mixed separator combos (backslash-run at each joint, slash or backslash).
    patterns.append(bss2 + seg + b"(?:" + bss + b"{1,4}" + b"|/" + b")" + seg + b"(?:" + bss + b"{1,4}" + b"|/" + b"|" + term_end + b")")

    compiled: List[re.Pattern] = []
    seen = set()
    for p in patterns:
        if p in seen:
            continue
        seen.add(p)
        try:
            compiled.append(re.compile(p))
        except re.error:
            continue
    return compiled


PATH_PATTERNS = _build_path_patterns()

# --- Git helpers ---

def _run_git(args: Sequence[str], cwd: Optional[Path] = None, *, input_bytes: Optional[bytes] = None) -> subprocess.CompletedProcess:
    try:
        env = os.environ.copy()
        env["GIT_NO_REPLACE_OBJECTS"] = "1"
        return subprocess.run(
            ["git", *args],
            cwd=str(cwd) if cwd else None,
            input=input_bytes,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            env=env,
        )
    except FileNotFoundError as e:
        raise ScanError(EXIT_EXEC, "git command not found") from e
    except OSError as e:
        raise ScanError(EXIT_EXEC, "git command failed to start") from e


def _git_ok(args: Sequence[str], cwd: Optional[Path] = None) -> Tuple[bool, bytes]:
    cp = _run_git(args, cwd)
    return cp.returncode == 0, cp.stdout


def _git_stdout(args: Sequence[str], cwd: Optional[Path] = None, *, context: str = "git command") -> bytes:
    cp = _run_git(args, cwd)
    if cp.returncode != 0:
        # Never passthrough stderr (may contain paths/secrets).
        raise ScanError(EXIT_EXEC, f"{context} failed")
    return cp.stdout


def _is_shallow(cwd: Optional[Path]) -> bool:
    ok, out = _git_ok(["rev-parse", "--is-shallow-repository"], cwd)
    if not ok:
        raise ScanError(EXIT_EXEC, "git shallow check failed")
    return out.strip() == b"true"


def _object_exists(obj: str, cwd: Optional[Path]) -> bool:
    ok, _ = _git_ok(["cat-file", "-e", obj], cwd)
    return ok


def _validate_sha(value: str) -> bool:
    return bool(re.fullmatch(r"[0-9a-f]{40}", value))


def _repo_root(cwd: Optional[Path]) -> Path:
    out = _git_stdout(["rev-parse", "--show-toplevel"], cwd, context="git rev-parse --show-toplevel")
    try:
        return Path(out.decode("utf-8", errors="strict").strip())
    except Exception as e:
        raise ScanError(EXIT_EXEC, "git rev-parse output decode failed") from e


# --- Denylist ---

def _is_inside_repo(path: Path, repo_root: Path) -> bool:
    try:
        rp = path.resolve()
        rr = repo_root.resolve()
        rp.relative_to(rr)
        return True
    except Exception:
        return False


def _load_denylist(env_name: str, repo_root: Path, mode: str) -> Optional[List[str]]:
    raw = os.environ.get(env_name)
    if raw is None or raw == "":
        if mode in ("strict", "release"):
            raise ScanError(EXIT_CONFIG, "denylist environment variable is not set")
        return None
    # Never echo raw value. Validate the path it points to.
    p = Path(raw)
    # Reject if clearly inside repo (check both lexical and resolved forms)
    try:
        # also check unresolved relative to cwd
        cwd_p = (Path.cwd() / p) if not p.is_absolute() else p
    except Exception:
        cwd_p = p
    for candidate in (p, cwd_p):
        try:
            if _is_inside_repo(candidate, repo_root):
                raise ScanError(EXIT_CONFIG, "denylist file must be outside the repository worktree")
        except ScanError:
            raise
        except Exception:
            raise ScanError(EXIT_CONFIG, "denylist path validation failed")
    if not p.exists():
        raise ScanError(EXIT_CONFIG, "denylist file does not exist")
    if p.is_dir():
        raise ScanError(EXIT_CONFIG, "denylist path is a directory")
    try:
        rp = p.resolve()
    except Exception:
        raise ScanError(EXIT_CONFIG, "denylist path could not be resolved")
    try:
        if _is_inside_repo(rp, repo_root):
            raise ScanError(EXIT_CONFIG, "denylist file must be outside the repository worktree")
    except ScanError:
        raise
    except Exception:
        raise ScanError(EXIT_CONFIG, "denylist path validation failed")
    # must be regular file (not symlink? spec says "regular file" for metadata; for denylist says "names a file..." and validates; better require regular)
    if p.is_symlink():
        # symlink could point inside repo; resolve was checked, but be conservative
        pass
    if not rp.is_file():
        raise ScanError(EXIT_CONFIG, "denylist path is not a regular file")
    try:
        data = rp.read_bytes()
    except Exception:
        raise ScanError(EXIT_CONFIG, "denylist file could not be read")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ScanError(EXIT_CONFIG, "denylist file is not valid UTF-8")
    # line length check (bytes per line) and empty/blank-only
    raw_lines = data.splitlines()
    if len(raw_lines) == 0:
        raise ScanError(EXIT_CONFIG, "denylist file is empty")
    for line in raw_lines:
        if len(line) > 1024:
            raise ScanError(EXIT_CONFIG, "denylist file contains an overlong line")
    terms: List[str] = []
    for line in text.splitlines():
        if line.strip() == "":
            continue
        terms.append(line.strip())
    if not terms:
        raise ScanError(EXIT_CONFIG, "denylist file contains no usable terms")
    return terms


@functools.lru_cache(maxsize=256)
def _denylist_views(term: str) -> Tuple[bytes, ...]:
    views: List[bytes] = []
    seen: set = set()

    def add(b: bytes) -> None:
        if b not in seen:
            seen.add(b)
            views.append(b)

    raw = term.encode("utf-8", errors="strict")
    add(raw)
    # casefolded
    try:
        cf = term.casefold()
        add(cf.encode("utf-8", errors="strict"))
        # NFC normalized casefolded
        nfc = unicodedata.normalize("NFC", cf)
        add(nfc.encode("utf-8", errors="strict"))
        # also casefold of NFC original
        add(unicodedata.normalize("NFC", term).casefold().encode("utf-8", errors="strict"))
    except Exception:
        pass
    # JSON-escaped forms (inner content)
    try:
        j1 = json.dumps(term, ensure_ascii=True)
        j2 = json.dumps(term, ensure_ascii=False)
        # inner content (strip surrounding quotes)
        for j in (j1, j2):
            inner = j[1:-1] if len(j) >= 2 and j[0] == '"' and j[-1] == '"' else j
            add(inner.encode("utf-8", errors="strict"))
            add(inner.casefold().encode("utf-8", errors="strict"))
    except Exception:
        pass
    # URL percent-encoded
    try:
        q = urllib.parse.quote(term, safe="")
        add(q.encode("utf-8", errors="strict"))
        add(q.casefold().encode("utf-8", errors="strict"))
    except Exception:
        pass
    # separator-swapped
    try:
        if "/" in term or "\\" in term:
            swapped = term.replace("/", "\x00").replace("\\", "/").replace("\x00", "\\")
            add(swapped.encode("utf-8", errors="strict"))
            add(swapped.casefold().encode("utf-8", errors="strict"))
            add(unicodedata.normalize("NFC", swapped.casefold()).encode("utf-8", errors="strict"))
    except Exception:
        pass
    return tuple(views)


class _TermView:
    __slots__ = ("term", "views", "text_forms", "json_inners", "quote_forms", "swapped_forms")

    def __init__(self, term: str):
        self.term = term
        self.views = _denylist_views(term)
        t = term
        t_cf = t.casefold()
        t_nfc_cf = unicodedata.normalize("NFC", t_cf)
        t_cf_nfc = unicodedata.normalize("NFC", t).casefold()
        self.text_forms = (t, t_cf, t_nfc_cf, t_cf_nfc)
        self.json_inners: List[Tuple[str, str]] = []
        try:
            for j in (json.dumps(term, ensure_ascii=True), json.dumps(term, ensure_ascii=False)):
                inner = j[1:-1] if len(j) >= 2 else j
                if inner:
                    self.json_inners.append((inner, inner.casefold()))
        except Exception:
            pass
        self.quote_forms: List[Tuple[str, str]] = []
        try:
            q = urllib.parse.quote(term, safe="")
            if q:
                self.quote_forms.append((q, q.casefold()))
        except Exception:
            pass
        self.swapped_forms: List[Tuple[str, str, str]] = []
        if "/" in term or "\\" in term:
            swapped = term.replace("/", "\x00").replace("\\", "/").replace("\x00", "\\")
            if swapped:
                self.swapped_forms.append((swapped, swapped.casefold(), unicodedata.normalize("NFC", swapped.casefold())))


def _precompute_term_views(terms: Sequence[str]) -> List[_TermView]:
    return [_TermView(t) for t in terms]


def _normalize_terms(terms: Optional[Sequence]) -> Optional[List[_TermView]]:
    if not terms:
        return None
    first = terms[0]
    if isinstance(first, _TermView):
        return list(terms)  # type: ignore[arg-type]
    return _precompute_term_views(list(terms))  # type: ignore[arg-type]


def _item_matches_denylist(data: bytes, terms: Optional[Sequence]) -> bool:
    # Count items, not terms/matches — caller uses this as boolean per item.
    term_views = _normalize_terms(terms)
    if not term_views:
        return False
    try:
        text = data.decode("utf-8", errors="ignore")
    except Exception:
        text = ""
    text_cf = text.casefold()
    text_nfc_cf = unicodedata.normalize("NFC", text_cf)
    text_cf_nfc = unicodedata.normalize("NFC", text).casefold()
    # Whitespace-collapsed views catch denylisted phrases wrapped across lines.
    text_ws = " ".join(text.split())
    text_ws_cf = text_ws.casefold()
    for tv in term_views:
        term_ws = " ".join(tv.term.split())
        term_ws_cf = term_ws.casefold()
        if term_ws and (term_ws in text_ws or term_ws_cf in text_ws_cf):
            return True
        for v in tv.views:
            if v and v in data:
                return True
        t, t_cf, t_nfc_cf, t_cf_nfc = tv.text_forms
        if not t:
            continue
        if t in text or t_cf in text_cf or t_nfc_cf in text_nfc_cf or t_cf_nfc in text_cf_nfc:
            return True
        for q, q_cf in tv.quote_forms:
            if q in text or q_cf in text_cf:
                return True
        for inner, inner_cf in tv.json_inners:
            if inner in text or inner_cf in text_cf:
                return True
        for swapped, swapped_cf, swapped_nfc_cf in tv.swapped_forms:
            if swapped in text or swapped_cf in text_cf or swapped_nfc_cf in text_nfc_cf:
                return True
    return False


# --- Scanning primitives ---

def _scan_bytes(data: bytes, *, patterns: List[re.Pattern], terms: Optional[Sequence[str]]) -> Dict[str, int]:
    hits: Dict[str, int] = {}
    # personal path patterns
    for pat in patterns:
        if pat.search(data):
            hits["personal_path"] = hits.get("personal_path", 0) + 1
            break
    # denylist
    if terms:
        if _item_matches_denylist(data, terms):
            hits["denylisted_term"] = hits.get("denylisted_term", 0) + 1
    return hits


def _merge_counts(dst: Dict[str, int], src: Dict[str, int]) -> None:
    for k, v in src.items():
        dst[k] = dst.get(k, 0) + v


class ScanResult:
    def __init__(self) -> None:
        self.categories: Dict[str, int] = {}
        self.counts: Dict[str, int] = {
            "scanned_items": 0,
            "scanned_commits": 0,
            "scanned_blobs": 0,
            "scanned_metadata_files": 0,
            "scanned_artifacts": 0,
            "scanned_names": 0,
        }


    def add_named_item(self, source_category: str, data: bytes, patterns: List[re.Pattern], terms: Optional[Sequence[str]]) -> None:
        self.counts["scanned_items"] += 1
        has_path = False
        for pat in patterns:
            if pat.search(data):
                has_path = True
                break
        if has_path:
            self.categories[source_category] = self.categories.get(source_category, 0) + 1
        if terms and _item_matches_denylist(data, terms):
            self.categories["denylisted_term"] = self.categories.get("denylisted_term", 0) + 1

    def has_findings(self) -> bool:
        return any(v > 0 for v in self.categories.values())


# --- Git scanning ---

def _git_cat_file_batch(oids: Sequence[str], cwd: Optional[Path], max_bytes: Optional[int], *, context: str) -> Dict[str, bytes]:
    """Return oid->bytes for existing blobs. Raises on git failure."""
    if not oids:
        return {}
    # Use cat-file --batch for efficiency
    inp = b"".join((o + "\n").encode("utf-8") for o in oids)
    cp = _run_git(["cat-file", "--batch"], cwd, input_bytes=inp)
    if cp.returncode != 0:
        raise ScanError(EXIT_EXEC, f"{context} failed")
    out = cp.stdout
    res: Dict[str, bytes] = {}
    i = 0
    idx = 0
    # parse sequentially; we asked for specific oids in order but batch echoes the oid asked? 
    # format: "<oid> <type> <size>\n<contents>\n" or "<oid> missing\n"
    # We need to map by requested oid when missing, else by returned oid.
    wanted = list(oids)
    while i < len(out) and idx < len(wanted):
        nl = out.find(b"\n", i)
        if nl == -1:
            # truncated/malformed
            raise ScanError(EXIT_EXEC, f"{context} returned malformed output")
        header = out[i:nl]
        i = nl + 1
        if header.endswith(b" missing"):
            # missing object
            missing_oid = header[: -len(b" missing")].decode("utf-8", errors="replace")
            raise ScanError(EXIT_EXEC, "git object missing")
        parts = header.rsplit(b" ", 2)
        if len(parts) != 3:
            raise ScanError(EXIT_EXEC, f"{context} returned malformed output")
        oid_b, typ_b, size_b = parts[0], parts[1], parts[2]
        try:
            size = int(size_b.decode("ascii"))
        except Exception:
            raise ScanError(EXIT_EXEC, f"{context} returned malformed output")
        if max_bytes is not None and size > max_bytes:
            raise ScanError(EXIT_INCOMPLETE, "scanned object exceeds size limit")
        end = i + size
        if end > len(out):
            raise ScanError(EXIT_EXEC, f"{context} returned truncated output")
        content = out[i:end]
        i = end
        # trailing newline
        if i < len(out) and out[i:i+1] == b"\n":
            i += 1
        else:
            # batch should include trailing newline
            if i == len(out):
                pass
            else:
                raise ScanError(EXIT_EXEC, f"{context} returned malformed output")
        oid = oid_b.decode("utf-8", errors="replace")
        res[oid] = content
        idx += 1
    return res



def _scan_general(result: ScanResult, cwd: Path, patterns: List[re.Pattern], terms: Optional[Sequence[str]], max_bytes: Optional[int]) -> None:
    term_views = _normalize_terms(terms)
    # git ls-files -s -z (index: mode, oid, stage, path)
    out = _git_stdout(["ls-files", "-s", "-z"], cwd, context="git ls-files")
    entries: List[Tuple[str, str]] = []  # (mode, oid)
    if out:
        # entries are NUL separated; each entry: "mode oid stage\tpath"
        parts = out.split(b"\0")
        for part in parts:
            if not part:
                continue
            # split metadata and path
            try:
                meta, _name = part.split(b"\t", 1)
            except ValueError:
                continue
            meta_parts = meta.split(b" ")
            if len(meta_parts) < 3:
                continue
            mode = meta_parts[0].decode("ascii", errors="ignore")
            oid = meta_parts[1].decode("ascii", errors="ignore")
            if not re.fullmatch(r"[0-9a-f]{40}", oid):
                # skip unusual
                continue
            # R19-06: gitlinks/submodules (mode 160000) are not blobs in this repo.
            if mode == "160000":
                continue
            entries.append((mode, oid))
    # read blobs by oid
    oids = [oid for _, oid in entries]
    if not oids:
        result.counts["scanned_blobs"] = 0
        return
    # batch in chunks to avoid huge stdin
    chunk = 256
    for i in range(0, len(oids), chunk):
        batch = oids[i:i+chunk]
        blobs = _git_cat_file_batch(batch, cwd, max_bytes, context="git cat-file")
        for oid in batch:
            if oid not in blobs:
                raise ScanError(EXIT_EXEC, "git object missing")
            data = blobs[oid]
            result.counts["scanned_blobs"] += 1
            result.add_named_item("blob_content", data, patterns, term_views)


def _collect_tree_blob_oids(treeish: str, cwd: Path) -> List[Tuple[str, bytes]]:
    # returns list of (oid, name_bytes)
    out = _git_stdout(["ls-tree", "-r", "-z", "--full-tree", treeish], cwd, context="git ls-tree")
    res: List[Tuple[str, bytes]] = []
    if not out:
        return res
    for part in out.split(b"\0"):
        if not part:
            continue
        # format: "mode type oid\tname"
        try:
            meta, name = part.split(b"\t", 1)
        except ValueError:
            continue
        meta_parts = meta.split(b" ")
        if len(meta_parts) < 3:
            continue
        mode = meta_parts[0].decode("ascii", errors="ignore")
        typ = meta_parts[1].decode("ascii", errors="ignore")
        oid = meta_parts[2].decode("ascii", errors="ignore")
        if typ == "blob" and re.fullmatch(r"[0-9a-f]{40}", oid):
            res.append((oid, name))
    return res


def _collect_rev_list_objects(base: str, head: str, cwd: Path) -> List[Tuple[str, bytes]]:
    # returns list of (oid, name_bytes_or_empty)
    out = _git_stdout(["rev-list", "--objects", f"{base}..{head}"], cwd, context="git rev-list --objects")
    res: List[Tuple[str, bytes]] = []
    for line in out.splitlines():
        if not line:
            continue
        # format: "<oid> [name]" or "<oid>"
        sp = line.split(b" ", 1)
        oid = sp[0].decode("ascii", errors="ignore")
        name = sp[1] if len(sp) > 1 else b""
        if re.fullmatch(r"[0-9a-f]{40}", oid):
            res.append((oid, name))
    return res


def _scan_strict_release(result: ScanResult, cwd: Path, patterns: List[re.Pattern], terms: Optional[Sequence[str]], max_bytes: int, head: str, base: str) -> None:
    term_views = _normalize_terms(terms)
    # validate SHAs
    if not _validate_sha(head) or not _validate_sha(base):
        raise ScanError(EXIT_CONFIG, "head and base must be full 40-hex SHAs")
    # verify objects exist
    if not _object_exists(f"{head}^{{commit}}", cwd):
        raise ScanError(EXIT_EXEC, "head commit object not found")
    if not _object_exists(f"{base}^{{commit}}", cwd):
        raise ScanError(EXIT_EXEC, "base commit object not found")
    # shallow check
    if _is_shallow(cwd):
        raise ScanError(EXIT_INCOMPLETE, "repository is shallow")

    # commits in base..head
    revs_out = _git_stdout(["rev-list", f"{base}..{head}"], cwd, context="git rev-list")
    revs = [l.decode("ascii", errors="ignore").strip() for l in revs_out.splitlines() if l.strip()]
    # empty range is INCOMPLETE? spec says "empty commit range" -> INCOMPLETE
    if not revs:
        # still scan head tree/names? spec says "empty commit range; ..." as INCOMPLETE
        raise ScanError(EXIT_INCOMPLETE, "commit range is empty")

    # scan commit metadata
    for oid in revs:
        if not re.fullmatch(r"[0-9a-f]{40}", oid):
            continue
        # read commit object
        raw = _git_stdout(["cat-file", "commit", oid], cwd, context="git cat-file commit")
        # R19-13: apply max-bytes cap to per-commit object reads.
        if len(raw) > max_bytes:
            raise ScanError(EXIT_INCOMPLETE, "scanned object exceeds size limit")
        # scan first block + message (author/committer lines and message body)
        # raw commit format: headers\n\nmessage
        # scan the whole thing as bytes (includes author/committer)
        result.counts["scanned_commits"] += 1
        result.add_named_item("commit_metadata", raw, patterns, term_views)

    # file names: ls-tree -r -z --full-tree <head> names + per-commit historical names.
    # R19-05: do not use rev-list --objects names (newline/C-quoting unsafe); collect
    # NUL-safely via per-commit git ls-tree -r -z --full-tree.
    name_blobs: List[bytes] = []
    seen_names: set = set()

    def _add_name(name: bytes) -> None:
        if name and name not in seen_names:
            seen_names.add(name)
            name_blobs.append(name)

    tree_entries = _collect_tree_blob_oids(head, cwd)
    for _, name in tree_entries:
        _add_name(name)
    for rev in revs:
        if not re.fullmatch(r"[0-9a-f]{40}", rev):
            continue
        for _, name in _collect_tree_blob_oids(rev, cwd):
            _add_name(name)

    for name in name_blobs:
        result.counts["scanned_names"] += 1
        result.add_named_item("file_name", name, patterns, term_views)

    # blobs: union of head-tree blobs (ls-tree) and rev-list --objects blobs
    blob_oids: List[str] = []
    seen_oids = set()
    for oid, _ in tree_entries:
        if oid not in seen_oids:
            seen_oids.add(oid)
            blob_oids.append(oid)
    # rev-list --objects includes commits/trees/blobs; we need blobs. Filter by checking type? 
    # But easier: ask cat-file --batch and see type; or use --objects --filter=object:type=blob (git >=2.19)
    # Use --filter=object:type=blob when possible.
    rev_blob_out = _run_git(["rev-list", "--objects", "--filter=object:type=blob", f"{base}..{head}"], cwd)
    if rev_blob_out.returncode == 0:
        for line in rev_blob_out.stdout.splitlines():
            if not line:
                continue
            sp = line.split(b" ", 1)
            oid = sp[0].decode("ascii", errors="ignore")
            if re.fullmatch(r"[0-9a-f]{40}", oid) and oid not in seen_oids:
                seen_oids.add(oid)
                blob_oids.append(oid)
    else:
        raise ScanError(EXIT_EXEC, "git history enumeration failed")

    # read blobs
    chunk = 256
    for i in range(0, len(blob_oids), chunk):
        batch = blob_oids[i:i+chunk]
        if not batch:
            continue
        inp = b"".join((o + "\n").encode("utf-8") for o in batch)
        cp = _run_git(["cat-file", "--batch"], cwd, input_bytes=inp)
        if cp.returncode != 0:
            raise ScanError(EXIT_EXEC, "git cat-file failed")
        out = cp.stdout
        pos = 0
        bi = 0
        while pos < len(out) and bi < len(batch):
            nl = out.find(b"\n", pos)
            if nl == -1:
                raise ScanError(EXIT_EXEC, "git cat-file returned malformed output")
            header = out[pos:nl]
            pos = nl + 1
            if header.endswith(b" missing"):
                raise ScanError(EXIT_EXEC, "git object missing")
            parts = header.rsplit(b" ", 2)
            if len(parts) != 3:
                raise ScanError(EXIT_EXEC, "git cat-file returned malformed output")
            _oid_b, typ_b, size_b = parts
            try:
                size = int(size_b.decode("ascii"))
            except Exception:
                raise ScanError(EXIT_EXEC, "git cat-file returned malformed output")
            if size > max_bytes:
                # need to skip content but still advance; oversize in strict/release -> INCOMPLETE
                raise ScanError(EXIT_INCOMPLETE, "scanned object exceeds size limit")
            end = pos + size
            if end > len(out):
                raise ScanError(EXIT_EXEC, "git cat-file returned truncated output")
            content = out[pos:end]
            pos = end
            if pos < len(out) and out[pos:pos+1] == b"\n":
                pos += 1
            typ = typ_b.decode("ascii", errors="ignore")
            if typ == "blob":
                result.counts["scanned_blobs"] += 1
                result.add_named_item("blob_content", content, patterns, term_views)
            # commits/trees encountered in fallback are ignored
            bi += 1

    # Re-verify head/base still exist at end
    if not _object_exists(f"{head}^{{commit}}", cwd):
        raise ScanError(EXIT_EXEC, "head commit object not found")
    if not _object_exists(f"{base}^{{commit}}", cwd):
        raise ScanError(EXIT_EXEC, "base commit object not found")


# --- Metadata / artifacts ---

def _scan_metadata_files(result: ScanResult, paths: Sequence[str], patterns: List[re.Pattern], terms: Optional[Sequence[str]], max_bytes: int) -> None:
    for s in paths:
        p = Path(s)
        if not p.exists():
            raise ScanError(EXIT_INCOMPLETE, "metadata file is missing")
        # must be regular file (not symlink)
        if p.is_symlink():
            raise ScanError(EXIT_INCOMPLETE, "metadata file is not a regular file")
        if not p.is_file():
            raise ScanError(EXIT_INCOMPLETE, "metadata file is not a regular file")
        try:
            size = p.stat().st_size
        except Exception:
            raise ScanError(EXIT_INCOMPLETE, "metadata file could not be read")
        if size > max_bytes:
            raise ScanError(EXIT_INCOMPLETE, "metadata file exceeds size limit")
        try:
            data = p.read_bytes()
        except Exception:
            raise ScanError(EXIT_INCOMPLETE, "metadata file could not be read")
        if not data.strip():
            raise ScanError(EXIT_INCOMPLETE, "metadata file is empty")
        result.counts["scanned_metadata_files"] += 1
        result.add_named_item("metadata", data, patterns, terms)


def _parse_manifest(path: str, max_bytes: int) -> List[Dict[str, str]]:
    p = Path(path)
    if not p.exists() or not p.is_file() or p.is_symlink():
        # unreadable/missing manifest file -> INCOMPLETE? spec says "unreadable artifact/manifest file -> INCOMPLETE(2)"
        # but also malformed manifest JSON -> INPUT_ERROR(4)
        if not p.exists():
            raise ScanError(EXIT_INCOMPLETE, "artifacts manifest is missing")
        if p.is_symlink() or not p.is_file():
            raise ScanError(EXIT_INCOMPLETE, "artifacts manifest is not a regular file")
    try:
        size = p.stat().st_size
    except Exception:
        raise ScanError(EXIT_INCOMPLETE, "artifacts manifest could not be read")
    if size > max_bytes:
        raise ScanError(EXIT_INCOMPLETE, "artifacts manifest exceeds size limit")
    try:
        data = p.read_bytes()
    except Exception:
        raise ScanError(EXIT_INCOMPLETE, "artifacts manifest could not be read")
    try:
        obj = json.loads(data.decode("utf-8"))
    except Exception:
        raise ScanError(EXIT_INPUT, "artifacts manifest is not valid JSON")
    if not isinstance(obj, dict):
        raise ScanError(EXIT_INPUT, "artifacts manifest is malformed")
    arts = obj.get("artifacts")
    if not isinstance(arts, list):
        raise ScanError(EXIT_INPUT, "artifacts manifest is malformed")
    out: List[Dict[str, str]] = []
    for item in arts:
        if not isinstance(item, dict):
            raise ScanError(EXIT_INPUT, "artifacts manifest is malformed")
        path_v = item.get("path")
        sha_v = item.get("sha256")
        if not isinstance(path_v, str) or not isinstance(sha_v, str):
            raise ScanError(EXIT_INPUT, "artifacts manifest is malformed")
        if not re.fullmatch(r"[0-9a-f]{64}", sha_v):
            raise ScanError(EXIT_INPUT, "artifacts manifest is malformed")
        out.append({"path": path_v, "sha256": sha_v})
    return out


def _scan_artifacts(result: ScanResult, manifest_path: str, patterns: List[re.Pattern], terms: Optional[Sequence[str]], max_bytes: int) -> None:
    artifacts = _parse_manifest(manifest_path, max_bytes)
    if len(artifacts) == 0:
        raise ScanError(EXIT_INCOMPLETE, "artifacts manifest is empty")
    for art in artifacts:
        p = Path(art["path"])
        if p.is_symlink():
            raise ScanError(EXIT_INPUT, "artifact path is a symlink")
        if not p.exists():
            raise ScanError(EXIT_INCOMPLETE, "artifact file is missing")
        if not p.is_file():
            raise ScanError(EXIT_INCOMPLETE, "artifact path is not a regular file")
        try:
            size = p.stat().st_size
        except Exception:
            raise ScanError(EXIT_INCOMPLETE, "artifact file could not be read")
        if size > max_bytes:
            raise ScanError(EXIT_INCOMPLETE, "artifact file exceeds size limit")
        try:
            data = p.read_bytes()
        except Exception:
            raise ScanError(EXIT_INCOMPLETE, "artifact file could not be read")
        # sha256 must match (else FAIL artifact_hash_mismatch)
        import hashlib
        actual = hashlib.sha256(data).hexdigest()
        if actual != art["sha256"]:
            # This is a FAIL category artifact_hash_mismatch
            result.categories["artifact_hash_mismatch"] = result.categories.get("artifact_hash_mismatch", 0) + 1
            # still scan? spec says "sha256 must match (else FAIL artifact_hash_mismatch)..." 
            # scan it anyway? better to scan too so we don't miss other issues, but the fail is already recorded.
        result.counts["scanned_artifacts"] += 1
        result.add_named_item("artifact_content", data, patterns, terms)


# --- CLI / main ---

def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class _SafeArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        # Never echo offending values/usage (may contain secrets).
        raise SystemExit(3)


def _build_parser() -> argparse.ArgumentParser:
    p = _SafeArgumentParser(prog="privacy_check.py", add_help=True)
    p.add_argument("--mode", choices=["general", "strict", "release"], default="general")
    p.add_argument("--head")
    p.add_argument("--base")
    p.add_argument("--metadata-file", action="append", default=[])
    p.add_argument("--metadata-not-applicable", action="store_true")
    p.add_argument("--artifacts-manifest")
    p.add_argument("--dummy-denylist", action="store_true")
    p.add_argument("--json-out")
    p.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES)
    return p


def _verdict_label(mode: str, dummy: bool, passed: bool) -> str:
    if not passed:
        return "FAIL"
    return VERDICTS[(mode, dummy)]


def _emit(result: ScanResult, *, mode: str, dummy: bool, head: Optional[str], base: Optional[str],
          verdict: str, exit_code: int, json_out: Optional[str]) -> None:
    # Safe human output
    cats = {k: v for k, v in sorted(result.categories.items()) if v > 0}
    cat_str = "{" + ",".join(f"{k}:{v}" for k, v in cats.items()) + "}"
    head_s = head if head else "-"
    base_s = base if base else "-"
    commits = result.counts.get("scanned_commits", 0)
    blobs = result.counts.get("scanned_blobs", 0)
    line = f"privacy[{mode}]: {verdict} head={head_s} base={base_s} commits={commits} blobs={blobs} categories={cat_str}"

    obj = {
        "verdict": verdict,
        "mode": mode,
        "head": head,
        "base": base,
        "dummy": bool(dummy),
        "counts": dict(sorted(result.counts.items())),
        "categories": cats,
        "timestamp": _utc_now_iso(),
        "tool_version": TOOL_VERSION,
    }
    # R19-07: write JSON before printing human line so a JSON failure cannot
    # leave a PASS verdict line on stdout.
    if json_out:
        try:
            p = Path(json_out)
            p.write_text(json.dumps(obj, indent=2, sort_keys=False) + "\n", encoding="utf-8")
        except Exception:
            raise ScanError(EXIT_EXEC, "could not write JSON output")
    print(line)


def _run(args: argparse.Namespace) -> int:
    mode = args.mode
    dummy = bool(args.dummy_denylist)
    head = args.head
    base = args.base
    json_out = args.json_out
    max_bytes = args.max_bytes
    metadata_files = list(args.metadata_file or [])
    metadata_na = bool(args.metadata_not_applicable)
    artifacts_manifest = args.artifacts_manifest

    if max_bytes is None or max_bytes <= 0:
        raise ScanError(EXIT_CONFIG, "max-bytes must be positive")
    if dummy and mode == "general":
        raise ScanError(EXIT_CONFIG, "dummy denylist is not allowed in general mode")
    if metadata_na and metadata_files:
        # contradictory
        raise ScanError(EXIT_CONFIG, "metadata-not-applicable cannot be combined with metadata files")
    if mode in ("strict", "release"):
        if not head or not base:
            raise ScanError(EXIT_CONFIG, "head and base are required in strict/release mode")
        if not _validate_sha(head) or not _validate_sha(base):
            raise ScanError(EXIT_CONFIG, "head and base must be full 40-hex SHAs")
    else:
        # general: if head/base provided, validate format
        if head and not _validate_sha(head):
            raise ScanError(EXIT_CONFIG, "head must be a full 40-hex SHA")
        if base and not _validate_sha(base):
            raise ScanError(EXIT_CONFIG, "base must be a full 40-hex SHA")

    if artifacts_manifest and mode != "release":
        raise ScanError(EXIT_CONFIG, "artifacts manifest is only valid in release mode")
    if mode == "release" and not artifacts_manifest:
        raise ScanError(EXIT_INCOMPLETE, "release mode requires an artifacts manifest")

    cwd = Path.cwd()
    try:
        repo_root = _repo_root(cwd)
    except ScanError:
        if mode == "general":
            # general mode may still run without git? No, it uses git ls-files.
            raise
        raise

    # Load denylist
    terms = _load_denylist("OSS_PRIVACY_DENYLIST", repo_root, mode)
    # In general mode, if env var is set-but-invalid, _load_denylist raised CONFIG_ERROR.
    # If unset in general, terms is None. If set and valid in general, terms is list.

    # dummy-denylist means "this run used a dummy denylist" label; the denylist itself
    # still comes from env. For dummy runs, env must be set and valid.
    if dummy and not terms:
        raise ScanError(EXIT_CONFIG, "dummy denylist requires a configured denylist")
    term_views = _normalize_terms(terms)

    result = ScanResult()

    # Scan
    if mode == "general":
        _scan_general(result, cwd, PATH_PATTERNS, term_views, max_bytes)
    else:
        # strict/release
        _scan_strict_release(result, cwd, PATH_PATTERNS, term_views, max_bytes, head, base)

    # metadata
    if mode in ("strict", "release"):
        if not metadata_files and not metadata_na:
            raise ScanError(EXIT_INCOMPLETE, "strict/release mode requires metadata files or --metadata-not-applicable")
        if metadata_files:
            _scan_metadata_files(result, metadata_files, PATH_PATTERNS, term_views, max_bytes)
    else:
        # general: if metadata files provided, scan them too (harmless)
        if metadata_files:
            _scan_metadata_files(result, metadata_files, PATH_PATTERNS, term_views, max_bytes)

    # artifacts (release only)
    if mode == "release":
        _scan_artifacts(result, artifacts_manifest, PATH_PATTERNS, term_views, max_bytes)

    # Determine verdict
    failed = result.has_findings()
    if failed:
        verdict = "FAIL"
        exit_code = EXIT_FAIL
    else:
        verdict = _verdict_label(mode, dummy, True)
        exit_code = EXIT_PASS

    _emit(result, mode=mode, dummy=dummy, head=head, base=base, verdict=verdict, exit_code=exit_code, json_out=json_out)
    return exit_code


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as e:
        # argparse uses exit code 2 for usage errors; remap to INPUT_ERROR/CONFIG? 
        # "argparse errors must not echo denylist values..." plain argparse is fine.
        # Exit code 2 conflicts with INCOMPLETE; better map to CONFIGURATION_ERROR(3) for bad args.
        code = e.code if isinstance(e.code, int) else 2
        if code == 0:
            return 0
        _eprint("privacy: CONFIGURATION_ERROR invalid arguments")
        return EXIT_CONFIG
    result = ScanResult()
    try:
        return _run(args)
    except ScanError as e:
        # emit safe error line
        label_map = {
            EXIT_FAIL: "FAIL",
            EXIT_INCOMPLETE: "INCOMPLETE",
            EXIT_CONFIG: "CONFIGURATION_ERROR",
            EXIT_INPUT: "INPUT_ERROR",
            EXIT_EXEC: "EXECUTION_ERROR",
        }
        label = label_map.get(e.exit_code, "EXECUTION_ERROR")
        # safe line
        mode = getattr(args, "mode", "general")
        head = getattr(args, "head", None)
        base = getattr(args, "base", None)
        head_s = head if isinstance(head, str) and _validate_sha(head) else (head if isinstance(head, str) else "-")
        base_s = base if isinstance(base, str) and _validate_sha(base) else (base if isinstance(base, str) else "-")
        # do not echo non-sha values that might be weird; just show dash when not sha
        if not (isinstance(head, str) and _validate_sha(head)):
            head_s = "-"
        if not (isinstance(base, str) and _validate_sha(base)):
            base_s = "-"
        # counts/categories empty for errors
        print(f"privacy[{mode}]: {label} head={head_s} base={base_s} commits=0 blobs=0 categories={{}}")
        obj = {
            "verdict": label,
            "mode": mode,
            "head": head if isinstance(head, str) and _validate_sha(head) else None,
            "base": base if isinstance(base, str) and _validate_sha(base) else None,
            "dummy": bool(getattr(args, "dummy_denylist", False)),
            "counts": dict(sorted(result.counts.items())),
            "categories": {},
            "timestamp": _utc_now_iso(),
            "tool_version": TOOL_VERSION,
        }
        json_out = getattr(args, "json_out", None)
        if isinstance(json_out, str) and json_out:
            try:
                Path(json_out).write_text(json.dumps(obj, indent=2, sort_keys=False) + "\n", encoding="utf-8")
            except Exception:
                _eprint("privacy: EXECUTION_ERROR could not write JSON output")
        return e.exit_code
    except KeyboardInterrupt:
        _eprint("privacy: EXECUTION_ERROR interrupted")
        return EXIT_EXEC
    except Exception:
        # Never traceback with secrets
        _eprint("privacy: EXECUTION_ERROR unexpected failure")
        mode = getattr(args, "mode", "general") if "args" in locals() else "general"
        json_out = getattr(args, "json_out", None) if "args" in locals() else None
        if isinstance(json_out, str) and json_out:
            obj = {
                "verdict": "EXECUTION_ERROR",
                "mode": mode,
                "head": None,
                "base": None,
                "dummy": bool(getattr(args, "dummy_denylist", False)) if "args" in locals() else False,
                "counts": dict(sorted(ScanResult().counts.items())),
                "categories": {},
                "timestamp": _utc_now_iso(),
                "tool_version": TOOL_VERSION,
            }
            try:
                Path(json_out).write_text(json.dumps(obj, indent=2, sort_keys=False) + "\n", encoding="utf-8")
            except Exception:
                _eprint("privacy: EXECUTION_ERROR could not write JSON output")
        return EXIT_EXEC


if __name__ == "__main__":
    raise SystemExit(main())
