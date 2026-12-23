#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run the BiosDevKit 3DO profile validator as a project quality gate.

The 3DO-capable BiosDevKit lives on the ``mao2009/3do-platform`` branch.  A
constant in this file is not proof that the validator that actually ran is the
pinned one, so the gate verifies the installed artifact:

* the validator binary SHA-256 matches :data:`PINNED_BINARY_SHA256`,
* ``biosdevkit --version`` reports :data:`PINNED_VERSION`,
* a source checkout, when one is selected, is at :data:`PINNED_COMMIT` and
  clean (a dirty checkout is a dirty build).

It then runs ``validate-3do --json`` with bounded time and output, and checks
the report structurally: status, summary counts, required checks, ROM/ELF
identity and exit-code consistency.  A SKIP of the validator is never a PASS:
only optional mode may skip, and only when no explicitly selected binary is
missing.

Binary selection precedence (first match wins, no fallback from an explicit
choice):

1. ``--biosdevkit PATH``
2. ``$BIOSDEVKIT``
3. ``~/src/BiosDevKit/target/release/biosdevkit``

An explicitly selected binary that is missing, not executable, or the wrong
version fails the gate.  Only the default path may be absent, and only
optional mode turns that into SKIP.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import selectors
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

# --- pin ------------------------------------------------------------------
# The 3DO profile commit these values were established from.  The commit is
# checked against a source checkout when one is selected; the version and the
# binary digest are checked against the installed validator.
PINNED_COMMIT = "9aaa99dd771f9aeeb5ad2fed6a2bc958cfbd7885"
PINNED_VERSION = "0.1.0"
# sha256 of target/release/biosdevkit built from PINNED_COMMIT.
PINNED_BINARY_SHA256 = (
    "6e0e934d964a91a2c616d39182cd5b6edb1ddca4796f46be19fcb457948455bd"
)
DEFAULT_REPO = Path.home() / "src" / "BiosDevKit"

# --- limits ---------------------------------------------------------------
DEFAULT_TIMEOUT = 60.0
DEFAULT_MAX_STDOUT = 4 * 1024 * 1024
DEFAULT_MAX_STDERR = 1 * 1024 * 1024
DEFAULT_MAX_JSON = 4 * 1024 * 1024
MAX_JSON_DEPTH = 32
VERSION_TIMEOUT = 10.0
VERSION_MAX_STDOUT = 4096
VERSION_MAX_STDERR = 4096
READ_CHUNK = 65536

# The report shape the pinned 3DO profile emits.  A check that disappears is a
# contract change, not a pass.
REQUIRED_ROM_CHECKS = (
    "rom.sha256",
    "rom.size",
    "rom.placement",
    "rom.vector_table",
    "rom.romtag_table",
    "rom.romtag_records",
    "rom.dipir_tag",
    "rom.dipir_table",
    "rom.kernel_tag",
    "rom.padding",
)
REQUIRED_ELF_CHECKS = (
    "elf.header",
    "elf.endianness",
    "elf.machine",
    "elf.type",
    "elf.entry",
    "elf.entry_segment",
    "elf.program_headers",
    "elf.segment_overlaps",
    "elf.sections",
    "elf.section_overlaps",
    "elf.memory_map",
    "elf.resident",
    "elf.resident_load",
    "elf.dipir_table",
    "elf.resident_symbols",
    "elf.exception_vectors",
    "elf.isa_armv3",
)
REQUIRED_CROSS_CHECKS = ("cross.resident", "cross.kernel")
CHECK_STATUSES = frozenset({"pass", "fail", "warn", "skip"})
SUMMARY_KEYS = ("pass", "fail", "warn", "skip")
SUPPORTED_SCHEMA_VERSIONS = frozenset({1})

# WARN is tolerated only for a documented, approved exception.  The pinned
# image has exactly one: the first-stage ROM vector page.  The real vector
# page is installed at runtime by install_vectors() in low DRAM, so the
# warning describes the static ROM page, not the running system.
APPROVED_WARNS = {
    "rom.vector_table": (
        "first-stage ROM vector page; install_vectors() writes all eight "
        "entries in low DRAM at runtime"
    ),
}

