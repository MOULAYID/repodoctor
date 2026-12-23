import io
import json
import os
import tempfile
import unittest
from urllib.error import HTTPError
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from repodoctor.checks import run_checks, score
from repodoctor.cli import main
from repodoctor.fixes import create_fix_pr, estimated_score, plan_fixes
from repodoctor.report import as_html, as_json, markdown, terminal
from repodoctor.sources import GitHubError, _request, load_local, parse_repo

NOW = datetime(2026, 12, 23, tzinfo=timezone.utc)
README = "# Demo\n\n" + "Install: pip install demo. Usage: demo run. " * 30 + \
    "\n![Tests](https://github.com/o/r/actions/workflows/tests.yml/badge.svg)\nDemo: https://o.github.io/r/\n"


def good_data():
    return {
        "meta": {"description": "A genuinely useful demo repository for testing",
                 "topics": ["python", "cli", "automation"],
                 "homepage": "https://o.github.io/r/", "language": "Python"},
        "files": {"README.md", "LICENSE", "CONTRIBUTING.md", "SECURITY.md", ".gitignore",
                  ".github/workflows/tests.yml", ".github/dependabot.yml",
                  ".github/ISSUE_TEMPLATE/bug_report.md", "tests/test_demo.py"},
        "contents": {"README.md": README,
                     ".github/workflows/tests.yml":
                         "name: Tests\npermissions:\n  contents: read\n"
                         "jobs:\n  t:\n    steps:\n      - uses: actions/checkout@v4\n"},
        "issues": [], "prs": [], "releases": 2,
        "last_commit": (NOW - timedelta(days=3)).isoformat(),
        "branch_protection": True, "local": False, "owner": "o", "repo": "r",
    }


def bad_data():
    return {"meta": {"description": "", "topics": [], "homepage": "", "language": "Python"},
            "files": {"main.py"}, "contents": {},
            "issues": [{"number": 1, "title": "old",
                        "updated_at": (NOW - timedelta(days=200)).isoformat()}],
            "prs": [{"number": 2, "created_at": (NOW - timedelta(days=60)).isoformat()}],
            "releases": 0, "last_commit": (NOW - timedelta(days=500)).isoformat(),
            "branch_protection": False, "local": False, "owner": "o", "repo": "r"}


def by_id(checks):
    return {c["id"]: c for c in checks}


class TestChecks(unittest.TestCase):
    def test_good_repo_scores_high(self):
        checks = run_checks(good_data(), now=NOW)
        value, grade = score(checks)
        self.assertGreaterEqual(value, 90)
        self.assertEqual(grade, "A")

    def test_bad_repo_scores_low(self):
        checks = run_checks(bad_data(), now=NOW)
        value, _ = score(checks)
        self.assertLess(value, 30)
        ids = by_id(checks)
        for cid in ("readme", "license", "ci", "tests", "description", "recency"):
            self.assertEqual(ids[cid]["status"], "fail", cid)

    def test_stale_issue_and_aging_pr_warn(self):
        ids = by_id(run_checks(bad_data(), now=NOW))
        self.assertEqual(ids["stale_issues"]["status"], "warn")
        self.assertEqual(ids["aging_prs"]["status"], "warn")

    def test_unpinned_action_fails(self):
        data = good_data()
        data["contents"][".github/workflows/tests.yml"] += "      - uses: foo/bar@main\n"
        ids = by_id(run_checks(data, now=NOW))
        self.assertEqual(ids["pinned_actions"]["status"], "fail")

    def test_quoted_action_ref_is_checked(self):
        data = good_data()
        data["contents"][".github/workflows/tests.yml"] += '      - uses: "foo/bar@main"\n'
        self.assertEqual(by_id(run_checks(data))["pinned_actions"]["status"], "fail")

    def test_unavailable_contents_are_not_guessed(self):
        data = good_data()
        data["files"].add(".github/workflows/unavailable.yml")
        del data["contents"]["README.md"]
        checks = by_id(run_checks(data))
        self.assertEqual(checks["readme"]["status"], "pass")
        for key in ("readme_length", "readme_sections", "readme_badges", "readme_demo",
                    "pinned_actions", "workflow_permissions"):
            self.assertEqual(checks[key]["status"], "unknown", key)

    def test_release_evidence_does_not_claim_a_total(self):
        self.assertEqual(by_id(run_checks(good_data()))["releases"]["evidence"],
                         "At least one release published.")

    def test_missing_workflow_permissions_warns(self):
        data = good_data()
        data["contents"][".github/workflows/tests.yml"] = \
            "name: Tests\njobs:\n  t:\n    steps:\n      - uses: actions/checkout@v4\n"
        ids = by_id(run_checks(data, now=NOW))
        self.assertEqual(ids["workflow_permissions"]["status"], "warn")

    def test_unknown_excluded_from_score(self):
        checks = [{"id": "a", "status": "pass", "weight": 10},
                  {"id": "b", "status": "unknown", "weight": 90}]
        self.assertEqual(score(checks), (100, "A"))

    def test_local_mode_marks_api_checks_unknown(self):
        data = good_data()
        data["local"] = True
        ids = by_id(run_checks(data, now=NOW))
        self.assertEqual(ids["description"]["status"], "unknown")
        self.assertEqual(ids["license"]["status"], "pass")


