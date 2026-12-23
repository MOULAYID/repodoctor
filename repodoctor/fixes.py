"""Safe mechanical fix generation + approval-gated PR creation.

Safety model: fixes are generated locally, shown first (--dry-run), and only
pushed when the maintainer passes --yes with their own GITHUB_TOKEN. Fixes go
to a new branch and ONE pull request. RepoDoctor never pushes to the default
branch, never merges, and never closes issues.
"""
from __future__ import annotations

import base64
import difflib
import re
from datetime import date
from uuid import uuid4

from .sources import API, GitHubError, _request

_GITIGNORE = {
    "Python": "__pycache__/\n*.py[cod]\n.venv/\nvenv/\ndist/\nbuild/\n*.egg-info/\n.env\n",
    "JavaScript": "node_modules/\ndist/\n.env\n*.log\n",
    "TypeScript": "node_modules/\ndist/\n.env\n*.log\n",
    "Go": "bin/\n*.exe\n.env\n",
    "Rust": "target/\n.env\n",
    "Java": "target/\n*.class\n.env\n",
}
_DEFAULT_GITIGNORE = ".env\n*.log\n.DS_Store\n"


def _license(owner):
    return f"""MIT License

Copyright (c) {date.today().year} {owner}

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""


def _security(owner, repo):
    return f"""# Security Policy

## Reporting a vulnerability

Please do not open a public issue for security problems. Instead, use
GitHub's private vulnerability reporting for {owner}/{repo}
(Security tab -> Report a vulnerability), or contact the maintainer
privately. You should get an acknowledgement within a few days.

## Supported versions

Only the latest release is supported with security fixes.
"""


def _contributing(repo):
    return f"""# Contributing to {repo}

Thanks for helping! Small, focused pull requests are the easiest to merge.

## Before you start

- Search existing issues first; open an issue for anything non-trivial.
- One change per pull request, with a clear title.

## Making a change

1. Fork the repo and create a branch.
2. Make your change and add or update tests.
3. Run the test suite locally and make sure it passes.
4. Open a pull request describing what changed and why.

## Reporting bugs

Use the bug report template and include steps to reproduce, expected vs
actual behavior, and your environment.
"""


def _dependabot(language):
    eco = {"Python": "pip", "JavaScript": "npm", "TypeScript": "npm", "Go": "gomod",
           "Rust": "cargo", "Java": "maven", "Ruby": "bundler"}.get(language)
    updates = """  - package-ecosystem: "github-actions"
    directory: "/"
    schedule:
      interval: "weekly"
"""
    if eco:
        updates += f"""  - package-ecosystem: "{eco}"
    directory: "/"
    schedule:
      interval: "weekly"
"""
    return "version: 2\nupdates:\n" + updates


_BUG = """---
name: Bug report
about: Something is broken
labels: bug
---

**What happened**

**Steps to reproduce**
1.

**Expected behavior**

**Environment** (OS, version)
"""
_FEATURE = """---
name: Feature request
about: Suggest an improvement
labels: enhancement
---

**Problem**

**Proposed solution**