CI_ENV_VARS = ("CI", "GITHUB_ACTIONS", "GITLAB_CI", "BUILDKITE", "JENKINS_URL")

MODES = ("optional", "required", "strict")

# Distinguishes "the report did not parse" from a JSON document that parses
# to null.
_UNPARSED = object()


# --- process execution ----------------------------------------------------
@dataclass
class CommandResult:
    stdout: bytes = b""
    stderr: bytes = b""
    returncode: int | None = None
    timed_out: bool = False
    stdout_truncated: bool = False
    stderr_truncated: bool = False
    error: str | None = None

    def stderr_text(self) -> str:
        return self.stderr.decode("utf-8", "replace")


def _kill_process_group(proc: subprocess.Popen[bytes]) -> None:
    """Kill the validator and any children it spawned."""
    if proc.poll() is not None:
        return
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.kill()
        except OSError:
            pass


def _drain(proc: subprocess.Popen[bytes], result: CommandResult,
           limits: dict[str, int], buffers: dict[str, bytearray]) -> None:
    """Read whatever is left after the child is gone, still bounded."""
    try:
        rest_out, rest_err = proc.communicate(timeout=5)
    except subprocess.TimeoutExpired:
        _kill_process_group(proc)
        try:
            rest_out, rest_err = proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            return
    for name, rest in (("stdout", rest_out), ("stderr", rest_err)):
        buffer = buffers[name]
        room = limits[name] - len(buffer)
        if room > 0:
            buffer += rest[:room]
        if len(rest) > max(room, 0):
            setattr(result, f"{name}_truncated", True)


def run_bounded(command: list[str], *, timeout: float, max_stdout: int,
                max_stderr: int) -> CommandResult:
    """Run *command* with a deadline and streaming output caps.

    Output is read incrementally; exceeding a cap or the deadline kills the
    whole process group instead of waiting for the child to finish writing.
    """
    result = CommandResult()
    try:
        proc = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
    except OSError as error:
        result.error = f"cannot execute {command[0]}: {error}"
        return result

    limits = {"stdout": max_stdout, "stderr": max_stderr}
    buffers: dict[str, bytearray] = {"stdout": bytearray(), "stderr": bytearray()}
    selector = selectors.DefaultSelector()
    try:
        for name, pipe in (("stdout", proc.stdout), ("stderr", proc.stderr)):
            assert pipe is not None
            os.set_blocking(pipe.fileno(), False)
            selector.register(pipe.fileno(), selectors.EVENT_READ, name)

        deadline = time.monotonic() + timeout
        while selector.get_map():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                result.timed_out = True
                _kill_process_group(proc)
                break
            events = selector.select(remaining)
            if not events:
                if proc.poll() is not None:
                    break
                continue
            for key, _ in events:
                name = key.data
                try:
                    chunk = os.read(key.fd, READ_CHUNK)
                except BlockingIOError:
                    continue
                except OSError:
                    chunk = b""
                if not chunk:
                    selector.unregister(key.fd)
                    continue
                buffer = buffers[name]
                room = limits[name] - len(buffer)
                if room > 0:
                    buffer += chunk[:room]
                if len(chunk) > max(room, 0):
                    setattr(result, f"{name}_truncated", True)
                    _kill_process_group(proc)
    finally:
        selector.close()
        _drain(proc, result, limits, buffers)
        try:
            result.returncode = proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            _kill_process_group(proc)
            try:
                result.returncode = proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                result.returncode = None
        result.stdout = bytes(buffers["stdout"])
        result.stderr = bytes(buffers["stderr"])
    return result


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(READ_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


# --- tool resolution ------------------------------------------------------
def resolve_tool(explicit: str | None) -> tuple[Path, str]:
    """Return (path, origin).  The first explicitly selected path wins."""
    if explicit is not None:
        return Path(explicit).expanduser(), "explicit"
    env = os.environ.get("BIOSDEVKIT")
    if env:
        return Path(env).expanduser(), "environment"
    return DEFAULT_REPO / "target" / "release" / "biosdevkit", "default"


def tool_problem(path: Path) -> str | None:
    if not path.exists():
        return "not found"
    if not path.is_file():
        return "not a regular file"
    if not os.access(path, os.X_OK):
        return "not executable"
    return None


# --- provenance -----------------------------------------------------------
def _git(repo: Path, *args: str) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo), *args],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            timeout=20,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return 1, "", str(error)
    return proc.returncode, proc.stdout, proc.stderr