class TestFixes(unittest.TestCase):
    def test_branch_creation_failure_stops_all_writes(self):
        plan = [{"path": "LICENSE", "action": "create", "content": "license"}]
        with mock.patch("repodoctor.fixes._request", side_effect=[
            {"default_branch": "main"}, {"object": {"sha": "base"}},
            GitHubError("GitHub API 422 for git/refs"),
        ]) as request:
            with self.assertRaises(GitHubError):
                create_fix_pr("o", "r", plan, "test-token", 0, 10)
        self.assertEqual(request.call_count, 3)

    def test_unified_diff_preserves_changes_and_missing_final_newlines(self):
        from repodoctor.fixes import unified_fix_diff
        self.assertEqual(unified_fix_diff({
            "path": "README.md", "action": "update", "original": "old", "content": "new\n",
        }), "--- a/README.md\n+++ b/README.md\n@@ -1 +1 @@\n-old\n"
            "\\ No newline at end of file\n+new\n")

    def test_plan_for_bad_repo(self):
        data = bad_data()
        plan = plan_fixes(data, run_checks(data, now=NOW), owner_name="Moulay")
        paths = {p["path"] for p in plan}
        for expected in ("LICENSE", "SECURITY.md", "CONTRIBUTING.md",
                         ".github/dependabot.yml", ".gitignore",
                         ".github/ISSUE_TEMPLATE/bug_report.md"):
            self.assertIn(expected, paths)
        lic = next(p for p in plan if p["path"] == "LICENSE")
        self.assertIn("Copyright (c) ", lic["content"])
        self.assertIn("Moulay", lic["content"])

    def test_plan_empty_for_good_repo(self):
        data = good_data()
        self.assertEqual(plan_fixes(data, run_checks(data, now=NOW)), [])

    def test_badge_insertion_and_permissions_fix(self):
        data = good_data()
        data["contents"]["README.md"] = "# Demo\n\nInstall and usage. " + "x" * 600
        data["contents"][".github/workflows/tests.yml"] = \
            "name: Tests\njobs:\n  t:\n    steps:\n      - uses: actions/checkout@v4\n"
        plan = plan_fixes(data, run_checks(data, now=NOW))
        readme_fix = next(p for p in plan if p["path"] == "README.md")
        self.assertIn("badge.svg", readme_fix["content"])
        wf_fix = next(p for p in plan if p["path"].endswith("tests.yml"))
        self.assertIn("permissions:\n  contents: read", wf_fix["content"])

    def test_estimated_score_improves(self):
        data = bad_data()
        checks = run_checks(data, now=NOW)
        before, _ = score(checks)
        after, _ = estimated_score(checks, plan_fixes(data, checks), score)
        self.assertGreater(after, before)

    def test_dependabot_language_ecosystem(self):
        data = bad_data()
        plan = plan_fixes(data, run_checks(data, now=NOW))
        dep = next(p for p in plan if p["path"].endswith("dependabot.yml"))
        self.assertIn('"pip"', dep["content"])
        self.assertIn('"github-actions"', dep["content"])


