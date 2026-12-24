#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Mutation harness for src/start.S warm-resume entry."""
import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
START = ROOT / "src" / "start.S"

MUTATIONS = [
    ("remove sentinel check (bypass)", "ldr     r2, =0xB00710AD\n    cmp     r1, r2\n    bne     .Lcold_boot", "ldr     r2, =0xB00710AD\n    nop\n    nop"),
    ("cmp->cmp r1,r1 after sentinel", "ldr     r2, =0xB00710AD\n    cmp     r1, r2", "ldr     r2, =0xB00710AD\n    cmp     r1, r2\n    cmp     r1, r1"),
    ("remove continuation mov r12", "mov     r12, r1", ""),
    ("remove sp capture", "mov     r2, sp", ""),
    ("remove continuation label check", "ldr     r2, =xbus_dipir_resume", ""),
    ("flip continuation bne->beq", "ldr     r2, =xbus_dipir_resume\n    cmp     r1, r2\n    bne     .Lcold_boot", "ldr     r2, =xbus_dipir_resume\n    cmp     r1, r2\n    beq     .Lcold_boot"),
    ("remove stack alignment", "tst     r2, #3\n    bne     .Lcold_boot", "tst     r2, #3\n    nop"),
    ("remove DRAM lower bound", "cmp     r3, #0x00100000\n    blo     .Lcold_boot", "cmp     r3, #0x00100000\n    nop"),
    ("remove DRAM upper bound", "cmp     r3, #0x00800000\n    bhi     .Lcold_boot", "cmp     r3, #0x00800000\n    nop"),
    ("remove SVC context check", "cmp     r3, #0x13\n    bne     .Lcold_boot", "cmp     r3, #0x13\n    nop"),
    ("remove one-shot consume", "ldr     r0, =0x40\n    mov     r1, #0\n    str     r1, [r0]\n    mov     r3, #1", "mov     r3, #1"),
    ("early continuation branch", "mov     r3, #1\n    mov     pc, r12", "mov     pc, r12\n    mov     r3, #1"),
    ("remove context consume before branch", "ldr     r0, =0x40\n    mov     r1, #0\n    str     r1, [r0]\n    str     r1, [r0, #4]", ""),
    ("flip MADAM lsl #20 to #19", "mov     r2, r2, lsl #20", "mov     r2, r2, lsl #19"),
    ("remove MADAM cross-check compare", "cmp     r3, r2\n    bne     .Lcold_boot", "cmp     r3, r2\n    nop"),
]


def is_python_error(stderr, stdout):
    text = (stderr or "") + (stdout or "")
    return "Traceback" in text or "SyntaxError" in text or "ModuleNotFoundError" in text