def _worktrees_at(repo: Path, commit: str) -> list[Path]:
    code, out, _ = _git(repo, "worktree", "list", "--porcelain")
    if code != 0:
        return []
    worktrees: list[Path] = []
    current: Path | None = None
    head: str | None = None
    for line in out.splitlines() + [""]:
        if line.startswith("worktree "):
            current = Path(line[len("worktree "):])
        elif line.startswith("HEAD "):
            head = line[len("HEAD "):].strip()
        elif line == "" and current is not None:
            if head == commit:
                worktrees.append(current)
            current, head = None, None
    return worktrees


def check_source(repo: Path, errors: list[str], notes: list[str]) -> None:
    """Check that a source checkout for the pin is present and clean."""
    if not repo.exists():
        errors.append(f"source checkout {repo} does not exist")
        return
    code, out, err = _git(repo, "rev-parse", "HEAD")
    if code != 0:
        errors.append(f"source checkout {repo} is not a git repository: "
                      f"{err.strip() or out.strip()}")
        return
    head = out.strip()
    selected = repo
    if head != PINNED_COMMIT:
        candidates = _worktrees_at(repo, PINNED_COMMIT)
        if not candidates:
            errors.append(
                f"source HEAD {head[:12]} does not match pinned commit "
                f"{PINNED_COMMIT[:12]}"
            )
            return
        selected = candidates[0]
        notes.append(f"source pin checked out at {selected} (repo HEAD {head[:12]})")
    code, out, _ = _git(selected, "status", "--porcelain")
    if code != 0:
        errors.append(f"cannot read the status of {selected}")
        return
    dirty = [line for line in out.splitlines() if line.strip()]
    if dirty:
        shown = ", ".join(line[:80] for line in dirty[:5])
        more = "" if len(dirty) <= 5 else f" (+{len(dirty) - 5} more)"
        errors.append(f"dirty source checkout {selected}: {shown}{more}")


def check_version(tool: Path, timeout: float, errors: list[str]) -> None:
    result = run_bounded(
        [str(tool), "--version"], timeout=min(timeout, VERSION_TIMEOUT),
        max_stdout=VERSION_MAX_STDOUT, max_stderr=VERSION_MAX_STDERR,
    )
    if result.error:
        errors.append(result.error)
        return
    if result.timed_out:
        errors.append(f"{tool} --version timed out")
        return
    if result.returncode != 0:
        errors.append(f"{tool} --version failed with exit {result.returncode}")
        return
    lines = result.stdout.decode("utf-8", "replace").strip().splitlines()
    if not lines:
        errors.append(f"{tool} --version printed nothing")
        return
    match = re.match(r"^biosdevkit\s+(\S+)$", lines[0].strip())
    if not match:
        errors.append(f"unrecognised version output: {lines[0]!r}")
        return
    version = match.group(1)
    if version != PINNED_VERSION:
        errors.append(
            f"validator version {version!r} does not match pinned "
            f"{PINNED_VERSION!r}"
        )
    if "dirty" in version.lower():
        errors.append(f"validator reports a dirty build: {version!r}")


def check_provenance(tool: Path, source: Path | None, timeout: float,
                     errors: list[str], notes: list[str]) -> None:
    try:
        digest = sha256_file(tool)
    except OSError as error:
        errors.append(f"cannot read {tool}: {error}")
    else:
        if digest != PINNED_BINARY_SHA256:
            errors.append(
                f"validator SHA-256 {digest} does not match pinned "
                f"{PINNED_BINARY_SHA256}"
            )
        else:
            notes.append(f"validator SHA-256 matches the pin ({digest[:12]}...)")
    check_version(tool, timeout, errors)
    if source is not None:
        check_source(source, errors, notes)