class TestSourcesAndReports(unittest.TestCase):
    def test_parse_repo(self):
        self.assertEqual(parse_repo("MOULAYID/foundercrew"), ("MOULAYID", "foundercrew"))
        self.assertEqual(parse_repo("https://github.com/MOULAYID/foundercrew.git"),
                         ("MOULAYID", "foundercrew"))
        with self.assertRaises(ValueError):
            parse_repo("just-a-name")

    def test_parse_repo_rejects_malformed_components(self):
        for target in ("owner/repo?x", "owner//repo", "owner/repo#section", "owner/.."):
            with self.subTest(target=target), self.assertRaises(ValueError):
                parse_repo(target)

    def test_rate_limit_has_actionable_error(self):
        for token in (None, "test-token"):
            with self.subTest(authenticated=bool(token)):
                error = HTTPError("https://api.github.com/repos/o/r", 403, "Forbidden",
                                  {"X-RateLimit-Remaining": "0"}, io.BytesIO(b"Rate limit exceeded"))
                with mock.patch("repodoctor.sources.urllib.request.urlopen", side_effect=error):
                    with self.assertRaisesRegex(GitHubError, "GitHub API rate limit reached") as caught:
                        _request("https://api.github.com/repos/o/r", token)
                self.assertEqual("set GITHUB_TOKEN" in str(caught.exception), not token)

    def test_load_local(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "README.md").write_text(README, encoding="utf-8")
            (root / "LICENSE").write_text("MIT", encoding="utf-8")
            (root / "tests").mkdir()
            (root / "tests" / "test_x.py").write_text("def test_x(): pass\n")
            data = load_local(tmp)
            ids = by_id(run_checks(data, now=NOW))
            self.assertEqual(ids["readme"]["status"], "pass")
            self.assertEqual(ids["license"]["status"], "pass")
            self.assertEqual(ids["tests"]["status"], "pass")

    def test_reports_render(self):
        checks = run_checks(good_data(), now=NOW)
        value, grade = score(checks)
        self.assertIn("Health score", terminal("o", "r", checks, value, grade))
        self.assertIn("| Check |", markdown("o", "r", checks, value, grade))
        parsed = json.loads(as_json("o", "r", checks, value, grade))
        self.assertEqual(parsed["score"], value)
        self.assertIn("<table>", as_html("o", "r", checks, value, grade))

    def test_coverage_counts_all_evaluated_statuses_and_lists_unknown_reasons(self):
        checks = [
            {"id": status, "title": status.title(), "status": status, "evidence": "Evaluated.",
             "fix": "", "weight": 1}
            for status in ("pass", "warn", "fail")
        ]
        reasons = [
            {"id": "branch", "title": "Branch protection", "reason": "Needs admin access."},
            {"id": "workflow", "title": "Workflow permissions", "reason": "Contents unavailable."},
        ]
        checks.extend(dict(item, evidence=item["reason"], status="unknown", fix="", weight=5)
                      for item in reasons)

        summary = "Audit coverage: 3/5 checks evaluated (2 unknown)."
        for render in (terminal, markdown, as_html):
            with self.subTest(format=render.__name__):
                output = render("o", "r", checks, *score(checks))
                self.assertLess(output.index("50/100"), output.index(summary))
                for item in reasons:
                    self.assertIn(item["title"], output)
                    self.assertIn(item["reason"], output)

        payload = json.loads(as_json("o", "r", checks, *score(checks)))
        self.assertEqual(payload["score"], 50)
        self.assertEqual(payload["checks"], checks)
        self.assertEqual(payload["coverage"],
                         {"evaluated": 3, "total": 5, "unknown_count": 2, "unknown": reasons})

    def test_coverage_handles_no_unknown_and_all_unknown(self):
        checks = run_checks(good_data(), now=NOW)
        payload = json.loads(as_json("o", "r", checks, *score(checks)))
        self.assertEqual(payload["coverage"],
                         {"evaluated": len(checks), "total": len(checks),
                          "unknown_count": 0, "unknown": []})
        self.assertNotIn("<h2>Unknown checks</h2>", as_html("o", "r", checks, *score(checks)))

        checks = [{"id": "ci", "title": "CI <check>", "status": "unknown",
                   "evidence": "Missing <workflow>", "fix": "", "weight": 1}]
        output = as_html("o", "r", checks, *score(checks))
        self.assertIn("0/1 checks evaluated (1 unknown).", output)
        self.assertIn("<strong>CI &lt;check&gt;</strong>: Missing &lt;workflow&gt;", output)
        self.assertNotIn("<workflow>", output)

    def test_html_escapes(self):
        checks = [{"id": "x", "title": "<script>", "status": "fail",
                   "evidence": "<b>bad</b>", "fix": "fix", "weight": 1}]
        out = as_html("o", "r", checks, 0, "F")
        self.assertNotIn("<script>", out)


