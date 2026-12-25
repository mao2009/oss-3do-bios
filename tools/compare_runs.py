#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compare two OSS 3DO BIOS run outputs (privacy-safe).

Accepts two positional args, each either:
  - a run dir containing out/metrics.json (+ optional out/run.log)
  - a dir containing metrics.json (+ optional run.log)
  - a direct metrics.json file path

Outputs a JSON summary to stdout. Absolute paths are never emitted; titles and
BIOS names are reduced to basenames. Basenames can still identify media — do
not publish outputs blindly. The --show-paths flag is accepted for
compatibility but does not emit absolute paths.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from typing import Any

MARKERS = [
    "loaded BIOS ROM",
    "oss-3do-bios",
    "kernel: header valid",
    "kernel: missing name",
    "handoff",
    "halt",
    "boot failed",
]

_MARKER_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("loaded BIOS ROM", re.compile(r"loaded BIOS ROM\b")),
    ("oss-3do-bios", re.compile(r"oss-3do-bios\b")),
    ("kernel: header valid", re.compile(r"kernel: header valid(?![A-Za-z0-9_])")),
    ("kernel: missing name", re.compile(r"kernel: missing name(?![A-Za-z0-9_])")),
    ("handoff", re.compile(r"(?<![A-Za-z0-9_])handoff(?![A-Za-z0-9_])")),
    ("halt", re.compile(r"(?<![A-Za-z0-9_])halt(?![A-Za-z0-9_])")),
    ("boot failed", re.compile(r"boot failed\s*(?::.*)?$")),
]

_NEGATION_BEFORE_RE = re.compile(r"\b(no|not|never)\s+(?:[A-Za-z_]+\s+)?$")
_ALLOWED_BUTTONS = {
    "A", "B", "C", "X", "P", "L", "R",
    "UP", "DOWN", "LEFT", "RIGHT", "START", "SELECT",
}
_ALLOWED_LOG_COUNT_KEYS = {"debug", "info", "warn", "error"}
_STATUS_RE = re.compile(r"[A-Za-z0-9_-]{1,32}")


