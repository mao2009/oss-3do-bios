#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Mock-validator tests for tools/biosdevkit_gate.py.

Every test drives the gate in process against a small executable stand-in for
BiosDevKit, so no real validator or network access is needed.  The tests cover
the modes, provenance, strict JSON validation, subprocess limits and the
approved-WARN policy.
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
import biosdevkit_gate as gate  # noqa: E402

ALL_REQUIRED = (
    gate.REQUIRED_ROM_CHECKS + gate.REQUIRED_ELF_CHECKS + gate.REQUIRED_CROSS_CHECKS
)
ROM = bytes((i * 7 + 1) & 0xFF for i in range(gate.ROM_SIZE))
ELF = b"\x7fELF" + b"\x00" * 60


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def make_report(rom: bytes = ROM, elf: bytes | None = ELF, *,
                warn: tuple[str, ...] = (),
                statuses: dict[str, str] | None = None,
                drop: tuple[str, ...] = (),
                extra: list[dict] | None = None,
                summary_override: dict | None = None,
                status: str | None = None) -> dict:
    """Build a complete, valid-looking 3DO report."""
    statuses = statuses or {}
    checks = []
    for check_id in ALL_REQUIRED:
        if check_id in drop:
            continue
        detail = "ok"
        if check_id == "rom.sha256":
            detail = sha256(rom)
        elif check_id == "rom.size":
            detail = f"{len(rom)} bytes (test)"
        check_status = statuses.get(check_id, "warn" if check_id in warn else "pass")
        checks.append({"id": check_id, "status": check_status, "detail": detail})
    checks.extend(extra or [])
    summary = {key: 0 for key in gate.SUMMARY_KEYS}
    for check in checks:
        summary[check["status"]] += 1
    if summary_override:
        summary.update(summary_override)
    if status is None:
        status = "fail" if summary["fail"] else "pass"
    return {
        "platform": "3do",
        "status": status,
        "summary": summary,
        "checks": checks,
    }


def write_mock(directory: Path, *, version: str = "biosdevkit 0.1.0",
               report: object | None = None, raw: str | None = None,
               body: str | None = None, exit_code: int = 0,
               sleep: float = 0) -> Path:
    """Write an executable mock validator and return its path."""
    lines = [
        "#!/usr/bin/env python3",
        "import json, sys, time",
        f"VERSION = {version!r}",
        "if '--version' in sys.argv:",
        "    print(VERSION)",
        "    sys.exit(0)",
    ]
    if sleep:
        lines.append(f"time.sleep({sleep})")
    if report is not None:
        lines.append(f"REPORT = {report!r}")
        lines.append("print(json.dumps(REPORT))")
    if raw is not None:
        lines.append(f"sys.stdout.write({raw!r})")
    if body:
        lines.append(body)
    lines.append(f"sys.exit({exit_code})")
    path = directory / "biosdevkit"
    path.write_text("\n".join(lines) + "\n")
    path.chmod(0o755)
    return path


