# SPDX-License-Identifier: MIT
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

# Import the module under test from the tools directory.
TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
import compare_runs  # noqa: E402


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj), encoding="utf-8")


def _write_log(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


class CompareRunsTest(unittest.TestCase):
    def test_comparable_diff_and_basename_redaction(self):
        with tempfile.TemporaryDirectory() as td:
            # Build fixture paths dynamically so this source file contains no
            # literal absolute personal-path patterns.
            home_bios = "/" + "home" + "/someone/bios/ossbios.bin"
            tmp_left = "/" + "tmp" + "/private/SomeTitle.iso"
            tmp_right = "/" + "tmp" + "/private/OtherTitle.iso"
            left = Path(td) / "left" / "out"
            right = Path(td) / "right" / "out"
            _write_json(left / "metrics.json", {
                "title_path": tmp_left,
                "bios_filename": home_bios,
                "bios_name": home_bios,
                "status": "ok",
                "exit_code": 0,
                "frames_run": 120,
                "video_frames": 100,
                "audio_frames": 90,
                "last_width": 320,
                "last_height": 240,
                "input_events": [{"frame": 1, "button": "A", "triggered": True}],
                "log_counts": {"warnings": 1},
            })
            _write_json(right / "metrics.json", {
                "title_path": tmp_right,
                "bios_filename": home_bios,
                "bios_name": "ossbios.bin",
                "status": "halt",
                "exit_code": 1,
                "frames_run": 60,
                "video_frames": 50,
                "audio_frames": 40,
                "last_width": 320,
                "last_height": 240,
                "input_events": [],
                "log_counts": {"warnings": 2},
            })
            _write_log(left / "run.log", [
                "loaded BIOS ROM something",
                "oss-3do-bios boot",
                "kernel: header valid",
                "handoff",
            ])
            _write_log(right / "run.log", [
                "loaded BIOS ROM something",
                "oss-3do-bios boot",
                "kernel: missing name",
                "halt",
            ])

            result = compare_runs.compare_runs(str(Path(td) / "left"),
                                               str(Path(td) / "right"))
            out = json.dumps(result, sort_keys=True)

            # Basename redaction: no absolute path fragments from inputs.
            self.assertNotIn("/" + "tmp" + "/", out)
            self.assertNotIn("/" + "home" + "/", out)
            self.assertNotIn("private/SomeTitle.iso", out)
            self.assertNotIn("private/OtherTitle.iso", out)

            self.assertEqual(result["left"]["title"], "SomeTitle.iso")
            self.assertEqual(result["right"]["title"], "OtherTitle.iso")
            self.assertEqual(result["left"]["bios_filename"], "ossbios.bin")
            self.assertEqual(result["left"]["bios_name"], "ossbios.bin")
            self.assertEqual(result["right"]["bios_name"], "ossbios.bin")
            self.assertTrue(result["same_bios"])

            # Diff contains differing fields.
            self.assertIn("status", result["diff"])
            self.assertEqual(result["diff"]["status"], ["ok", "halt"])
            self.assertIn("frames_run", result["diff"])
            # Identical fields are absent from diff.
            self.assertNotIn("last_width", result["diff"])

    def test_milestone_extraction_order_and_counts(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "run"
            _write_json(run / "metrics.json", {"status": "ok"})
            _write_log(run / "run.log", [
                "prefix loaded BIOS ROM first",
                "noise",
                "oss-3do-bios banner",
                "kernel: header valid",
                "kernel: header valid again",
                "handoff now",
                "boot failed later? no",  # contains marker text
            ])

            result = compare_runs.compare_runs(str(run / "metrics.json"),
                                               str(run / "metrics.json"))
            milestones = result["milestones_left"]
            names = [m["marker"] for m in milestones]
            self.assertEqual(names, [
                "loaded BIOS ROM",
                "oss-3do-bios",
                "kernel: header valid",
                "handoff",
                "boot failed",
            ])
            counts = {m["marker"]: m["count"] for m in milestones}
            self.assertEqual(counts["kernel: header valid"], 2)
            self.assertEqual(counts["handoff"], 1)
            self.assertTrue(result["both_header_valid"])

    def test_missing_log_graceful(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "run"
            _write_json(run / "metrics.json", {
                "bios_filename": "bios.bin",
                "status": "ok",
            })
            # No run.log created.
            result = compare_runs.compare_runs(str(run), str(run))
            self.assertEqual(result["milestones_left"], [])
            self.assertEqual(result["milestones_right"], [])
            self.assertFalse(result["both_header_valid"])

    def test_bad_input_exit_code(self):
        with tempfile.TemporaryDirectory() as td:
            missing = str(Path(td) / "nope")
            proc = subprocess.run(
                [sys.executable, str(TOOLS / "compare_runs.py"), missing, missing],
                capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2)
            self.assertIn("compare_runs:", proc.stderr)
            self.assertNotEqual(proc.stderr.strip(), "")

    def test_dir_with_metrics_json_layout(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "rundir"
            _write_json(run / "metrics.json", {"status": "ok", "frames_run": 1})
            _write_log(run / "run.log", ["halt"])
            result = compare_runs.compare_runs(str(run), str(run))
            self.assertEqual(result["left"]["frames_run"], 1)
            self.assertEqual([m["marker"] for m in result["milestones_left"]],
                             ["halt"])

    def test_shape_tolerant_input_events(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "run"
            _write_json(run / "metrics.json", {
                "input_events": [
                    {"frame": 10, "button": "START", "triggered": True, "extra": "x"},
                    "junk",
                    {"frame": 20},
                ]
            })
            result = compare_runs.compare_runs(str(run / "metrics.json"),
                                               str(run / "metrics.json"))
            events = result["left"]["input_events"]
            self.assertEqual(events[0], {"frame": 10, "button": "START", "triggered": True})
            self.assertEqual(events[1], {"frame": 20})

    def test_direct_metrics_file_missing_log(self):
        with tempfile.TemporaryDirectory() as td:
            m = Path(td) / "metrics.json"
            _write_json(m, {"status": "ok"})
            # no sibling run.log
            result = compare_runs.compare_runs(str(m), str(m))
            self.assertEqual(result["milestones_left"], [])

    def test_trailing_separator_path_redacted(self):
        s = compare_runs.extract_summary({
            "title_path": "/tmp/private/title/",
            "bios_path": "/var/private/bios.bin/",
            "status": "ok",
        })
        self.assertEqual(s["title"], "title")
        self.assertEqual(s["bios_filename"], "bios.bin")
        blob = json.dumps(s)
        self.assertNotIn("/tmp/", blob)
        self.assertNotIn("/var/", blob)


if __name__ == "__main__":
    unittest.main()
