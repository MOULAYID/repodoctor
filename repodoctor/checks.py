"""Health checks and scoring. Pure functions over a RepoData dict (no network)."""
from __future__ import annotations

import re
from datetime import datetime, timezone

PASS, WARN, FAIL, UNKNOWN = "pass", "warn", "fail", "unknown"
_POINTS = {PASS: 1.0, WARN: 0.5, FAIL: 0.0}


def _check(cid, title, status, evidence, fix, weight):
    return {"id": cid, "title": title, "status": status,
            "evidence": evidence, "fix": fix, "weight": weight}


def _has(files, *names):
    lower = {f.lower() for f in files}
    return any(n.lower() in lower for n in names)


def _find(files, *names):
    lower = {f.lower(): f for f in files}
    for n in names:
        if n.lower() in lower:
            return lower[n.lower()]
    return None


def _days_since(iso, now=None):
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return ((now or datetime.now(timezone.utc)) - dt).days


def run_checks(data, now=None):
    """data keys: meta(dict|None), files(set[str]), contents(dict path->text),
    issues(list), prs(list), releases(int|None), last_commit(iso|None),
    branch_protection(True/False/None), local(bool)"""
    files = set(data.get("files") or set())
    contents = data.get("contents") or {}
    meta = data.get("meta") or {}
    local = bool(data.get("local"))
    checks = []

    readme_path = _find(files, "README.md", "README.rst", "README.txt", "README")
    readme = contents.get(readme_path, "") if readme_path else ""
    if not readme_path:
        checks.append(_check("readme", "README exists", FAIL,
                             "No README file found.",
                             "Add a README with what it does, install, and usage.", 10))
    elif readme_path not in contents:
        checks.append(_check("readme", "README exists", PASS,
                             f"{readme_path} present; contents unavailable.", "", 10))
        for cid, title, weight in (
            ("readme_length", "README has substance", 4),
            ("readme_sections", "README install + usage", 6),
            ("readme_badges", "README badges", 3),
            ("readme_demo", "Screenshot / demo link", 3),
        ):
            checks.append(_check(cid, title, UNKNOWN, "README contents unavailable.", "", weight))
    else:
        checks.append(_check("readme", "README exists", PASS,
                             f"{readme_path} present ({len(readme)} chars).", "", 10))
        low = readme.lower()
        if len(readme) < 500:
            checks.append(_check("readme_length", "README has substance", WARN,
                                 f"README is only {len(readme)} chars.",
                                 "Expand: problem, features, install, usage, example.", 4))
        else:
            checks.append(_check("readme_length", "README has substance", PASS,
                                 f"README is {len(readme)} chars.", "", 4))
        has_install = any(k in low for k in ("install", "quickstart", "getting started", "setup"))
        has_usage = any(k in low for k in ("usage", "example", "how to use", "```"))
        if has_install and has_usage:
            checks.append(_check("readme_sections", "README install + usage", PASS,
                                 "Install and usage/example sections found.", "", 6))
        elif has_install or has_usage:
            checks.append(_check("readme_sections", "README install + usage", WARN,
                                 "Only one of install/usage found.",
                                 "Add both an install and a usage section.", 6))
        else:
            checks.append(_check("readme_sections", "README install + usage", FAIL,
                                 "No install or usage section found.",
                                 "Add install steps and a usage example.", 6))
        if "![" in readme and ("badge" in low or "shields.io" in low or "actions/workflows" in low):
            checks.append(_check("readme_badges", "README badges", PASS,
                                 "Badge images found in README.", "", 3))
        else:
            checks.append(_check("readme_badges", "README badges", WARN,
                                 "No badges in README.",
                                 "Add CI/license badges (repodoctor fix can insert a row).", 3))
        if ("![" in readme and "badge" not in low) or "demo" in low or "screenshot" in low \
                or ".github.io" in low:
            checks.append(_check("readme_demo", "Screenshot / demo link", PASS,
                                 "Screenshot, demo, or site link found.", "", 3))
        else:
            checks.append(_check("readme_demo", "Screenshot / demo link", WARN,
                                 "No screenshot or demo link in README.",
                                 "Add a screenshot or a live demo link near the top.", 3))

    lic = _find(files, "LICENSE", "LICENSE.md", "LICENSE.txt", "LICENCE", "COPYING")
    checks.append(_check("license", "License file", PASS if lic else FAIL,
                         f"{lic} present." if lic else "No LICENSE file.",
                         "" if lic else "Add a LICENSE (repodoctor fix adds MIT).", 8))

    contrib = _find(files, "CONTRIBUTING.md", ".github/CONTRIBUTING.md", "docs/CONTRIBUTING.md")
    checks.append(_check("contributing", "CONTRIBUTING guide", PASS if contrib else WARN,
                         f"{contrib} present." if contrib else "No CONTRIBUTING.md.",
                         "" if contrib else "Add CONTRIBUTING.md so first PRs are easy.", 4))

    workflows = sorted(f for f in files
                       if f.startswith(".github/workflows/") and f.endswith((".yml", ".yaml")))
    checks.append(_check("ci", "CI workflow", PASS if workflows else FAIL,
                         f"{len(workflows)} workflow(s): {', '.join(workflows[:3])}"
                         if workflows else "No GitHub Actions workflow.",
                         "" if workflows else "Add a CI workflow that runs your tests.", 8))

    if workflows:
        unread = [w for w in workflows if w not in contents]
        wf_text = "\n".join(contents.get(w, "") for w in workflows)
        action_ref = r"""(?m)^\s*(?:-\s*)?uses:\s*['"]?[\w./-]+@[\w./-]+"""
        unpinned = sorted({ref.rsplit("@", 1)[1] for ref in re.findall(action_ref, wf_text)
                           if ref.rsplit("@", 1)[1] in ("main", "master")})
        if unpinned:
            checks.append(_check("pinned_actions", "Actions avoid @main/@master", FAIL,
                                 f"Unpinned action refs: @{', @'.join(unpinned)}.",
                                 "Pin actions to a version tag or full SHA.", 4))
        elif unread:
            checks.append(_check("pinned_actions", "Actions avoid @main/@master", UNKNOWN,
                                 "Some workflow contents unavailable.", "", 4))
        else:
            checks.append(_check("pinned_actions", "Actions avoid @main/@master", PASS,
                                 "No @main/@master action refs.", "", 4))
        missing_perm = [w for w in workflows
                        if w in contents and not re.search(r"(?m)^permissions\s*:", contents[w])]
        if missing_perm:
            checks.append(_check("workflow_permissions", "Workflow permissions block", WARN,
                                 f"No top-level permissions in: {', '.join(missing_perm)}.",
                                 "Add 'permissions: contents: read' (least privilege).", 4))
        elif not unread:
            checks.append(_check("workflow_permissions", "Workflow permissions block", PASS,
                                 "All workflows declare permissions.", "", 4))
        else:
            checks.append(_check("workflow_permissions", "Workflow permissions block", UNKNOWN,
                                 "Workflow contents unavailable.", "", 4))

    dep = _find(files, ".github/dependabot.yml", ".github/dependabot.yaml")
    checks.append(_check("dependabot", "Dependabot config", PASS if dep else WARN,
                         f"{dep} present." if dep else "No dependabot.yml.",
                         "" if dep else "Add dependabot.yml for dependency + action updates.", 4))

    sec = _find(files, "SECURITY.md", ".github/SECURITY.md", "docs/SECURITY.md")
    checks.append(_check("security", "SECURITY.md", PASS if sec else WARN,
                         f"{sec} present." if sec else "No SECURITY.md.",
                         "" if sec else "Add SECURITY.md with a private reporting path.", 4))

    templates = [f for f in files if f.startswith(".github/ISSUE_TEMPLATE/")]
    checks.append(_check("issue_templates", "Issue templates", PASS if templates else WARN,
                         f"{len(templates)} template file(s)." if templates
                         else "No issue templates.",
                         "" if templates else "Add bug/feature issue templates.", 3))

    gi = _find(files, ".gitignore")
    checks.append(_check("gitignore", ".gitignore", PASS if gi else WARN,
                         ".gitignore present." if gi else "No .gitignore.",
                         "" if gi else "Add a .gitignore for your stack.", 3))

    has_tests = any(f.startswith(("tests/", "test/", "spec/")) or "/test_" in f
                    or f.endswith(("_test.py", ".test.js", ".test.ts", "_test.go"))
                    for f in files)
    checks.append(_check("tests", "Tests present", PASS if has_tests else FAIL,
                         "Test files found." if has_tests else "No tests directory/files.",
                         "" if has_tests else "Add tests and run them in CI.", 8))

    if local:
        for cid, title in (("description", "Repo description"), ("topics", "Topics"),
                           ("website", "Website link"), ("branch_protection", "Branch protection"),
                           ("stale_issues", "Stale issues"), ("aging_prs", "Aging PRs"),
                           ("releases", "Releases")):
            checks.append(_check(cid, title, UNKNOWN, "Local mode: needs GitHub API.", "", 3))
    else:
        desc = (meta.get("description") or "").strip()
        checks.append(_check("description", "Repo description",
                             PASS if len(desc) >= 20 else (WARN if desc else FAIL),
                             f"Description: {desc[:90]}" if desc else "No description set.",
                             "" if len(desc) >= 20 else "Write a one-line description with the promise.", 4))
        topics = meta.get("topics") or []
        checks.append(_check("topics", "Topics", PASS if len(topics) >= 3 else WARN,
                             f"{len(topics)} topic(s): {', '.join(topics[:6])}",
                             "" if len(topics) >= 3 else "Add 3-8 topics for discoverability.", 3))
        site = (meta.get("homepage") or "").strip()
        checks.append(_check("website", "Website link", PASS if site else WARN,
                             f"Website: {site}" if site else "No website set in About.",
                             "" if site else "Set the About website (docs site or demo).", 3))
        bp = data.get("branch_protection")
        if bp is None:
            checks.append(_check("branch_protection", "Branch protection", UNKNOWN,
                                 "Could not read protection (needs admin/token).", "", 4))
        else:
            checks.append(_check("branch_protection", "Branch protection",
                                 PASS if bp else WARN,
                                 "Default branch is protected." if bp
                                 else "Default branch has no protection rules.",
                                 "" if bp else "Protect main: require PR + green CI.", 4))
        issues = data.get("issues") or []
        stale = [i for i in issues if (_days_since(i.get("updated_at"), now) or 0) > 90]
        if not issues:
            checks.append(_check("stale_issues", "Stale open issues", PASS,
                                 "No open issues.", "", 4))
        elif stale:
            checks.append(_check("stale_issues", "Stale open issues", WARN,
                                 f"{len(stale)} of {len(issues)} open issue(s) untouched >90d.",
                                 "Triage: label, reply, or close with a reason.", 4))
        else:
            checks.append(_check("stale_issues", "Stale open issues", PASS,
                                 f"{len(issues)} open issue(s), none stale.", "", 4))
        prs = data.get("prs") or []
        aging = [p for p in prs if (_days_since(p.get("created_at"), now) or 0) > 30]
        if aging:
            checks.append(_check("aging_prs", "Aging open PRs", WARN,
                                 f"{len(aging)} PR(s) open >30d.",
                                 "Review or close aging PRs; contributors churn on silence.", 4))
        else:
            checks.append(_check("aging_prs", "Aging open PRs", PASS,
                                 f"{len(prs)} open PR(s), none aging >30d.", "", 4))
        rel = data.get("releases")
        if rel is None:
            checks.append(_check("releases", "Releases", UNKNOWN, "Release data unavailable.", "", 3))
        else:
            checks.append(_check("releases", "Releases", PASS if rel else WARN,
                                 "At least one release published." if rel else "No releases published.",
                                 "" if rel else "Publish a GitHub Release so users can find a version.", 3))

    days = _days_since(data.get("last_commit"), now)
    if days is None:
        checks.append(_check("recency", "Recent activity", UNKNOWN,
                             "Last commit date unknown.", "", 4))
    elif days <= 90:
        checks.append(_check("recency", "Recent activity", PASS,
                             f"Last commit {days}d ago.", "", 4))
    elif days <= 365:
        checks.append(_check("recency", "Recent activity", WARN,
                             f"Last commit {days}d ago.",
                             "Ship something or note maintenance status in README.", 4))
    else:
        checks.append(_check("recency", "Recent activity", FAIL,
                             f"Last commit {days}d ago.",
                             "Repo looks abandoned; revive or archive honestly.", 4))
    return checks


def score(checks):
    """Return (score 0-100, grade). Unknown checks are excluded."""
    total = sum(c["weight"] for c in checks if c["status"] != UNKNOWN)
    if not total:
        return 0, "?"
    earned = sum(c["weight"] * _POINTS[c["status"]] for c in checks if c["status"] != UNKNOWN)
    value = round(100 * earned / total)
    grade = ("A" if value >= 90 else "B" if value >= 80 else "C" if value >= 70
             else "D" if value >= 55 else "F")
    return value, grade