# --- JSON report validation ----------------------------------------------
class ReportError(ValueError):
    """The report itself is unusable (empty, invalid, wrong shape)."""


def _reject_constant(value: str) -> Any:
    raise ReportError(f"non-finite JSON number {value!r}")


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ReportError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def _check_depth(value: Any, limit: int = MAX_JSON_DEPTH) -> None:
    stack: list[tuple[Any, int]] = [(value, 1)]
    while stack:
        item, depth = stack.pop()
        if depth > limit:
            raise ReportError(f"JSON nesting exceeds {limit} levels")
        if isinstance(item, dict):
            stack.extend((child, depth + 1) for child in item.values())
        elif isinstance(item, list):
            stack.extend((child, depth + 1) for child in item)


def parse_report(raw: bytes, max_json: int) -> Any:
    if not raw.strip():
        raise ReportError("empty JSON report")
    if len(raw) > max_json:
        raise ReportError(f"JSON report is {len(raw)} bytes, over the {max_json} cap")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ReportError(f"report is not valid UTF-8: {error}") from error
    try:
        value = json.loads(
            text, object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
        )
    except ReportError:
        raise
    except RecursionError as error:
        raise ReportError("JSON nesting is too deep to parse") from error
    except json.JSONDecodeError as error:
        raise ReportError(f"invalid JSON: {error}") from error
    _check_depth(value)
    return value


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _identity_value(report: dict[str, Any], kind: str,
                    field: str) -> tuple[bool, Any]:
    """Find an identity field in the top level or under ``artifacts``."""
    direct_key = f"{kind}_{field}"
    if direct_key in report:
        return True, report[direct_key]
    artifacts = report.get("artifacts")
    if isinstance(artifacts, dict):
        entry = artifacts.get(kind)
        if isinstance(entry, dict) and field in entry:
            return True, entry[field]
    return False, None


def _check_identity(report: dict[str, Any], kind: str, data: bytes | None,
                    errors: list[str]) -> None:
    if data is None:
        return
    digest = hashlib.sha256(data).hexdigest()
    present, reported = _identity_value(report, kind, "sha256")
    if present:
        if not isinstance(reported, str):
            errors.append(f"{kind} identity sha256 is not a string")
        elif reported.lower() != digest:
            errors.append(
                f"{kind} identity {reported} does not match input {digest}"
            )
    present, size = _identity_value(report, kind, "size")
    if present:
        if not _is_int(size) or size < 0:
            errors.append(f"{kind} identity size is not a non-negative integer")
        elif size != len(data):
            errors.append(f"{kind} identity size {size} does not match input {len(data)}")