**Alternatives considered**
"""
_CONFIG = "blank_issues_enabled: true\n"


def badge_row(owner, repo):
    return (f"[![Tests](https://github.com/{owner}/{repo}/actions/workflows/tests.yml/badge.svg)]"
            f"(https://github.com/{owner}/{repo}/actions/workflows/tests.yml) "
            f"[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)\n")


def plan_fixes(data, checks, owner_name=None):
    """Return list of {path, content, reason, check_id, action, original}."""
    files = set(data.get("files") or set())
    contents = data.get("contents") or {}
    meta = data.get("meta") or {}
    owner, repo = data.get("owner", "owner"), data.get("repo", "repo")
    status = {c["id"]: c["status"] for c in checks}
    plan = []

    def add(path, content, reason, check_id):
        plan.append({"path": path, "content": content, "reason": reason,
                     "check_id": check_id,
                     "action": "update" if path in files else "create",
                     "original": contents.get(path, "")})

    if status.get("license") == "fail":
        add("LICENSE", _license(owner_name or owner),
            "No license = nobody may legally use the code.", "license")
    if status.get("security") in ("warn", "fail"):
        add("SECURITY.md", _security(owner, repo),
            "Gives researchers a private reporting path.", "security")
    if status.get("contributing") in ("warn", "fail"):
        add("CONTRIBUTING.md", _contributing(repo),
            "Lowers the bar for first-time contributors.", "contributing")
    if status.get("dependabot") in ("warn", "fail"):
        add(".github/dependabot.yml", _dependabot(meta.get("language")),
            "Weekly dependency and GitHub Actions update PRs.", "dependabot")
    if status.get("issue_templates") in ("warn", "fail"):
        add(".github/ISSUE_TEMPLATE/bug_report.md", _BUG,
            "Structured bug reports.", "issue_templates")
        add(".github/ISSUE_TEMPLATE/feature_request.md", _FEATURE,
            "Structured feature requests.", "issue_templates")
        add(".github/ISSUE_TEMPLATE/config.yml", _CONFIG,
            "Issue template chooser config.", "issue_templates")
    if status.get("gitignore") in ("warn", "fail"):
        add(".gitignore", _GITIGNORE.get(meta.get("language"), _DEFAULT_GITIGNORE),
            "Keep secrets, caches, and build output out of git.", "gitignore")
    if status.get("readme_badges") == "warn":
        readme = next((p for p in files if p.lower() == "readme.md"), None)
        if readme and contents.get(readme):
            lines = contents[readme].splitlines(keepends=True)
            insert_at = 1 if lines and lines[0].startswith("#") else 0
            lines.insert(insert_at, "\n" + badge_row(owner, repo))
            add(readme, "".join(lines),
                "CI + license badges under the title (check the workflow name matches).",
                "readme_badges")
    if status.get("workflow_permissions") == "warn":
        for path in sorted(files):
            if path.startswith(".github/workflows/") and path.endswith((".yml", ".yaml")) and contents.get(path) and \
                    not re.search(r"(?m)^permissions\s*:", contents[path]):
                add(path, contents[path].rstrip("\n") + "\n\npermissions:\n  contents: read\n",
                    "Least-privilege GITHUB_TOKEN for this workflow.",
                    "workflow_permissions")
    return plan


def unified_fix_diff(item):
    path = item["path"]
    before = "/dev/null" if item["action"] == "create" else f"a/{path}"
    changes = difflib.unified_diff(
        item["original"].splitlines(keepends=True),
        item["content"].splitlines(keepends=True),
        fromfile=before, tofile=f"b/{path}",
    )
    return "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
                   for line in changes)


def estimated_score(checks, plan, score_fn):
    fixed = {p["check_id"] for p in plan}
    after = [dict(c, status="pass") if c["id"] in fixed else c for c in checks]
    return score_fn(after)


def create_fix_pr(owner, repo, plan, token, score_before, score_after):
    """Create branch + commits + one PR. Requires token; caller gates approval."""
    if not token:
        raise GitHubError("GITHUB_TOKEN is required to open a fix PR.")
    if not plan:
        raise GitHubError("Nothing to fix.")
    base = f"{API}/repos/{owner}/{repo}"
    meta = _request(base, token)
    branch_default = meta.get("default_branch") or "main"
    ref = _request(f"{base}/git/ref/heads/{branch_default}", token)
    sha = ref["object"]["sha"]
    branch = f"repodoctor/fixes-{date.today().isoformat()}-{uuid4().hex[:12]}"
    if branch == branch_default:
        raise GitHubError("The generated fix branch matches the default branch.")
    _request(f"{base}/git/refs", token, method="POST",
             payload={"ref": f"refs/heads/{branch}", "sha": sha})
    for item in plan:
        payload = {"message": f"repodoctor: {item['action']} {item['path']}",
                   "content": base64.b64encode(item["content"].encode()).decode(),
                   "branch": branch}
        try:
            existing = _request(f"{base}/contents/{item['path']}?ref={branch}", token)
            if isinstance(existing, dict) and existing.get("sha"):
                payload["sha"] = existing["sha"]
        except GitHubError:
            pass
        _request(f"{base}/contents/{item['path']}", token, method="PUT", payload=payload)
    lines = [f"## RepoDoctor health fixes",
             "",
             f"Health score: **{score_before}/100 -> ~{score_after}/100** (estimated) "
             "if this PR is merged.",
             "",
             "Each change is mechanical and safe to review file by file:",
             ""]
    for item in plan:
        lines.append(f"- `{item['path']}` ({item['action']}) — {item['reason']}")
    lines += ["",
              "Nothing here changes your code. Edit or drop any file before merging; "
              "RepoDoctor never merges and never pushes to the default branch.",
              "",
              "_Opened by [RepoDoctor](https://github.com/MOULAYID/repodoctor) "
              "at the maintainer's request._"]
    pr = _request(f"{base}/pulls", token, method="POST",
                  payload={"title": "RepoDoctor: repo health fixes", "head": branch,
                           "base": branch_default, "body": "\n".join(lines)})
    return pr.get("html_url", "")