class TestCli(unittest.TestCase):
    def _run(self, argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = main(argv)
        return code, buf.getvalue()

    def test_check_local_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "README.md").write_text(README, encoding="utf-8")
            Path(tmp, "LICENSE").write_text("MIT", encoding="utf-8")
            code, out = self._run(["check", "--local", tmp])
            self.assertEqual(code, 0)
            self.assertIn("Health score:", out)
            self.assertRegex(out, r"Health score: [^\n]+\nAudit coverage: \d+/\d+ checks evaluated")
            self.assertIn("Unknown - Branch protection: Local mode: needs GitHub API.", out)

    def test_fix_local_is_dry_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "main.py").write_text("print(1)\n")
            code, out = self._run(["fix", "--local", tmp])
            self.assertEqual(code, 0)
            self.assertIn("LICENSE", out)
            self.assertIn("Audit coverage:", out)
            self.assertIn("Unknown - Branch protection: Local mode: needs GitHub API.", out)
            self.assertIn("nothing was changed", out)
            self.assertFalse(Path(tmp, "LICENSE").exists())

    def test_fix_without_yes_refuses(self):
        with mock.patch("repodoctor.cli.load_github", return_value=bad_data()):
            code, out = self._run(["fix", "o/r"])
        self.assertEqual(code, 2)
        self.assertIn("Approval required", out)

    def test_fix_dry_run_remote(self):
        with mock.patch("repodoctor.cli.load_github", return_value=bad_data()):
            code, out = self._run(["fix", "o/r", "--dry-run"])
        self.assertEqual(code, 0)
        self.assertIn("Planned changes", out)

    def test_show_content_displays_complete_files(self):
        with mock.patch("repodoctor.cli.load_github", return_value=bad_data()):
            code, out = self._run(["fix", "o/r", "--dry-run", "--show-content"])
        self.assertEqual(code, 0)
        self.assertIn("SOFTWARE.", out)

    def test_terminal_escapes_unsupported_characters_under_cp1252(self):
        data = good_data()
        data["meta"]["description"] = "Example description: \u03bb and \u2014"
        stream = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
        with stream, redirect_stdout(stream), mock.patch("repodoctor.cli.load_github", return_value=data):
            self.assertEqual(main(["check", "o/r"]), 0)
            stream.flush()
            self.assertIn(r"\u03bb", stream.buffer.getvalue().decode("cp1252"))

    def test_check_preserves_json_under_cp1252(self):
        data = good_data()
        data["meta"]["description"] = "Example with characters: \u03bb and \u2014"
        stream = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
        with stream, redirect_stdout(stream), mock.patch("repodoctor.cli.load_github", return_value=data):
            self.assertEqual(main(["check", "o/r", "--format", "json"]), 0)
            stream.flush()
            report = json.loads(stream.buffer.getvalue().decode("cp1252"))
        self.assertIn(data["meta"]["description"], str(report))

    def test_reuse_one_audit_for_offline_preview_and_all_reports(self):
        data = good_data()
        data["branch_protection"] = None
        data["files"].difference_update({".github/dependabot.yml", "LICENSE"})
        data["contents"]["README.md"] = "# Example\n\nInstall and usage.\n"
        with tempfile.TemporaryDirectory() as tmp:
            snapshot = Path(tmp, "audit.json")
            with mock.patch("repodoctor.cli.load_github", return_value=data) as load:
                code, live = self._run(["check", "o/r", "--format", "json", "--save-audit", str(snapshot)])
                self.assertEqual(code, 0)
                load.assert_called_once_with("o", "r")
            with mock.patch("repodoctor.cli.load_github", side_effect=AssertionError("network")), \
                 mock.patch("repodoctor.cli.load_local", side_effect=AssertionError("rescan")):
                args = ["--from-audit", str(snapshot)]
                code, preview = self._run(["fix", *args, "--dry-run"])
                self.assertEqual(code, 0)
                self.assertIn("--- /dev/null\n+++ b/.github/dependabot.yml", preview)
                self.assertIn('+      interval: "weekly"', preview)
                self.assertIn("--- a/README.md\n+++ b/README.md", preview)
                self.assertIn("badge.svg", preview)
                self.assertIn("+SOFTWARE.", preview)
                for fmt in ("md", "json", "html"):
                    code, report = self._run(["report", *args, "--format", fmt])
                    self.assertEqual(code, 0)
                    if fmt == "json":
                        self.assertEqual(json.loads(report), json.loads(live))
                    else:
                        self.assertIn("22/23 checks evaluated (1 unknown).", report)
                saved = json.loads(snapshot.read_text(encoding="utf-8"))
                self.assertEqual(saved["schema_version"], 1)
                self.assertTrue(saved["captured_at"].endswith("+00:00"))

    def test_saved_audit_rejects_writes_and_incompatible_arguments(self):
        with mock.patch("repodoctor.cli.create_fix_pr", side_effect=AssertionError("write")), \
             mock.patch("repodoctor.cli.load_github", side_effect=AssertionError("network")):
            for argv in (
                ["fix", "--from-audit", "x", "--yes"],
                ["fix", "--from-audit", "x", "--yes", "--dry-run"],
                ["fix", "--from-audit", "x"],
                ["report", "o/r", "--from-audit", "x"],
                ["report", "--from-audit", "x", "--ai"],
            ):
                with self.subTest(argv=argv), mock.patch("sys.stderr", new_callable=io.StringIO) as error:
                    self.assertEqual(self._run(argv)[0], 1)
                    self.assertIn("--from-audit", error.getvalue())

    def test_report_cannot_overwrite_its_saved_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "audit.json")
            path.write_text("original", encoding="utf-8")
            with mock.patch("sys.stderr", new_callable=io.StringIO) as error:
                code, _ = self._run(["report", "--from-audit", str(path), "-o", str(path)])
            self.assertEqual(code, 1)
            self.assertIn("output must be different", error.getvalue())
            self.assertEqual(path.read_text(encoding="utf-8"), "original")

    def test_invalid_or_unsupported_saved_audit_fails_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "audit.json")
            for contents, message in (
                ("{", "Could not read saved audit"),
                ('{"schema_version": 2}', "Unsupported saved audit schema"),
                ('{"schema_version": 1}', "Invalid saved audit"),
            ):
                path.write_text(contents, encoding="utf-8")
                with self.subTest(contents=contents), mock.patch("sys.stderr", new_callable=io.StringIO) as error:
                    self.assertEqual(self._run(["report", "--from-audit", str(path)])[0], 1)
                    self.assertIn(message, error.getvalue())

    def test_report_files_include_coverage(self):
        data = good_data()
        data["branch_protection"] = None
        with tempfile.TemporaryDirectory() as tmp, mock.patch(
            "repodoctor.cli.load_github", return_value=data
        ):
            for fmt in ("md", "json", "html"):
                with self.subTest(format=fmt):
                    path = Path(tmp, f"report.{fmt}")
                    code, out = self._run(["report", "o/r", "--format", fmt, "-o", str(path)])
                    self.assertEqual(code, 0)
                    self.assertIn("22/23 checks evaluated (1 unknown).", out)
                    self.assertIn("Could not read protection (needs admin/token).", out)
                    written = path.read_text(encoding="utf-8")
                    if fmt == "json":
                        self.assertEqual(json.loads(written)["coverage"]["unknown"][0]["id"],
                                         "branch_protection")
                    else:
                        self.assertIn("22/23 checks evaluated (1 unknown).", written)
                        self.assertIn("Could not read protection (needs admin/token).", written)

    def test_report_json_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "README.md").write_text(README, encoding="utf-8")
            code, out = self._run(["report", "--local", tmp, "--format", "json"])
            self.assertEqual(code, 0)
            self.assertIn("score", json.loads(out))

    def test_ai_without_key_still_audits(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, {}, clear=True):
            Path(tmp, "README.md").write_text(README, encoding="utf-8")
            code, out = self._run(["check", "--local", tmp, "--ai"])
            self.assertEqual(code, 0)
            self.assertIn("Health score:", out)


if __name__ == "__main__":
    unittest.main()