def validate_report(report: Any, *, rom: bytes, elf: bytes | None,
                    exit_code: int | None, approved_warns: set[str],
                    timed_out: bool = False) -> list[str]:
    """Return every reason the report is not an acceptable PASS."""
    errors: list[str] = []
    if timed_out:
        errors.append("validator timed out")
    if not isinstance(report, dict):
        kind = type(report).__name__
        return [f"report is {kind}, expected a JSON object"]

    # schema / tool build information, when the validator emits it
    schema_version = report.get("schema_version")
    if schema_version is not None:
        if not _is_int(schema_version):
            errors.append("schema_version is not an integer")
        elif schema_version not in SUPPORTED_SCHEMA_VERSIONS:
            errors.append(f"unsupported schema_version {schema_version}")
    tool = report.get("tool")
    if tool is not None:
        if not isinstance(tool, dict):
            errors.append("tool build information is not an object")
        else:
            if "version" in tool and tool["version"] != PINNED_VERSION:
                errors.append(
                    f"tool version {tool['version']!r} does not match pin "
                    f"{PINNED_VERSION!r}"
                )
            if "commit" in tool and tool["commit"] != PINNED_COMMIT:
                errors.append(
                    f"tool commit {tool['commit']!r} does not match pin "
                    f"{PINNED_COMMIT!r}"
                )
            if tool.get("dirty") is True:
                errors.append("tool reports a dirty build")

    platform = report.get("platform")
    if platform != "3do":
        errors.append(f"platform {platform!r} is not '3do'")

    status = report.get("status")
    if status not in ("pass", "fail"):
        errors.append(f"unknown report status {status!r}")
    elif status == "fail":
        errors.append("report status is FAIL")

    summary = report.get("summary")
    counts: dict[str, int] = {}
    if summary is None:
        errors.append("summary is missing or null")
    elif not isinstance(summary, dict):
        errors.append(f"summary is {type(summary).__name__}, expected an object")
    else:
        for key in SUMMARY_KEYS:
            value = summary.get(key)
            if value is None:
                errors.append(f"summary.{key} is missing")
            elif not _is_int(value):
                errors.append(f"summary.{key} is not an integer")
            elif value < 0:
                errors.append(f"summary.{key} is negative ({value})")
            else:
                counts[key] = value
        extra = sorted(set(summary) - set(SUMMARY_KEYS))
        if extra:
            errors.append(f"summary has unknown counts: {', '.join(extra)}")

    checks = report.get("checks")
    actual: dict[str, int] = {key: 0 for key in SUMMARY_KEYS}
    seen: dict[str, str] = {}
    if not isinstance(checks, list):
        errors.append("checks is missing or is not a list")
        checks = []
    for index, check in enumerate(checks):
        if not isinstance(check, dict):
            errors.append(f"checks[{index}] is not an object")
            continue
        check_id = check.get("id")
        check_status = check.get("status")
        detail = check.get("detail")
        if not isinstance(check_id, str) or not check_id:
            errors.append(f"checks[{index}].id is not a non-empty string")
            continue
        if check_id in seen:
            errors.append(f"duplicate check id {check_id!r}")
        seen[check_id] = str(check_status)
        if check_status not in CHECK_STATUSES:
            errors.append(f"check {check_id}: unknown status {check_status!r}")
            continue
        actual[check_status] += 1
        if not isinstance(detail, str):
            errors.append(f"check {check_id}: detail is not a string")
        if check_status == "fail":
            errors.append(f"check {check_id} failed: {detail}")
        elif check_status == "skip":
            errors.append(f"check {check_id} was skipped; SKIP is not PASS")
        elif check_status == "warn" and check_id not in approved_warns:
            errors.append(f"check {check_id}: unapproved warning: {detail}")

    if summary is not None and isinstance(summary, dict) and counts:
        for key in SUMMARY_KEYS:
            if key in counts and counts[key] != actual[key]:
                errors.append(
                    f"summary.{key}={counts[key]} but checks contain "
                    f"{actual[key]}"
                )
        if sum(counts.values()) != len(checks):
            errors.append(
                f"summary counts add up to {sum(counts.values())}, "
                f"but there are {len(checks)} checks"
            )
    if actual["fail"]:
        errors.append(f"{actual['fail']} check(s) failed")
    if actual["skip"]:
        errors.append(f"{actual['skip']} check(s) skipped")

    required: list[str] = list(REQUIRED_ROM_CHECKS)
    if elf is not None:
        required += REQUIRED_ELF_CHECKS
        required += REQUIRED_CROSS_CHECKS
    for check_id in required:
        if check_id not in seen:
            errors.append(f"required check {check_id} is missing")
        elif seen[check_id] == "skip":
            errors.append(f"required check {check_id} is skipped")
        elif seen[check_id] == "fail":
            pass  # already reported above
        elif seen[check_id] == "warn" and check_id not in approved_warns:
            pass  # already reported above

    # ROM identity is emitted by the pinned validator as rom.sha256.
    if "rom.sha256" in seen:
        rom_check = next(c for c in checks if isinstance(c, dict)
                         and c.get("id") == "rom.sha256")
        expected = hashlib.sha256(rom).hexdigest()
        if rom_check.get("detail") != expected:
            errors.append(
                f"rom.sha256 check {rom_check.get('detail')!r} does not match "
                f"input {expected}"
            )
    if "rom.size" in seen:
        rom_check = next(c for c in checks if isinstance(c, dict)
                         and c.get("id") == "rom.size")
        match = re.match(r"^(\d+) bytes", str(rom_check.get("detail", "")))
        if not match:
            errors.append("rom.size check has no byte count")
        elif int(match.group(1)) != len(rom):
            errors.append(
                f"rom.size check {match.group(1)} does not match input {len(rom)}"
            )
    _check_identity(report, "rom", rom, errors)
    _check_identity(report, "elf", elf, errors)

    # ELF digest is not emitted by the pinned validator yet; when it appears as
    # a check, bind it to the file the gate actually passed.
    if elf is not None and "elf.sha256" in seen:
        elf_check = next(c for c in checks if isinstance(c, dict)
                         and c.get("id") == "elf.sha256")
        expected = hashlib.sha256(elf).hexdigest()
        if elf_check.get("detail") != expected:
            errors.append(
                f"elf.sha256 check {elf_check.get('detail')!r} does not match "
                f"input {expected}"
            )

    # Exit code and status must tell the same story.
    if exit_code != 0:
        errors.append(f"validator exited {exit_code}")
    if exit_code == 0:
        if status != "pass":
            errors.append(f"validator exited 0 but report status is {status!r}")
        if actual["fail"] or counts.get("fail"):
            errors.append("validator exited 0 but the report contains failures")
    return errors