def _basename(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value:
        return value
    # Strip both POSIX and Windows-style path separators, including
    # trailing separators (basename of a trailing-separator path is "").
    value = value.replace("\\", "/").rstrip("/")
    base = os.path.basename(value)
    if base:
        return base
    # Root-only or all-separator input: never fall back to the raw value,
    # which may be an absolute path.
    parts = [p for p in value.split("/") if p]
    return parts[-1] if parts else ""


def _resolve_input(arg: str) -> tuple[str, str | None]:
    """Return (metrics_path, run_log_path_or_None)."""
    if os.path.isfile(arg):
        if arg.endswith(".json"):
            metrics = arg
            sibling = os.path.join(os.path.dirname(arg), "run.log")
            return metrics, sibling if os.path.isfile(sibling) else None
        raise FileNotFoundError(f"not a metrics.json file: {arg}")
    if os.path.isdir(arg):
        candidates = [
            (os.path.join(arg, "out", "metrics.json"),
             os.path.join(arg, "out", "run.log")),
            (os.path.join(arg, "metrics.json"),
             os.path.join(arg, "run.log")),
        ]
        for metrics, log in candidates:
            if os.path.isfile(metrics):
                return metrics, log if os.path.isfile(log) else None
        raise FileNotFoundError(
            f"no metrics.json found under run dir: {arg}")
    raise FileNotFoundError(f"input not found: {arg}")


def _load_json(path: str) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError(f"metrics root must be an object: {path}")
    return data


def _is_nonneg_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _normalize_input_events(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    out = []
    for item in value:
        if not isinstance(item, dict):
            continue
        entry: dict[str, Any] = {}
        button = item.get("button")
        if isinstance(button, str) and button in _ALLOWED_BUTTONS:
            entry["button"] = button
        triggered = item.get("triggered")
        if isinstance(triggered, bool):
            entry["triggered"] = triggered
        for key in ("frame", "start_frame", "end_frame"):
            if key in item and _is_nonneg_int(item[key]):
                entry[key] = item[key]
        # spec and any other keys are intentionally dropped
        if entry:
            out.append(entry)
    return out


def _normalize_log_counts(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    out: dict[str, Any] = {}
    for k, v in value.items():
        if k in _ALLOWED_LOG_COUNT_KEYS and _is_nonneg_int(v):
            out[k] = v
    return out


def extract_summary(metrics: dict[str, Any]) -> dict[str, Any]:
    """Extract a privacy-safe, schema-validated summary from metrics.

    Basenames can still identify media — do not publish outputs blindly.
    """
    # Title may appear under several names; always basename-only.
    title = metrics.get("title")
    if title is None:
        title = metrics.get("title_name")
    if title is None:
        title = metrics.get("game_title")
    # Some producers store a path-like title field.
    title_path = metrics.get("title_path")
    title_basename = _basename(title)
    if title_basename is None:
        title_basename = _basename(title_path)

    bios_filename = _basename(metrics.get("bios_filename"))
    if bios_filename is None:
        bios_filename = _basename(metrics.get("bios_path"))
    bios_name = _basename(metrics.get("bios_name"))
    if bios_name is None:
        bios_name = _basename(metrics.get("bios"))

    status = metrics.get("status")
    if not (isinstance(status, str) and _STATUS_RE.fullmatch(status)):
        status = None

    def _nonneg_int_field(name: str) -> int | None:
        v = metrics.get(name)
        return v if _is_nonneg_int(v) else None

    summary = {
        "title": title_basename,
        "bios_filename": bios_filename,
        "bios_name": bios_name,
        "status": status,
        "exit_code": _nonneg_int_field("exit_code"),
        "frames_run": _nonneg_int_field("frames_run"),
        "video_frames": _nonneg_int_field("video_frames"),
        "audio_frames": _nonneg_int_field("audio_frames"),
        "last_width": _nonneg_int_field("last_width"),
        "last_height": _nonneg_int_field("last_height"),
        "input_events": _normalize_input_events(metrics.get("input_events")),
        "log_counts": _normalize_log_counts(metrics.get("log_counts")),
    }
    return summary


def _read_log(log_path: str | None) -> tuple[list[str], str]:
    """Read log lines and return (lines, state).

    state is one of: present, absent, unreadable.
    - None path or missing file => absent
    - OSError while reading (e.g. directory, permission) => unreadable
    - successful read => present (even if zero markers)
    """
    if log_path is None:
        return [], "absent"
    try:
        with open(log_path, "r", encoding="utf-8", errors="replace") as f:
            return f.readlines(), "present"
    except FileNotFoundError:
        return [], "absent"
    except OSError:
        return [], "unreadable"


def _is_negated(line: str, match_start: int) -> bool:
    # Skip match if preceding text (last ~20 chars lowercased) indicates negation.
    prefix = line[:match_start][-20:].lower()
    return bool(_NEGATION_BEFORE_RE.search(prefix))


def _scan_milestones(lines: list[str]) -> list[dict[str, Any]]:
    found: dict[str, int] = {}
    order: list[str] = []
    for line in lines:
        for marker, pattern in _MARKER_PATTERNS:
            m = pattern.search(line)
            if m and not _is_negated(line, m.start()):
                if marker not in found:
                    found[marker] = 0
                    order.append(marker)
                found[marker] += 1
    return [{"marker": name, "count": found[name]} for name in order]


def extract_milestones(log_path: str | None) -> list[dict[str, Any]]:
    """Return milestone markers found in the log (compat: returns list only)."""
    lines, _state = _read_log(log_path)
    return _scan_milestones(lines)


def _milestone_names(milestones: list[dict[str, Any]]) -> set[str]:
    return {m.get("marker") for m in milestones if isinstance(m, dict)}


def compare_summaries(left: dict[str, Any], right: dict[str, Any]) -> dict[str, list[Any]]:
    diff: dict[str, list[Any]] = {}
    keys = sorted(set(left.keys()) | set(right.keys()))
    for key in keys:
        if left.get(key) != right.get(key):
            diff[key] = [left.get(key), right.get(key)]
    return diff


def compare_runs(left_arg: str, right_arg: str) -> dict[str, Any]:
    """Compare two runs and return a privacy-safe summary dict.

    same_bios_basename compares basename equality only (not full identity).
    both_header_valid_marker reflects marker presence only, not standalone proof.
    """
    left_metrics_path, left_log = _resolve_input(left_arg)
    right_metrics_path, right_log = _resolve_input(right_arg)
    left_metrics = _load_json(left_metrics_path)
    right_metrics = _load_json(right_metrics_path)

    left_summary = extract_summary(left_metrics)
    right_summary = extract_summary(right_metrics)
    left_lines, log_status_left = _read_log(left_log)
    right_lines, log_status_right = _read_log(right_log)
    milestones_left = _scan_milestones(left_lines)
    milestones_right = _scan_milestones(right_lines)

    left_bios = left_summary.get("bios_filename") or left_summary.get("bios_name")
    right_bios = right_summary.get("bios_filename") or right_summary.get("bios_name")

    result = {
        "left": left_summary,
        "right": right_summary,
        "diff": compare_summaries(left_summary, right_summary),
        "milestones_left": milestones_left,
        "milestones_right": milestones_right,
        "log_status_left": log_status_left,
        "log_status_right": log_status_right,
        "same_bios_basename": (left_bios is not None and left_bios == right_bios),
        "both_header_valid_marker": (
            "kernel: header valid" in _milestone_names(milestones_left)
            and "kernel: header valid" in _milestone_names(milestones_right)
        ),
    }
    return result


class _Parser(argparse.ArgumentParser):
    def error(self, message):  # noqa: D102 - keep stderr free of argv
        print("compare_runs: invalid arguments", file=sys.stderr)
        raise SystemExit(2)


def main(argv: list[str] | None = None) -> int:
    parser = _Parser(
        description="Privacy-safe comparison of two OSS 3DO BIOS run outputs.")
    parser.add_argument("left", help="Run dir or metrics.json path")
    parser.add_argument("right", help="Run dir or metrics.json path")
    # Accepted for compatibility; output never contains absolute paths.
    parser.add_argument("--show-paths", action="store_true",
                        help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    try:
        result = compare_runs(args.left, args.right)
    except json.JSONDecodeError:
        print("compare_runs: invalid JSON input", file=sys.stderr)
        return 2
    except FileNotFoundError:
        print("compare_runs: input not found", file=sys.stderr)
        return 2
    except ValueError:
        print("compare_runs: invalid input", file=sys.stderr)
        return 2
    except OSError:
        print("compare_runs: input could not be read", file=sys.stderr)
        return 2

    json.dump(result, sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
