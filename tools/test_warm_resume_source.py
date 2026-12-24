#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Source-contract regression test for the warm-resume entry in src/start.S.

The warm-resume validator is ARM assembly that runs after a CLIO reset, with
MMIO and CPU mode state; the host test harness cannot execute it.  This test
therefore guards the *contract* at source level: every rejection condition
must still be present and must still branch to the safe cold-boot path, the
one-shot context must be consumed only after validation, and the resume return
path must keep its own checks.

It cannot prove that the assembly behaves correctly on hardware.  It prevents
the checks from being removed or reordered silently.
"""
import re
import sys
from pathlib import Path

START_S = Path(__file__).resolve().parent.parent / "src" / "start.S"
FAILURES = []


def normalize(raw_lines):
    lines = []
    for raw in raw_lines:
        line = raw.split("@", 1)[0].strip()
        if line:
            lines.append(re.sub(r"\s+", " ", line))
    return lines


def block(raw_lines, start_marker, end_marker):
    try:
        start = next(i for i, line in enumerate(raw_lines)
                     if start_marker in line)
    except StopIteration:
        FAILURES.append(f"missing block start: {start_marker}")
        return []
    for end in range(start + 1, len(raw_lines)):
        if end_marker in raw_lines[end]:
            return raw_lines[start:end]
    FAILURES.append(f"missing block end: {end_marker}")
    return raw_lines[start:]


def require_sequence(name, lines, sequence):
    pos = 0
    for want in sequence:
        for pos in range(pos, len(lines)):
            if lines[pos] == want:
                pos += 1
                break
        else:
            FAILURES.append(f"{name}: missing or reordered: {want}")
            return

def count_adjacent(lines, pair):
    n = 0
    for i in range(len(lines) - 1):
        if lines[i] == pair[0] and lines[i + 1] == pair[1]:
            n += 1
    return n


def require_count(name, lines, needle, minimum):
    count = sum(1 for line in lines if needle in line)
    if count < minimum:
        FAILURES.append(f"{name}: {needle} appears {count} times, "
                        f"expected at least {minimum}")

def require_adjacent(name, lines, first, second, minimum=1):
    n = 0
    for i in range(len(lines) - 1):
        if lines[i] == first and lines[i + 1] == second:
            n += 1
    if n < minimum:
        FAILURES.append(f"{name}: adjacent pair {first!r} -> {second!r} "
                        f"occurs {n} times, expected at least {minimum}")


def main():
    raw = START_S.read_text(encoding="utf-8").splitlines()
    warm = normalize(block(raw, "@ Warm resume.", ".Lcold_boot:"))
    cold = normalize(block(raw, ".Lcold_boot:", "cpsr_c, #0xD3"))
    resume = normalize(block(raw, "xbus_dipir_resume:", "2:"))

    # Every validity condition of the warm entry.
    require_sequence("warm: sentinel", warm,
                     ["ldr r2, =0xB00710AD", "cmp r1, r2", "bne .Lcold_boot"])
    if count_adjacent(warm, ["cmp r1, r2", "bne .Lcold_boot"]) < 2:
        FAILURES.append("warm: expected at least 2 immediate cmp/bne rejection pairs (sentinel + continuation)")
    require_sequence("warm: DIPIR reset reason", warm,
                     ["tst r1, #0x40", "beq .Lcold_boot"])
    require_sequence("warm: memory-config flag", warm,
                     ["ldr r0, =0x64", "ldr r1, [r0]", "cmp r1, #0",
                      "bne .Lcold_boot"])
    require_sequence("warm: continuation label", warm,
                     ["ldr r2, =xbus_dipir_resume", "cmp r1, r2",
                      "bne .Lcold_boot"])
    # continuation check is covered by the count above; no separate adjacency needed.
    require_sequence("warm: continuation alignment", warm,
                     ["tst r1, #3", "bne .Lcold_boot"])
    require_sequence("warm: stack alignment", warm,
                     ["tst r2, #3", "bne .Lcold_boot"])
    require_sequence("warm: stack lower bound", warm,
                     ["ldr r3, =0x00010000", "cmp r2, r3", "blo .Lcold_boot"])
    require_sequence("warm: stack vs recorded DRAM", warm,
                     ["ldr r3, =0x60", "ldr r3, [r3]", "cmp r3, r2",
                      "bls .Lcold_boot"])
    require_sequence("warm: DRAM lower bound", warm,
                     ["cmp r3, #0x00100000", "blo .Lcold_boot"])
    require_sequence("warm: DRAM upper bound", warm,
                     ["cmp r3, #0x00800000", "bhi .Lcold_boot"])
    require_sequence("warm: MADAM cross-check", warm,
                     ["ldr r0, =0x03300004", "ldr r0, [r0]",
                      "cmp r3, r2", "bne .Lcold_boot"])
    require_sequence("warm: SVC context", warm,
                     ["ldr r3, =0x48", "ldr r3, [r3]", "and r3, r3, #0x1F",
                      "cmp r3, #0x13", "bne .Lcold_boot"])
    reset = normalize(block(raw, "xbus_dipir_reset:", "xbus_dipir_resume:"))
    require_count("warm: continuation loaded", warm, "mov r12, r1", 1)
    require_count("warm: stack captured", warm, "mov r2, sp", 1)
    require_count("warm: publisher r3 cleared", reset, "mov r3, #0", 1)
    require_count("warm: publisher branch", reset, "str r1, [r0]", 1)
    # A reset does not define SPSR; the warm path must not read it.
    if any("spsr" in line for line in warm):
        FAILURES.append("warm: reads SPSR (a reset does not define it)")
    # The one-shot information is consumed only after all checks.
    require_sequence("warm: consume one-shot", warm,
                     ["ldr r0, =0x40", "mov r1, #0", "str r1, [r0]",
                      "mov r3, #1", "mov pc, r12"])
    require_count("warm: r12 loaded", warm, "mov r12, r1", 1)
    require_count("warm: sp captured", warm, "mov r2, sp", 1)
    require_count("warm: MADAM MiB shift", warm, "lsl #20", 1)
    require_count("warm: rejection branches", warm, ".Lcold_boot", 12)

    # The cold path must never leave stale resume information behind.
    require_sequence("cold: clear one-shot", cold,
                     ["ldr r0, =0x40", "mov r1, #0", "str r1, [r0]",
                      "str r1, [r0, #4]", "str r1, [r0, #8]"])

    # The continuation return address is validated again after the reset.
    require_sequence("resume: expected return address", resume,
                     ["ldr r1, =0x44", "ldr r1, [r1]", "cmp r0, r1",
                      "bne .Lcold_boot"])
    require_sequence("resume: return alignment", resume,
                     ["tst r0, #3", "bne .Lcold_boot"])
    require_sequence("resume: ROM lower bound", resume,
                     ["ldr r1, =0x03000000", "cmp r0, r1", "blo .Lcold_boot"])
    require_sequence("resume: ROM upper bound", resume,
                     ["ldr r1, =0x0301F000", "cmp r0, r1", "bhs .Lcold_boot"])
    require_count("resume: reset gating present", resume, "cmp r3, #0", 1)
    require_count("resume: reset gating branch", resume, "beq 2f", 1)
    require_count("resume: pop return", resume, "pop {r0}", 1)
    require_adjacent("resume: reset gating cmp->beq", resume, "cmp r3, #0", "beq 2f", 1)
    require_adjacent("resume: beq->pop return ordering", resume, "beq 2f", "pop {r0}", 1)
    require_sequence("resume: clear one-shot", resume,
                     ["ldr r1, =0x44", "mov r2, #0", "str r2, [r1]",
                      "str r2, [r1, #4]", "mov pc, r0"])

    # The publisher records the context before asserting the CLIO reset.
    require_sequence("reset: publish context", reset,
                     ["ldr r0, =0x40", "str r1, [r0]", "ldr r0, =0x44",
                      "str lr, [r0]", "mrs r1, cpsr", "ldr r0, =0x48",
                      "str r1, [r0]", "ldr r0, =0x03400028",
                      "mov r1, #0x30", "str r1, [r0]"])

    if FAILURES:
        for failure in FAILURES:
            print(f"warm-resume source test: FAIL: {failure}", file=sys.stderr)
        return 1
    print("warm-resume source test: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