# --- main -----------------------------------------------------------------
def _ci_environment() -> str | None:
    for name in CI_ENV_VARS:
        value = os.environ.get(name)
        if value and value.lower() not in ("0", "false", "no"):
            return name
    return None


def _read_input(path: str, label: str, errors: list[str]) -> bytes | None:
    try:
        return Path(path).read_bytes()
    except OSError as error:
        errors.append(f"cannot read {label} {path}: {error}")
        return None


def _print_notes(notes: Iterable[str]) -> None:
    for note in notes:
        print(f"biosdevkit: note: {note}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the pinned BiosDevKit 3DO validator as a quality gate",
        epilog="An explicitly selected binary is never silently replaced. "
               "Only optional mode may SKIP, and only when the default path "
               "is absent.",
    )
    parser.add_argument("--rom", required=True, help="1 MiB 3DO boot ROM")
    parser.add_argument("--elf", help="ARM ELF the ROM was linked from")
    parser.add_argument("--biosdevkit", help="validator binary (overrides $BIOSDEVKIT)")
    parser.add_argument("--source", help="BiosDevKit source checkout to verify "
                        "(default in strict mode: $BIOSDEVKIT_SOURCE or "
                        "~/src/BiosDevKit)")
    parser.add_argument("--mode", choices=MODES, default="required",
                        help="optional allows SKIP when the default tool is "
                             "absent; required fails; strict also requires a "
                             "verified source checkout (default: required)")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT,
                        help=f"validator time limit in seconds (default: {DEFAULT_TIMEOUT:g})")
    parser.add_argument("--max-stdout", type=int, default=DEFAULT_MAX_STDOUT,
                        help="stdout cap in bytes")
    parser.add_argument("--max-stderr", type=int, default=DEFAULT_MAX_STDERR,
                        help="stderr cap in bytes")
    parser.add_argument("--max-json", type=int, default=DEFAULT_MAX_JSON,
                        help="JSON report cap in bytes")
    parser.add_argument("--allow-warn", action="append", default=[],
                        metavar="CHECK_ID",
                        help="approve an additional warning check (repeatable)")
    args = parser.parse_args(argv)

    if args.timeout <= 0 or args.max_stdout <= 0 or args.max_stderr <= 0 or args.max_json <= 0:
        parser.error("timeout and output caps must be positive")

    mode = args.mode
    notes: list[str] = []
    ci = _ci_environment()
    if mode == "optional" and ci is not None:
        mode = "required"
        notes.append(f"{ci} is set: optional mode is upgraded to required")

    errors: list[str] = []
    approved_warns = set(APPROVED_WARNS) | set(args.allow_warn)

    rom = _read_input(args.rom, "ROM", errors)
    elf = _read_input(args.elf, "ELF", errors) if args.elf else None

    tool, origin = resolve_tool(args.biosdevkit)
    problem = tool_problem(tool)
    if problem is not None:
        if origin == "default" and problem == "not found" \
                and mode == "optional" and not errors:
            print(f"SKIP: biosdevkit not found at {tool} (pinned commit "
                  f"{PINNED_COMMIT[:12]})")
            print("      build it with: cargo build --release "
                  "(branch mao2009/3do-platform)")
            return 0
        errors.append(f"biosdevkit ({origin}) {tool}: {problem}")

    source: Path | None = None
    if args.source:
        source = Path(args.source).expanduser()
    elif mode == "strict":
        env_source = os.environ.get("BIOSDEVKIT_SOURCE")
        source = Path(env_source).expanduser() if env_source else DEFAULT_REPO

    if errors:
        # An unusable explicit binary or unreadable input is a FAIL, never a SKIP.
        for note in notes:
            print(f"biosdevkit: note: {note}")
        for error in errors:
            print(f"FAIL: {error}", file=sys.stderr)
        return 1

    assert rom is not None
    check_provenance(tool, source, args.timeout, errors, notes)

    command = [str(tool), "validate-3do", "--rom", args.rom]
    if args.elf:
        command += ["--elf", args.elf]
    command.append("--json")
    result = run_bounded(command, timeout=args.timeout,
                         max_stdout=args.max_stdout,
                         max_stderr=args.max_stderr)

    stdout_text = result.stdout.decode("utf-8", "replace")
    if stdout_text and not result.stdout_truncated:
        print(stdout_text, end="" if stdout_text.endswith("\n") else "\n")
    elif result.stdout_truncated:
        print("biosdevkit: validator stdout exceeded the cap", file=sys.stderr)
    if result.stderr:
        print(result.stderr.decode("utf-8", "replace"),
              end="" if result.stderr.endswith(b"\n") else "\n", file=sys.stderr)

    if result.error:
        errors.append(result.error)
    if result.timed_out:
        errors.append(f"validator timed out after {args.timeout:g}s")
    if result.returncode not in (0, None):
        errors.append(f"validator exited {result.returncode}")
    if result.stdout_truncated:
        errors.append(f"validator stdout exceeded {args.max_stdout} bytes")
    if result.stderr_truncated:
        errors.append(f"validator stderr exceeded {args.max_stderr} bytes")

    report: Any = _UNPARSED
    if not result.timed_out and not result.stdout_truncated:
        try:
            report = parse_report(result.stdout, args.max_json)
        except ReportError as error:
            errors.append(str(error))

    if report is not _UNPARSED:
        errors.extend(validate_report(
            report, rom=rom, elf=elf, exit_code=result.returncode,
            approved_warns=approved_warns, timed_out=result.timed_out,
        ))
        if isinstance(report, dict) and isinstance(report.get("summary"), dict):
            summary = report["summary"]
            print("biosdevkit: {} ({} pass, {} fail, {} warn, {} skip)".format(
                str(report.get("status", "unknown")).upper(),
                summary.get("pass", "?"), summary.get("fail", "?"),
                summary.get("warn", "?"), summary.get("skip", "?"),
            ))
        for check in (report.get("checks") or []) if isinstance(report, dict) else []:
            if isinstance(check, dict) and check.get("status") == "warn" \
                    and check.get("id") in approved_warns:
                print(f"biosdevkit: approved WARN {check.get('id')}: "
                      f"{APPROVED_WARNS.get(check.get('id'), 'explicitly allowed')}")

    _print_notes(notes)
    if errors:
        # Preserve order while removing duplicates from overlapping checks.
        seen: set[str] = set()
        for error in errors:
            if error not in seen:
                seen.add(error)
                print(f"FAIL: {error}", file=sys.stderr)
        return 1
    print("biosdevkit: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
