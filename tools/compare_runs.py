# SPDX-License-Identifier: MIT
#!/usr/bin/env python3
"""Compare two OSS 3DO BIOS run outputs (privacy-safe).

Accepts two positional args, each either:
  - a run dir containing out/metrics.json (+ optional out/run.log)
  - a dir containing metrics.json (+ optional run.log)
  - a direct metrics.json file path

Outputs a JSON summary to stdout. Absolute paths are never emitted; titles and
BIOS names are reduced to basenames. The --show-paths flag is accepted for
compatibility but does not emit absolute paths.
"""
from __future__ import annotations

import argparse
import json
import os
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


def _basename(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        value = str(value)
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


def _normalize_input_events(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    out = []
    for item in value:
        if not isinstance(item, dict):
            continue
        entry: dict[str, Any] = {}
        for key in ("frame", "button", "triggered"):
            if key in item:
                entry[key] = item[key]
        if entry:
            out.append(entry)
    return out


def _normalize_log_counts(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    # Keep only JSON-safe scalar counts; drop anything unexpected.
    out: dict[str, Any] = {}
    for k, v in value.items():
        if isinstance(k, str) and (isinstance(v, (int, float, str, bool)) or v is None):
            out[k] = v
    return out


def extract_summary(metrics: dict[str, Any]) -> dict[str, Any]:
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

    summary = {
        "title": title_basename,
        "bios_filename": bios_filename,
        "bios_name": bios_name,
        "status": metrics.get("status"),
        "exit_code": metrics.get("exit_code"),
        "frames_run": metrics.get("frames_run"),
        "video_frames": metrics.get("video_frames"),
        "audio_frames": metrics.get("audio_frames"),
        "last_width": metrics.get("last_width"),
        "last_height": metrics.get("last_height"),
        "input_events": _normalize_input_events(metrics.get("input_events")),
        "log_counts": _normalize_log_counts(metrics.get("log_counts")),
    }
    return summary


def extract_milestones(log_path: str | None) -> list[dict[str, Any]]:
    if log_path is None or not os.path.isfile(log_path):
        return []
    try:
        with open(log_path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except OSError:
        return []

    found: dict[str, int] = {}
    order: list[str] = []
    for line in lines:
        for marker in MARKERS:
            if marker in line:
                if marker not in found:
                    found[marker] = 0
                    order.append(marker)
                found[marker] += 1
    return [{"marker": m, "count": found[m]} for m in order]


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
    left_metrics_path, left_log = _resolve_input(left_arg)
    right_metrics_path, right_log = _resolve_input(right_arg)
    left_metrics = _load_json(left_metrics_path)
    right_metrics = _load_json(right_metrics_path)

    left_summary = extract_summary(left_metrics)
    right_summary = extract_summary(right_metrics)
    milestones_left = extract_milestones(left_log)
    milestones_right = extract_milestones(right_log)

    left_bios = left_summary.get("bios_filename") or left_summary.get("bios_name")
    right_bios = right_summary.get("bios_filename") or right_summary.get("bios_name")

    result = {
        "left": left_summary,
        "right": right_summary,
        "diff": compare_summaries(left_summary, right_summary),
        "milestones_left": milestones_left,
        "milestones_right": milestones_right,
        "same_bios": (left_bios is not None and left_bios == right_bios),
        "both_header_valid": (
            "kernel: header valid" in _milestone_names(milestones_left)
            and "kernel: header valid" in _milestone_names(milestones_right)
        ),
    }
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Privacy-safe comparison of two OSS 3DO BIOS run outputs.")
    parser.add_argument("left", help="Run dir or metrics.json path")
    parser.add_argument("right", help="Run dir or metrics.json path")
    # Accepted for compatibility; output never contains absolute paths.
    parser.add_argument("--show-paths", action="store_true",
                        help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    try:
        result = compare_runs(args.left, args.right)
    except (FileNotFoundError, ValueError, json.JSONDecodeError, OSError) as e:
        print(f"compare_runs: {e}", file=sys.stderr)
        return 2

    json.dump(result, sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