def invoke(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = gate.main(argv)
    return code, out.getvalue(), err.getvalue()


@contextlib.contextmanager
def no_ci():
    """Run as a developer would, even when the test suite runs in CI."""
    saved = {name: os.environ.pop(name) for name in gate.CI_ENV_VARS
             if name in os.environ}
    try:
        yield
    finally:
        os.environ.update(saved)


@contextlib.contextmanager
def pinned(tool: Path | None = None, *, commit: str = "a" * 40,
           version: str = "0.1.0", digest: str | None = None):
    if digest is None and tool is not None:
        digest = sha256(tool.read_bytes())
    with mock.patch.multiple(
        gate,
        PINNED_COMMIT=commit,
        PINNED_VERSION=version,
        PINNED_BINARY_SHA256=digest or "b" * 64,
    ):
        yield


class GateCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.rom = self.tmp / "rom.bin"
        self.rom.write_bytes(ROM)
        self.elf = self.tmp / "image.elf"
        self.elf.write_bytes(ELF)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_gate(self, *extra: str, report: object | None = None,
                 mode: str = "required") -> tuple[int, str, str]:
        if report is None:
            report = make_report()
        tool = write_mock(self.tmp, report=report)
        argv = ["--rom", str(self.rom), "--elf", str(self.elf),
                "--biosdevkit", str(tool), "--mode", mode, *extra]
        with pinned(tool):
            return invoke(argv)

    def assert_fails(self, result: tuple[int, str, str], needle: str) -> None:
        code, out, err = result
        self.assertNotEqual(code, 0, f"expected failure, got:\n{out}\n{err}")
        self.assertIn(needle, err)

    def assert_passes(self, result: tuple[int, str, str]) -> None:
        code, out, err = result
        self.assertEqual(code, 0, f"expected success, got:\n{out}\n{err}")
        self.assertIn("PASS", out)


class Modes(GateCase):
    def test_missing_tool_optional_skips(self) -> None:
        with no_ci(), \
                mock.patch.object(gate, "DEFAULT_REPO", self.tmp / "absent"), \
                mock.patch.dict(os.environ, {"BIOSDEVKIT": ""}):
            code, out, _ = invoke(["--rom", str(self.rom), "--mode", "optional"])
        self.assertEqual(code, 0)
        self.assertIn("SKIP", out)

    def test_missing_tool_required_fails(self) -> None:
        with mock.patch.object(gate, "DEFAULT_REPO", self.tmp / "absent"), \
                mock.patch.dict(os.environ, {"BIOSDEVKIT": ""}):
            code, _, err = invoke(["--rom", str(self.rom), "--mode", "required"])
        self.assertEqual(code, 1)
        self.assertIn("not found", err)

    def test_ci_forces_required_even_in_optional_mode(self) -> None:
        with mock.patch.object(gate, "DEFAULT_REPO", self.tmp / "absent"), \
                mock.patch.dict(os.environ, {"BIOSDEVKIT": "", "CI": "true"}):
            code, out, err = invoke(["--rom", str(self.rom), "--mode", "optional"])
        self.assertEqual(code, 1)
        self.assertNotIn("SKIP", out)
        self.assertIn("upgraded to required", out)
        self.assertIn("not found", err)

    def test_missing_rom_never_skips(self) -> None:
        with mock.patch.object(gate, "DEFAULT_REPO", self.tmp / "absent"), \
                mock.patch.dict(os.environ, {"BIOSDEVKIT": ""}):
            code, out, err = invoke(["--rom", str(self.tmp / "missing.bin"),
                                    "--mode", "optional"])
        self.assertEqual(code, 1)
        self.assertNotIn("SKIP", out)
        self.assertIn("cannot read ROM", err)

    def test_skip_is_never_counted_as_pass(self) -> None:
        report = make_report(statuses={"elf.header": "skip"})
        self.assert_fails(self.run_gate(report=report),
                          "SKIP is not PASS")


class ToolSelection(GateCase):
    def test_explicit_missing_binary_fails_without_fallback(self) -> None:
        fallback = write_mock(self.tmp, report=make_report())
        argv = ["--rom", str(self.rom), "--biosdevkit", str(self.tmp / "missing")]
        with pinned(fallback), mock.patch.dict(os.environ, {"BIOSDEVKIT": str(fallback)}):
            code, _, err = invoke(argv)
        self.assertEqual(code, 1)
        self.assertIn("(explicit)", err)
        self.assertIn("not found", err)

    def test_explicit_directory_is_not_a_binary(self) -> None:
        directory = self.tmp / "dir"
        directory.mkdir()
        argv = ["--rom", str(self.rom), "--biosdevkit", str(directory)]
        with pinned(commit="a" * 40):
            code, _, err = invoke(argv)
        self.assertEqual(code, 1)
        self.assertIn("not a regular file", err)

    def test_non_executable_binary_fails(self) -> None:
        tool = write_mock(self.tmp, report=make_report())
        tool.chmod(0o644)
        argv = ["--rom", str(self.rom), "--biosdevkit", str(tool)]
        with pinned(commit="a" * 40):
            code, _, err = invoke(argv)
        self.assertEqual(code, 1)
        self.assertIn("not executable", err)

    def test_environment_binary_is_used(self) -> None:
        tool = write_mock(self.tmp, report=make_report())
        with pinned(tool), mock.patch.dict(os.environ, {"BIOSDEVKIT": str(tool)}):
            code, _, err = invoke(["--rom", str(self.rom), "--elf", str(self.elf)])
        self.assertEqual(code, 0, err)


class Provenance(GateCase):
    def test_binary_sha_mismatch_fails(self) -> None:
        tool = write_mock(self.tmp, report=make_report())
        with pinned(tool, digest="0" * 64):
            code, _, err = invoke(["--rom", str(self.rom), "--biosdevkit", str(tool)])
        self.assertEqual(code, 1)
        self.assertIn("SHA-256", err)

    def test_version_mismatch_fails(self) -> None:
        tool = write_mock(self.tmp, report=make_report(), version="biosdevkit 9.9.9")
        with pinned(tool):
            code, _, err = invoke(["--rom", str(self.rom), "--biosdevkit", str(tool)])
        self.assertEqual(code, 1)
        self.assertIn("does not match pinned", err)

    def test_dirty_version_fails(self) -> None:
        tool = write_mock(self.tmp, report=make_report(),
                          version="biosdevkit 0.1.0-dirty")
        with pinned(tool):
            code, _, err = invoke(["--rom", str(self.rom), "--biosdevkit", str(tool)])
        self.assertEqual(code, 1)
        self.assertIn("dirty build", err)

    def _git_repo(self) -> tuple[Path, str]:
        repo = self.tmp / "BiosDevKit"
        repo.mkdir()

        def git(*args: str) -> str:
            return subprocess.run(
                ["git", "-C", str(repo), *args], check=True,
                stdout=subprocess.PIPE, text=True,
            ).stdout.strip()

        git("init", "-q")
        git("config", "user.email", "test@example.invalid")
        git("config", "user.name", "Test")
        (repo / "Cargo.toml").write_text("[package]\nname = 'biosdevkit'\n")
        git("add", ".")
        git("commit", "-q", "-m", "pin")
        return repo, git("rev-parse", "HEAD")

    def test_source_commit_mismatch_fails(self) -> None:
        repo, head = self._git_repo()
        tool = write_mock(self.tmp, report=make_report())
        with pinned(tool, commit="f" * 40):
            code, _, err = invoke([
                "--rom", str(self.rom), "--biosdevkit", str(tool),
                "--mode", "strict", "--source", str(repo),
            ])
        self.assertEqual(code, 1)
        self.assertIn("does not match pinned commit", err)

    def test_dirty_source_checkout_fails(self) -> None:
        repo, head = self._git_repo()
        (repo / "Cargo.toml").write_text("dirty\n")
        tool = write_mock(self.tmp, report=make_report())
        with pinned(tool, commit=head):
            code, _, err = invoke([
                "--rom", str(self.rom), "--biosdevkit", str(tool),
                "--mode", "strict", "--source", str(repo),
            ])
        self.assertEqual(code, 1)
        self.assertIn("dirty source checkout", err)

    def test_clean_source_at_pin_passes(self) -> None:
        repo, head = self._git_repo()
        tool = write_mock(self.tmp, report=make_report())
        with pinned(tool, commit=head):
            code, out, err = invoke([
                "--rom", str(self.rom), "--elf", str(self.elf),
                "--biosdevkit", str(tool), "--mode", "strict",
                "--source", str(repo),
            ])
        self.assertEqual(code, 0, err)
        self.assertIn("PASS", out)


class JsonShape(GateCase):
    def _raw(self, raw: str, *extra: str) -> tuple[int, str, str]:
        tool = write_mock(self.tmp, raw=raw)
        argv = ["--rom", str(self.rom), "--biosdevkit", str(tool), *extra]
        with pinned(tool):
            return invoke(argv)

    def test_empty_json_fails(self) -> None:
        self.assert_fails(self._raw(""), "empty JSON report")

    def test_invalid_json_fails(self) -> None:
        self.assert_fails(self._raw("{not json"), "invalid JSON")

    def test_invalid_utf8_fails(self) -> None:
        tool = write_mock(self.tmp, body="sys.stdout.buffer.write(b'\\xff\\xfe')")
        with pinned(tool):
            code, _, err = invoke(["--rom", str(self.rom), "--biosdevkit", str(tool)])
        self.assertEqual(code, 1)
        self.assertIn("not valid UTF-8", err)

    def test_non_object_json_fails(self) -> None:
        for value in (None, [], "text", 42, True):
            with self.subTest(value=value):
                report = json.dumps(value)
                self.assert_fails(self._raw(report), "expected a JSON object")

    def test_duplicate_key_fails(self) -> None:
        self.assert_fails(self._raw('{"platform": "3do", "platform": "x"}'),
                          "duplicate JSON key")

    def test_nan_fails(self) -> None:
        self.assert_fails(self._raw('{"value": NaN}'), "non-finite")

    def test_deep_nesting_fails(self) -> None:
        self.assert_fails(self._raw("[" * 200 + "]" * 200), "nesting")

    def test_huge_json_fails(self) -> None:
        self.assert_fails(self._raw('"' + "x" * 5000 + '"', "--max-json", "100"),
                          "over the 100 cap")

    def test_missing_summary_fails(self) -> None:
        report = make_report()
        del report["summary"]
        self.assert_fails(self.run_gate(report=report),
                          "summary is missing")

    def test_null_summary_fails(self) -> None:
        report = make_report()
        report["summary"] = None
        self.assert_fails(self.run_gate(report=report),
                          "summary is missing or null")

    def test_negative_count_fails(self) -> None:
        report = make_report(summary_override={"pass": -1})
        self.assert_fails(self.run_gate(report=report),
                          "negative")

    def test_boolean_count_fails(self) -> None:
        report = make_report(summary_override={"pass": True})
        self.assert_fails(self.run_gate(report=report),
                          "not an integer")

    def test_unknown_status_fails(self) -> None:
        report = make_report(status="weird")
        self.assert_fails(self.run_gate(report=report),
                          "unknown report status")

    def test_unknown_check_status_fails(self) -> None:
        report = make_report()
        report["checks"][0]["status"] = "mystery"
        self.assert_fails(self.run_gate(report=report),
                          "unknown status")

    def test_summary_count_mismatch_fails(self) -> None:
        report = make_report(summary_override={"pass": 0})
        self.assert_fails(self.run_gate(report=report),
                          "summary.pass=0")


class ReportPolicy(GateCase):
    def test_pass(self) -> None:
        self.assert_passes(self.run_gate())

    def test_approved_warn_passes(self) -> None:
        approval = gate.WarnApproval(
            detail="ok", reason="test", validator_version=gate.PINNED_VERSION,
            rom_sha256=None, scope="test")
        report = make_report(warn=("rom.vector_table",))
        with mock.patch.dict(gate.APPROVED_WARNS, {"rom.vector_table": approval}):
            self.assert_passes(self.run_gate(report=report))

    def test_warn_with_different_detail_fails(self) -> None:
        approval = gate.WarnApproval(
            detail="expected detail", reason="test",
            validator_version=gate.PINNED_VERSION, rom_sha256=None,
            scope="test")
        report = make_report(warn=("rom.vector_table",))
        with mock.patch.dict(gate.APPROVED_WARNS, {"rom.vector_table": approval}):
            self.assert_fails(self.run_gate(report=report), "differs from the approved")

    def test_additional_warn_can_be_approved(self) -> None:
        report = make_report(warn=("elf.header",))
        with no_ci():
            self.assert_passes(self.run_gate("--allow-warn",
                                            "elf.header=ok", report=report))

    def test_unapproved_warn_fails(self) -> None:
        report = make_report(warn=("elf.header",))
        self.assert_fails(self.run_gate(report=report),
                          "unapproved warning")

    def test_missing_required_check_fails(self) -> None:
        report = make_report(drop=("elf.isa_armv3",))
        self.assert_fails(self.run_gate(report=report),
                          "required check elf.isa_armv3 is missing")

    def test_fail_count_fails(self) -> None:
        report = make_report(statuses={"elf.header": "fail"})
        self.assert_fails(self.run_gate(report=report),
                          "failed")

    def test_status_fail_fails(self) -> None:
        report = make_report(status="fail")
        self.assert_fails(self.run_gate(report=report),
                          "status is FAIL")

    def test_rom_identity_mismatch_fails(self) -> None:
        report = make_report()
        for check in report["checks"]:
            if check["id"] == "rom.sha256":
                check["detail"] = "0" * 64
        self.assert_fails(self.run_gate(report=report),
                          "does not match input")

    def test_elf_identity_mismatch_fails(self) -> None:
        extra = [{"id": "elf.sha256", "status": "pass", "detail": "0" * 64}]
        report = make_report(extra=extra)
        self.assert_fails(self.run_gate(report=report),
                          "elf.sha256")

    def test_top_level_identity_mismatch_fails(self) -> None:
        report = make_report()
        report["rom_sha256"] = "0" * 64
        self.assert_fails(self.run_gate(report=report),
                          "rom identity")

    def test_exit_code_mismatch_fails(self) -> None:
        tool = write_mock(self.tmp, report=make_report(), exit_code=1)
        with pinned(tool):
            code, _, err = invoke(["--rom", str(self.rom), "--elf", str(self.elf),
                                   "--biosdevkit", str(tool)])
        self.assertEqual(code, 1)
        self.assertIn("validator exited 1", err)

    def test_zero_exit_with_failing_status_fails(self) -> None:
        report = make_report(statuses={"elf.header": "fail"})
        report["status"] = "fail"
        tool = write_mock(self.tmp, report=report, exit_code=0)
        with pinned(tool):
            code, _, err = invoke(["--rom", str(self.rom), "--elf", str(self.elf),
                                   "--biosdevkit", str(tool)])
        self.assertEqual(code, 1)
        self.assertIn("exited 0 but", err)


class MalformedTypes(GateCase):
    """Every malformed JSON type is a clean FAIL, never an exception."""

    def test_check_status_unhashable_or_wrong(self) -> None:
        for bad in ([], {}, None, 1, True, "mystery"):
            with self.subTest(bad=bad):
                report = make_report()
                report["checks"][0]["status"] = bad
                self.assert_fails(self.run_gate(report=report), "unknown status")

    def test_checks_not_a_list(self) -> None:
        for bad in (1, "abc", {}, None, True):
            with self.subTest(bad=bad):
                report = make_report()
                report["checks"] = bad
                self.assert_fails(self.run_gate(report=report),
                                  "checks is missing or is not a list")

    def test_check_entry_not_an_object(self) -> None:
        report = make_report()
        report["checks"].extend([1, "x", None, []])
        self.assert_fails(self.run_gate(report=report), "is not an object")

    def test_invalid_check_id(self) -> None:
        for bad in (None, 1, "", [], {}):
            with self.subTest(bad=bad):
                report = make_report()
                report["checks"][0]["id"] = bad
                self.assert_fails(self.run_gate(report=report),
                                  "id is not a non-empty string")

    def test_duplicate_check_id(self) -> None:
        report = make_report()
        report["checks"].append(dict(report["checks"][0]))
        self.assert_fails(self.run_gate(report=report), "duplicate check id")

    def test_summary_wrong_type(self) -> None:
        for bad in ([], "x", 3, True):
            with self.subTest(bad=bad):
                report = make_report()
                report["summary"] = bad
                self.assert_fails(self.run_gate(report=report),
                                  "expected an object")

    def test_summary_count_wrong_type(self) -> None:
        for bad in ("1", [], {}, None, True, 1.5):
            with self.subTest(bad=bad):
                report = make_report(summary_override={"pass": bad})
                self.assert_fails(self.run_gate(report=report), "summary.pass")

    def test_display_does_not_raise_after_validation_failure(self) -> None:
        report = make_report()
        report["checks"] = [1, "x", None,
                            {"id": "a", "status": "warn", "detail": {}},
                            {"id": [], "status": "warn"}]
        code, out, err = self.run_gate(report=report)
        self.assertEqual(code, 1, out + err)
        self.assertIn("FAIL", err)


class WarnApprovalPolicy(GateCase):
    def test_allow_warn_refused_in_ci(self) -> None:
        with mock.patch.dict(os.environ, {"CI": "true"}):
            with self.assertRaises(SystemExit):
                invoke(["--rom", str(self.rom), "--allow-warn", "elf.header=ok"])

    def test_allow_warn_refused_in_strict_mode(self) -> None:
        with self.assertRaises(SystemExit):
            invoke(["--rom", str(self.rom), "--mode", "strict",
                    "--allow-warn", "elf.header=ok"])

    def test_allow_warn_requires_an_exact_detail(self) -> None:
        with self.assertRaises(SystemExit):
            invoke(["--rom", str(self.rom), "--allow-warn", "elf.header"])


class InputLimits(GateCase):
    def test_rom_must_be_exactly_one_mib(self) -> None:
        self.rom.write_bytes(ROM[:-1])
        code, _, err = invoke(["--rom", str(self.rom)])
        self.assertEqual(code, 1)
        self.assertIn("expected exactly", err)

    def test_elf_is_size_capped(self) -> None:
        tool = write_mock(self.tmp, report=make_report())
        big = self.tmp / "big.elf"
        with big.open("wb") as handle:
            handle.truncate(gate.MAX_ELF_BYTES + 1)
        with pinned(tool):
            code, _, err = invoke(["--rom", str(self.rom), "--elf", str(big),
                                   "--biosdevkit", str(tool)])
        self.assertEqual(code, 1)
        self.assertIn("over the", err)

    def test_fifo_is_rejected_without_opening_it(self) -> None:
        fifo = self.tmp / "rom.fifo"
        os.mkfifo(fifo)
        code, _, err = invoke(["--rom", str(fifo)])
        self.assertEqual(code, 1)
        self.assertIn("not a regular file", err)

    def test_directory_is_rejected(self) -> None:
        code, _, err = invoke(["--rom", str(self.tmp)])
        self.assertEqual(code, 1)
        self.assertIn("not a regular file", err)


class Limits(GateCase):
    def test_timeout_fails_and_kills_the_process(self) -> None:
        tool = write_mock(self.tmp, sleep=5)
        with pinned(tool):
            code, _, err = invoke(["--rom", str(self.rom), "--biosdevkit", str(tool),
                                   "--timeout", "0.5"])
        self.assertEqual(code, 1)
        self.assertIn("timed out", err)

    def test_huge_stdout_is_capped(self) -> None:
        tool = write_mock(self.tmp, body="sys.stdout.write('x' * 10000000)")
        with pinned(tool):
            code, _, err = invoke(["--rom", str(self.rom), "--biosdevkit", str(tool),
                                   "--max-stdout", "65536"])
        self.assertEqual(code, 1)
        self.assertIn("stdout exceeded", err)

    def test_timeout_kills_children(self) -> None:
        marker = self.tmp / "grandchild-alive"
        child_code = (
            "import time, pathlib; time.sleep(2); "
            f"pathlib.Path({str(marker)!r}).write_text('alive')"
        )
        body = (
            "import subprocess\n"
            f"subprocess.Popen([sys.executable, '-c', {child_code!r}])\n"
            "time.sleep(5)"
        )
        tool = write_mock(self.tmp, body=body)
        with pinned(tool):
            code, _, err = invoke(["--rom", str(self.rom), "--biosdevkit", str(tool),
                                   "--timeout", "0.7"])
        self.assertEqual(code, 1)
        self.assertIn("timed out", err)
        # Give the orphaned grandchild time to write if it survived.
        import time as _time
        _time.sleep(2.5)
        self.assertFalse(marker.exists(), "grandchild survived the timeout")

    def test_non_finite_timeout_is_rejected(self) -> None:
        for value in ("nan", "inf", "-inf", "0", "-1"):
            with self.subTest(value=value):
                with self.assertRaises(SystemExit):
                    invoke(["--rom", str(self.rom), "--timeout", value])

    def test_absurd_caps_are_rejected(self) -> None:
        for option in ("--max-stdout", "--max-stderr", "--max-json"):
            with self.subTest(option=option):
                with self.assertRaises(SystemExit):
                    invoke(["--rom", str(self.rom), option,
                            str(1 << 62)])

    def test_crash_exit_fails(self) -> None:
        tool = write_mock(self.tmp, exit_code=7)
        with pinned(tool):
            code, _, err = invoke(["--rom", str(self.rom), "--biosdevkit", str(tool)])
        self.assertEqual(code, 1)
        self.assertIn("validator exited 7", err)


if __name__ == "__main__":
    unittest.main()
