import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from repodoctor.audit import save_audit
from repodoctor.checks import score
from repodoctor.cli import main


def check(check_id, status, evidence="Evidence."):
    return {"id": check_id, "title": check_id.capitalize(), "status": status,
            "evidence": evidence, "fix": "", "weight": 4}


class TestCompareCli(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.before = Path(directory.name, "before.json")
        self.after = Path(directory.name, "after.json")

    def save(self, path, checks, owner="Owner", repo="Repo"):
        save_audit(path, {"owner": owner, "repo": repo}, checks, *score(checks), None, [])

    def compare(self, *args):
        output, error = io.StringIO(), io.StringIO()
        with redirect_stdout(output), redirect_stderr(error), mock.patch(
            "urllib.request.urlopen", side_effect=AssertionError("comparison must stay offline")
        ):
            code = main(["compare", str(self.before), str(self.after), *args])
        return code, output.getvalue(), error.getvalue()

    def test_comparison_distinguishes_status_transitions_and_coverage_changes(self):
        self.save(self.before, [
            check("ci", "pass", "Workflow present."), check("license", "fail"),
            check("protection", "pass"), check("release", "unknown"),
            check("legacy", "fail"), check("tests", "pass"),
        ])
        self.save(self.after, [
            check("ci", "warn", "Workflow needs attention."), check("license", "pass"),
            check("protection", "unknown", "Needs admin access."), check("release", "warn"),
            check("new", "fail"), check("tests", "pass"),
        ], owner="owner", repo="repo")

        code, output, error = self.compare()
        self.assertEqual((code, error), (0, ""))
        for heading in ("Regressions", "Recoveries", "Newly unknown", "Newly evaluated",
                        "Added checks", "Removed checks"):
            self.assertIn(f"{heading} (1)", output)
        self.assertIn("Before: pass - Workflow present.", output)
        self.assertIn("After: warn - Workflow needs attention.", output)
        self.assertIn("After: unknown - Needs admin access.", output)
        self.assertIn("Audit coverage changed.", output)

        code, output, error = self.compare("--format", "json")
        self.assertEqual((code, error), (0, ""))
        report = json.loads(output)
        self.assertEqual(report["repo"], "owner/repo")
        self.assertEqual(report["before"]["coverage"]["evaluated"], 5)
        self.assertEqual(report["after"]["coverage"]["evaluated"], 5)
        self.assertEqual(report["score_delta"], report["after"]["score"] - report["before"]["score"])
        expected = {"regressions": "ci", "recoveries": "license", "newly_unknown": "protection",
                    "newly_evaluated": "release", "added": "new", "removed": "legacy"}
        self.assertEqual({key: values[0]["id"] for key, values in report["changes"].items()}, expected)
        self.assertIsNone(report["changes"]["removed"][0]["after"])

    def test_no_status_changes(self):
        self.save(self.before, [check("ci", "pass", "Old evidence")])
        self.save(self.after, [check("ci", "pass", "New evidence")])
        code, output, error = self.compare()
        self.assertEqual((code, error), (0, ""))
        self.assertIn("Score change: +0 points.", output)
        self.assertIn("No check status changes.", output)

    def test_rejects_different_repositories(self):
        self.save(self.before, [check("ci", "pass")])
        self.save(self.after, [check("ci", "warn")], repo="other")
        code, output, error = self.compare()
        self.assertEqual((code, output), (1, ""))
        self.assertIn("same repository", error)

    def test_rejects_missing_or_ambiguous_snapshot(self):
        self.save(self.before, [check("ci", "pass")])
        code, _, error = self.compare()
        self.assertEqual(code, 1)
        self.assertIn("Could not read saved audit", error)
        self.save(self.after, [check("ci", "pass"), check("ci", "warn")])
        code, _, error = self.compare()
        self.assertEqual(code, 1)
        self.assertIn("Duplicate check IDs", error)
