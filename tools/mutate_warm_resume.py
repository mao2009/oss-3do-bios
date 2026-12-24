#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Mutation harness for src/start.S warm-resume entry (CR17-C01/C02/C05).

Generates single-line mutants of src/start.S and runs tools/test_warm_resume_source.py
against each, reporting which mutants escape detection. A mutant that makes the
test still pass is a gap in the source-contract test.

Usage:
  python3 tools/mutate_warm_resume.py [--limit N]

This script does NOT modify src/start.S permanently; it works on a temp copy
and restores the original.
"""
import argparse, os, shutil, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
START = ROOT / "src" / "start.S"
TESTER = ROOT / "tools" / "test_warm_resume_source.py"

# Mutations: (description, original line substring, replacement)
MUTATIONS = [
    ("cmp->cmp r1,r1 after sentinel", "cmp     r1, r2", "cmp     r1, r2\ncmp     r1, r1"),
    ("remove continuation mov r12", "mov     r12, r1", ""),
    ("remove sp capture", "mov     r2, sp", ""),
    ("remove continuation label check", "ldr     r2, =xbus_dipir_resume", ""),
    ("flip continuation bne->beq", "cmp     r1, r2\n    bne     .Lcold_boot", "cmp     r1, r2\n    beq     .Lcold_boot"),
    ("remove stack alignment", "tst     r2, #3\n    bne     .Lcold_boot", "tst     r2, #3\n    nop"),
    ("remove DRAM lower bound", "cmp     r3, #0x00100000\n    blo     .Lcold_boot", "cmp     r3, #0x00100000\n    nop"),
    ("remove DRAM upper bound", "cmp     r3, #0x00800000\n    bhi     .Lcold_boot", "cmp     r3, #0x00800000\n    nop"),
    ("remove SVC context check", "cmp     r3, #0x13\n    bne     .Lcold_boot", "cmp     r3, #0x13\n    nop"),
    ("remove one-shot consume", "ldr     r0, =0x40\n    mov     r1, #0\n    str     r1, [r0]", ""),
    ("early continuation branch", "mov     r3, #1\n    mov     pc, r12", "mov     pc, r12\n    mov     r3, #1"),
    ("remove context consume before branch", "ldr     r0, =0x40\n    mov     r1, #0\n    str     r1, [r0]\n    str     r1, [r0, #4]", ""),
    ("flip MADAM lsl #20 to #19", "mov     r2, r2, lsl #20", "mov     r2, r2, lsl #19"),
    ("remove MADAM cross-check compare", "cmp     r3, r2\n    bne     .Lcold_boot", "cmp     r3, r2\n    nop"),
]

def run_tester(worktree_start):
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT)
    # point tester at the (possibly mutated) start.S by cd into a temp copy of whole repo? 
    # tester reads ROOT/src/start.S relative to its own location. We instead run in a temp copy.
    r = subprocess.run([sys.executable, str(TESTER)], cwd=str(worktree_start.parent.parent if False else ROOT),
                       capture_output=True, text=True, env=env, timeout=60)
    return r.returncode, r.stdout + r.stderr

def main():
    original = START.read_text()
    escaped = []
    for desc, old, new in MUTATIONS:
        if old not in original:
            print(f"SKIP (pattern not found): {desc}")
            continue
        # build temp copy of repo
        tmpdir = tempfile.mkdtemp(prefix="mut-")
        shutil.copytree(ROOT, tmpdir, dirs_exist_ok=True, ignore=shutil.ignore_patterns('.git','build'))
        mutant_start = Path(tmpdir)/"src"/"start.S"
        mutant_start.write_text(original.replace(old, new, 1))
        # adjust tester path
        tester = Path(tmpdir)/"tools"/"test_warm_resume_source.py"
        r = subprocess.run([sys.executable, str(tester)], cwd=tmpdir, capture_output=True, text=True, timeout=60)
        status = "DETECTED" if r.returncode != 0 else "ESCAPED"
        print(f"{status:8s}  {desc}")
        if status == "ESCAPED":
            escaped.append(desc)
        shutil.rmtree(tmpdir, ignore_errors=True)
    print()
    print(f"Total mutants run: {len(MUTATIONS)}")
    print(f"Escaped (test gap): {len(escaped)}")
    for e in escaped:
        print(f"  - {e}")
    return 0 if not escaped else 1

if __name__ == "__main__":
    sys.exit(main())
