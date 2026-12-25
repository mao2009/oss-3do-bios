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
import shutil
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def run(name: str, argv: list[str], timeout: int = 900) -> dict:
    start = time.time()
    import os as _os
    env = dict(_os.environ)
    env.setdefault("KANJI_BDF_DIR", str(REPO_ROOT / "build" / "kanji-font"))
    try:
        proc = subprocess.run(
            argv, cwd=REPO_ROOT, capture_output=True, text=True, timeout=timeout, env=env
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


def validate_results(results) -> bool:
    """Reject malformed result sets (CR12-09): unknown/duplicated
    check names, non-int exit codes, empty lists. A malformed set
    is a failure, never a pass."""
    if not isinstance(results, list) or not results:
        return False
    names = []
    for r in results:
        if not isinstance(r, dict):
            return False
        name = r.get("name")
        code = r.get("exit_code")
        if not isinstance(name, str) or not name:
            return False
        if isinstance(code, bool) or not isinstance(code, int):
            return False
        names.append(name)
    return len(names) == len(set(names))


def overall_exit(results: list[dict], skipped: list[str]) -> int:
    """CR11-06 precedence: FAIL/ERROR (any non-{0,2} exit, incl.
    timeout 124) -> 1 (failure); else any required SKIPPED -> 2
    (partial); else 0 (success). A skipped entry carries exit 2 in
    results by construction and never masks a failure.

    """
    for r in results:
        if r["exit_code"] not in (0, 2):
            return 1
    if skipped:
        return 2
    if any(r["exit_code"] == 2 for r in results):
        return 2
    return 0


def _content_snapshot(root: Path) -> dict:
    """Content-based snapshot (CR11-05): HEAD + index hash + hash of
    every tracked file's bytes + every untracked file's bytes.
    (A `git status` string hash alone is NOT content identity.)"""
    import hashlib as _hl

    def git(*a: str) -> str:
        return subprocess.run(
            ["git", *a], cwd=root, capture_output=True, text=True, check=True
        ).stdout

    def file_hash(rel: str) -> str:
        return _hl.sha256((root / rel).read_bytes()).hexdigest()

    tracked = [l for l in git("ls-files").splitlines() if l]
    staged = git("diff", "--cached")
    unstaged = git("diff")
    files = {}
    for rel in tracked:
        if (root / rel).is_file():
            files[rel] = file_hash(rel)
    untracked = {}
    # --exclude-standard respects .gitignore, so build outputs the
    # checks themselves produce (target/, build/) are not mistaken
    # for mid-run tampering. KNOWN BLIND SPOT (CR12-10):
    # ignored-file tampering during a run is NOT detected, because
    # git-ignored paths are intentionally excluded from the snapshot.
    # The claim is coverage of tracked + non-ignored files only.
    for rel in git("ls-files", "--others", "--exclude-standard").splitlines():
        rel = rel.strip()
        if rel and (root / rel).is_file():
            untracked[rel] = file_hash(rel)
    # Resolved tool paths so a PATH shim is visible in evidence.
    tool_paths = {
        "sys_executable": str(sys.executable),
        "make": shutil.which("make") or "NOT_FOUND",
        "cargo": shutil.which("cargo") or "NOT_FOUND",
    }
    return {
        "head": git("rev-parse", "HEAD").strip(),
        "index_sha256": _hl.sha256(staged.encode()).hexdigest(),
        "worktree_diff_sha256": _hl.sha256(unstaged.encode()).hexdigest(),
        "files": files,
        "untracked": untracked,
        "tool_paths": tool_paths,
        "collector_sha256": _hl.sha256(
            (root / "tools/collect_evaluation_evidence.py").read_bytes()
        ).hexdigest(),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", required=True, help="analyzer-report JSON path")
    ap.add_argument("--skip-kanji", action="store_true",
                    help="skip make kanji-rom verify-kanji-rom")
    args = ap.parse_args(argv)

    snapshot_before = _content_snapshot(REPO_ROOT)
    head = snapshot_before["head"]
    kanji_cmd = ("make-kanji-rom-verify-repro",
                 ["make", "kanji-rom", "verify-kanji-rom", "kanji-rom-repro"])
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
        ("python-transactional-tests", [sys.executable, "tools/test_kanji_make_transactional.py"]),
    ]
    if not args.skip_kanji:
        # CR11-07/F2: run kanji make FIRST so the archive/BDFs exist
        # when the transactional + real-font roundtrip tests run;
        # otherwise they skip silently on a fresh tree.
        commands.insert(0, kanji_cmd)

    results = [run(name, argv) for name, argv in commands]
    skipped = ["make-kanji-rom-verify-repro"] if args.skip_kanji else []
    if skipped:
        # CR10-11: a skipped required check is a partial result,
        # never a full pass (exit 2), and is named explicitly.
        results.append({"name": "make-kanji-rom-verify-repro",
                        "exit_code": 2, "seconds": 0,
                        "output_tail": ["SKIPPED via --skip-kanji"]})
    if not validate_results(results):
        results.append({"name": "result-schema", "exit_code": 1,
                        "seconds": 0,
                        "output_tail": ["malformed/duplicated/unknown results rejected"]})
    snapshot_after = _content_snapshot(REPO_ROOT)
    snapshot_mismatch = snapshot_before != snapshot_after
    overall = 3 if snapshot_mismatch else overall_exit(results, skipped)
    findings = [
        {"code": f"check:{r['name']}", "count": 1 if r["exit_code"] == 0 else 0}
        for r in results
    ]
    report = {
        "tool": "kanji-quality-collector",
        "version": "3",
        "head_sha": head,
        "exit_code": overall,
        "findings": findings,
        "checks": results,
        "skipped": skipped,
        "snapshot": snapshot_before,
        "snapshot_after": snapshot_after,
        "snapshot_mismatch": snapshot_mismatch,
    }
    Path(args.out).write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    for r in results:
        print(f"{r['name']}: exit={r['exit_code']} ({r['seconds']}s)")
    print(f"wrote {args.out} head={head} overall_exit={overall}")
    return overall


if __name__ == "__main__":
    raise SystemExit(main())
