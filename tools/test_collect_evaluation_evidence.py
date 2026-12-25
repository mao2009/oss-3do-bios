#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Precedence tests for the evaluation collector (CR11-06)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import collect_evaluation_evidence as collector  # noqa: E402


def r(code):
    return {"exit_code": code}


class Precedence(unittest.TestCase):
    def test_all_pass(self):
        self.assertEqual(collector.overall_exit([r(0), r(0)], []), 0)

    def test_fail_only(self):
        self.assertEqual(collector.overall_exit([r(0), r(1)], []), 1)

    def test_skip_only_is_partial(self):
        self.assertEqual(collector.overall_exit([r(0), r(2)], ["x"]), 2)

    def test_fail_plus_skip_is_failure_not_partial(self):
        # CR11-06: FAIL must not be masked by SKIPPED.
        self.assertEqual(collector.overall_exit([r(1), r(2)], ["x"]), 1)

    def test_timeout_is_failure(self):
        self.assertEqual(collector.overall_exit([r(124)], []), 1)
        self.assertEqual(collector.overall_exit([r(124), r(2)], ["x"]), 1)

    def test_error_code_is_failure(self):
        self.assertEqual(collector.overall_exit([r(3)], []), 1)

    def test_empty_results_no_skip_is_success(self):
        self.assertEqual(collector.overall_exit([], []), 0)


class ValidateResults(unittest.TestCase):
    def test_valid(self):
        self.assertTrue(collector.validate_results(
            [{"name": "a", "exit_code": 0}, {"name": "b", "exit_code": 2}]))

    def test_empty_rejected(self):
        self.assertFalse(collector.validate_results([]))

    def test_non_int_exit_rejected(self):
        self.assertFalse(collector.validate_results([{"name": "a", "exit_code": "0"}]))
        self.assertFalse(collector.validate_results([{"name": "a", "exit_code": 0.0}]))
        self.assertFalse(collector.validate_results([{"name": "a", "exit_code": True}]))

    def test_duplicate_names_rejected(self):
        self.assertFalse(collector.validate_results(
            [{"name": "a", "exit_code": 0}, {"name": "a", "exit_code": 0}]))

    def test_malformed_entries_rejected(self):
        self.assertFalse(collector.validate_results([{"exit_code": 0}]))
        self.assertFalse(collector.validate_results(["a"]))
        self.assertFalse(collector.validate_results(None))

    def test_unknown_code_is_failure_not_pass(self):
        bad = [{"name": "a", "exit_code": 99}]
        self.assertEqual(collector.overall_exit(bad, []), 1)


if __name__ == "__main__":
    unittest.main()