def run_tester(tmp_root, timeout):
    tester = Path(tmp_root) / "tools" / "test_warm_resume_source.py"
    try:
        r = subprocess.run(
            [sys.executable, str(tester)],
            cwd=tmp_root,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return "executed", r.returncode, r.stdout, r.stderr
    except subprocess.TimeoutExpired as e:
        return "timeout", None, e.stdout or "", e.stderr or ""
    except Exception as e:
        return "error", None, "", str(e)


def apply_mutation(original_text, old, new):
    count = original_text.count(old)
    if count == 0:
        return None, "INVALID_MUTANT", "pattern not found"
    if count > 1:
        return None, "INVALID_MUTANT", "pattern occurs %d times (ambiguous)" % count
    return original_text.replace(old, new, 1), "OK", ""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--timeout", type=int, default=60)
    args = parser.parse_args()

    original = START.read_text()
    if args.limit and args.limit > 0:
        mutations = MUTATIONS[: args.limit]
        print("NOTE: partial run selected %d of %d defined mutations; "
              "not a full quality gate" % (len(mutations), len(MUTATIONS)))
    else:
        mutations = MUTATIONS

    # Baseline must pass first.
    with tempfile.TemporaryDirectory(prefix="mut-baseline-") as tmpdir:
        shutil.copytree(ROOT, tmpdir, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns(".git", "build"))
        tester = Path(tmpdir) / "tools" / "test_warm_resume_source.py"
        try:
            r = subprocess.run([sys.executable, str(tester)], cwd=tmpdir,
                               capture_output=True, text=True, timeout=args.timeout)
            baseline_ok = (r.returncode == 0)
            baseline_msg = (r.stdout + r.stderr).strip()
        except Exception as e:
            baseline_ok = False
            baseline_msg = str(e)
        if not baseline_ok:
            print("BASELINE FAIL: tester does not pass on unmodified source")
            print(baseline_msg)
            return 2

    states = {"DEFINED": len(mutations), "APPLIED": 0, "EXECUTED": 0,
              "DETECTED": 0, "ESCAPED": 0, "SKIPPED": 0, "INVALID_MUTANT": 0,
              "ERROR": 0, "TIMEOUT": 0}
    escaped = []
    invalid = []
    errors = []
    timeouts = []

    for name, old, new in mutations:
        mutant_text, status, msg = apply_mutation(original, old, new)
        if status != "OK":
            states["INVALID_MUTANT"] += 1
            invalid.append((name, msg))
            print("INVALID_MUTANT  %s: %s" % (name, msg))
            continue
        states["APPLIED"] += 1

        with tempfile.TemporaryDirectory(prefix="mut-") as tmpdir:
            try:
                shutil.copytree(ROOT, tmpdir, dirs_exist_ok=True,
                                ignore=shutil.ignore_patterns(".git", "build"))
            except Exception as e:
                states["ERROR"] += 1
                errors.append((name, "copytree: %s" % e))
                print("ERROR           %s: copytree %s" % (name, e))
                continue
            mutant_start = Path(tmpdir) / "src" / "start.S"
            mutant_start.write_text(mutant_text)
            kind, rc, stdout, stderr = run_tester(tmpdir, args.timeout)
            if kind == "timeout":
                states["TIMEOUT"] += 1
                timeouts.append(name)
                print("TIMEOUT         %s" % name)
                continue
            if kind == "error":
                states["ERROR"] += 1
                errors.append((name, stderr))
                print("ERROR           %s: %s" % (name, stderr))
                continue
            states["EXECUTED"] += 1
            if rc == 0:
                states["ESCAPED"] += 1
                escaped.append(name)
                print("ESCAPED         %s" % name)
            elif (rc == 1 and not is_python_error(stderr, stdout)
                  and "warm-resume source test: FAIL:" in (stderr or "")):
                states["DETECTED"] += 1
                print("DETECTED        %s" % name)
            else:
                # Signal termination, unexpected exit code, or Python crash.
                states["ERROR"] += 1
                errors.append((name, "rc=%s: %s" % (rc, (stderr or stdout).strip())))
                print("ERROR           %s: rc=%s" % (name, rc))

    print()
    print("State counts:")
    for k in ["DEFINED", "APPLIED", "EXECUTED", "DETECTED", "ESCAPED",
              "SKIPPED", "INVALID_MUTANT", "ERROR", "TIMEOUT"]:
        print("  %-16s %d" % (k, states[k]))
    if escaped:
        print("Escaped (test gap):")
        for e in escaped:
            print("  - " + e)
    if invalid:
        print("Invalid mutants:")
        for n, m in invalid:
            print("  - %s: %s" % (n, m))
    if errors:
        print("Errors:")
        for n, m in errors:
            print("  - %s: %s" % (n, m))
    if timeouts:
        print("Timeouts:")
        for t in timeouts:
            print("  - " + t)

    ok = (states["DEFINED"] > 0 and states["DEFINED"] == states["APPLIED"] ==
          states["EXECUTED"] == states["DETECTED"] and
          states["ESCAPED"] == 0 and states["SKIPPED"] == 0 and
          states["INVALID_MUTANT"] == 0 and states["ERROR"] == 0 and
          states["TIMEOUT"] == 0)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
