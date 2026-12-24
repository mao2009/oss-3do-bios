#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Collect externally-observed quality evidence for agent-evaluator-rs.

Runs a fixed list of verification commands itself (never trusting
agent-authored claims) and writes one analyzer-report JSON object:
{tool, version, head_sha, exit_code, findings:[{code, count}]}.
Feed it to the evaluator with --analyzer-report under a policy whose
[evidence] trust_external_reports = true asserts the Supervisor
controls this channel (the collector executes the commands; the
evaluated agent does not author its output).

Usage:
  python3 tools/collect_evaluation_evidence.py --out report.json
  python3 tools/collect_evaluation_evidence.py --out report.json \
      --skip-kanji   # skip the heavy make kanji-rom target
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def run(name: str, argv: list[str], timeout: int = 900) -> dict:
    start = time.time()
    try:
        proc = subprocess.run(
            argv, cwd=REPO_ROOT, capture_output=True, text=True, timeout=timeout
        )
        code = proc.returncode
        tail = (proc.stdout + proc.stderr).strip().splitlines()[-3:]
    except subprocess.TimeoutExpired:
        code = 124
        tail = [f"timeout after {timeout}s"]
    return {
        "name": name,
        "exit_code": code,
        "seconds": round(time.time() - start, 1),
        "output_tail": tail,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", required=True, help="analyzer-report JSON path")
    ap.add_argument("--skip-kanji", action="store_true",
                    help="skip make kanji-rom verify-kanji-rom")
    args = ap.parse_args(argv)

    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT,
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    # CR10-10/11: execution-snapshot identity + explicit skip state.
    # The report binds HEAD + dirty/untracked state + hashes of the
    # test definitions that will run, so a reviewer can tell exactly
    # what was executed. Skipped checks are recorded as SKIPPED with
    # exit_code 2 (partial) — never as a pass.
    status = subprocess.run(
        ["git", "status", "--porcelain"], cwd=REPO_ROOT,
        capture_output=True, text=True, check=True,
    ).stdout
    import hashlib as _hl
    snapshot = {
        "head": head,
        "dirty": bool(status.strip()),
        "status_sha256": _hl.sha256(status.encode()).hexdigest(),
        "untracked": [l[3:] for l in status.splitlines() if l.startswith("??")],
    }
    for tf in sorted(REPO_ROOT.glob("tools/test_kanji_*.py")) + [
        REPO_ROOT / "tools/test_bdf_to_kanji_hex.py",
        REPO_ROOT / "tools/bdf_to_kanji_hex.py",
        REPO_ROOT / "tools/verify_kanji_rom.py",
        REPO_ROOT / "tools/collect_evaluation_evidence.py",
        REPO_ROOT / "tools/kanji-rom-builder/src/main.rs",
        REPO_ROOT / "tools/kanji-rom-builder/Cargo.lock",
        REPO_ROOT / "Makefile",
    ]:
        if tf.is_file():
            snapshot[str(tf.relative_to(REPO_ROOT))] = _hl.sha256(
                tf.read_bytes()
            ).hexdigest()

    commands = [
        ("cargo-fmt-clippy-test", [
            "sh", "-c",
            "cargo fmt --check --manifest-path tools/kanji-rom-builder/Cargo.toml"
            " && cargo clippy --locked --manifest-path tools/kanji-rom-builder/Cargo.toml -- -D warnings"
            " && cargo test --locked --manifest-path tools/kanji-rom-builder/Cargo.toml",
        ]),
        ("python-converter-tests", [sys.executable, "tools/test_bdf_to_kanji_hex.py"]),
        ("python-roundtrip-tests", [sys.executable, "tools/test_kanji_rom_roundtrip.py"]),
        ("python-output-safety-tests", [sys.executable, "tools/test_kanji_output_safety.py"]),
    ]
    if not args.skip_kanji:
        commands.append(
            ("make-kanji-rom-verify-repro",
             ["make", "kanji-rom", "verify-kanji-rom", "kanji-rom-repro"])
        )

    results = [run(name, argv) for name, argv in commands]
    skipped = ["make-kanji-rom-verify-repro"] if args.skip_kanji else []
    if skipped:
        # CR10-11: a skipped required check is a partial result,
        # never a full pass (exit 2), and is named explicitly.
        results.append({"name": "make-kanji-rom-verify-repro",
                        "exit_code": 2, "seconds": 0,
                        "output_tail": ["SKIPPED via --skip-kanji"]})
    overall = 0 if all(r["exit_code"] == 0 for r in results) else (2 if skipped else 1)
    findings = [
        {"code": f"check:{r['name']}", "count": 1 if r["exit_code"] == 0 else 0}
        for r in results
    ]
    report = {
        "tool": "kanji-quality-collector",
        "version": "2",
        "head_sha": head,
        "exit_code": overall,
        "findings": findings,
        "checks": results,
        "skipped": skipped,
        "snapshot": snapshot,
    }
    Path(args.out).write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    for r in results:
        print(f"{r['name']}: exit={r['exit_code']} ({r['seconds']}s)")
    print(f"wrote {args.out} head={head} overall_exit={overall}")
    return overall


if __name__ == "__main__":
    raise SystemExit(main())
