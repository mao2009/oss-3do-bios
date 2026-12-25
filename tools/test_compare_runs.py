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
            self.assertTrue(result["same_bios_basename"])
            self.assertNotIn("same_bios", result)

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
                "boot failed: kernel AIF validation",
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
            self.assertTrue(result["both_header_valid_marker"])
            self.assertNotIn("both_header_valid", result)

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
            self.assertFalse(result["both_header_valid_marker"])
            self.assertEqual(result["log_status_left"], "absent")
            self.assertEqual(result["log_status_right"], "absent")

    def test_bad_input_exit_code(self):
        with tempfile.TemporaryDirectory() as td:
            missing = str(Path(td) / "nope-missing-path")
            proc = subprocess.run(
                [sys.executable, str(TOOLS / "compare_runs.py"), missing, missing],
                capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2)
            self.assertIn("compare_runs: input not found", proc.stderr)
            self.assertNotIn(missing, proc.stderr)
            self.assertNotIn("nope-missing-path", proc.stderr)

            bad = Path(td) / "bad.json"
            bad.write_text("{not json", encoding="utf-8")
            proc2 = subprocess.run(
                [sys.executable, str(TOOLS / "compare_runs.py"), str(bad), str(bad)],
                capture_output=True, text=True)
            self.assertEqual(proc2.returncode, 2)
            self.assertIn("compare_runs: invalid JSON input", proc2.stderr)
            self.assertNotIn(str(bad), proc2.stderr)
            self.assertNotIn("bad.json", proc2.stderr)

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

    def test_same_bios_basename_different_dirs(self):
        with tempfile.TemporaryDirectory() as td:
            left = Path(td) / "left" / "out"
            right = Path(td) / "right" / "out"
            _write_json(left / "metrics.json", {
                "bios_filename": "/one/place/ossbios.bin",
                "status": "ok",
            })
            _write_json(right / "metrics.json", {
                "bios_filename": "/another/place/ossbios.bin",
                "status": "ok",
            })
            result = compare_runs.compare_runs(str(Path(td) / "left"),
                                               str(Path(td) / "right"))
            self.assertTrue(result["same_bios_basename"])
            self.assertNotIn("same_bios", result)

            _write_json(right / "metrics.json", {
                "bios_filename": "/another/place/other.bin",
                "status": "ok",
            })
            result2 = compare_runs.compare_runs(str(Path(td) / "left"),
                                                str(Path(td) / "right"))
            self.assertFalse(result2["same_bios_basename"])
            self.assertNotIn("same_bios", result2)

    def test_marker_false_positives_and_real_formats(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "run"
            _write_json(run / "metrics.json", {"status": "ok"})
            _write_log(run / "run.log", [
                "kernel: header validation failed",
                "no handoff performed",
                "boot failed later? no",
            ])
            result = compare_runs.compare_runs(str(run / "metrics.json"),
                                               str(run / "metrics.json"))
            self.assertEqual(result["milestones_left"], [])
            self.assertEqual(result["milestones_right"], [])

            _write_log(run / "run.log", [
                "[Opera]: loaded BIOS ROM - oss-3do-bios.bin",
                "kernel: header valid",
                "handoff",
                "boot failed: kernel AIF validation",
            ])
            result2 = compare_runs.compare_runs(str(run / "metrics.json"),
                                                str(run / "metrics.json"))
            names = [m["marker"] for m in result2["milestones_left"]]
            self.assertEqual(names, [
                "loaded BIOS ROM",
                "oss-3do-bios",
                "kernel: header valid",
                "handoff",
                "boot failed",
            ])

    def test_log_status_states(self):
        with tempfile.TemporaryDirectory() as td:
            # absent: None path
            lines, state = compare_runs._read_log(None)
            self.assertEqual(state, "absent")
            self.assertEqual(lines, [])
            self.assertEqual(compare_runs._scan_milestones(lines), [])

            # absent: missing file
            missing = str(Path(td) / "no-such-run.log")
            lines2, state2 = compare_runs._read_log(missing)
            self.assertEqual(state2, "absent")
            self.assertEqual(lines2, [])

            # present: readable file (even with zero markers)
            p = Path(td) / "run.log"
            p.write_text("nothing interesting here\n", encoding="utf-8")
            lines3, state3 = compare_runs._read_log(str(p))
            self.assertEqual(state3, "present")
            self.assertEqual(compare_runs._scan_milestones(lines3), [])

            # unreadable: directory path (open raises OSError/IsADirectoryError)
            dir_path = str(Path(td))
            lines4, state4 = compare_runs._read_log(dir_path)
            self.assertEqual(state4, "unreadable")
            self.assertEqual(lines4, [])
            self.assertEqual(compare_runs._scan_milestones(lines4), [])

    def test_synthetic_real_shape_validation(self):
        s = compare_runs.extract_summary({
            "status": "ok",
            "exit_code": 7,
            "frames_run": 123,
            "video_frames": 120,
            "audio_frames": 9999,
            "last_width": 640,
            "last_height": 480,
            "log_counts": {"debug": 1, "info": 2, "warn": 3, "error": 4},
            "input_events": [
                {"spec": "100F+12F=RIGHT", "button": "RIGHT",
                 "start_frame": 100, "end_frame": 112, "triggered": True},
                {"spec": "200F+12F=A", "button": "A",
                 "start_frame": 200, "end_frame": 212, "triggered": False},
            ],
            "bios_filename": "/tmp/bios/oss-3do-bios.bin",
            "bios_name": "OSS 3DO BIOS (open source)",
            "title_path": "/tmp/discs/Game.iso",
        })
        self.assertEqual(s["status"], "ok")
        self.assertEqual(s["exit_code"], 7)
        self.assertEqual(s["frames_run"], 123)
        self.assertEqual(s["video_frames"], 120)
        self.assertEqual(s["audio_frames"], 9999)
        self.assertEqual(s["last_width"], 640)
        self.assertEqual(s["last_height"], 480)
        self.assertEqual(s["log_counts"], {"debug": 1, "info": 2, "warn": 3, "error": 4})
        self.assertEqual(s["input_events"], [
            {"button": "RIGHT", "start_frame": 100, "end_frame": 112, "triggered": True},
            {"button": "A", "start_frame": 200, "end_frame": 212, "triggered": False},
        ])
        for ev in s["input_events"]:
            self.assertNotIn("spec", ev)
        self.assertEqual(s["bios_filename"], "oss-3do-bios.bin")
        self.assertEqual(s["title"], "Game.iso")

    def test_non_string_title_bios_rejected(self):
        s = compare_runs.extract_summary({
            "title_path": {"p": "/private/x.iso"},
            "bios_path": ["/private/b.bin"],
            "bios_name": 42,
            "status": "ok\n",
        })
        self.assertIsNone(s["title"])
        self.assertIsNone(s["bios_filename"])
        self.assertIsNone(s["bios_name"])
        self.assertIsNone(s["status"])

    def test_argparse_error_no_argv_leak(self):
        import subprocess as _sp
        secret = "/private/should/not/appear"
        r = _sp.run([sys.executable, str(TOOLS / "compare_runs.py"), "a", "b", secret],
                    capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertNotIn(secret, r.stderr)
        self.assertIn("invalid arguments", r.stderr)


if __name__ == "__main__":
    unittest.main()
