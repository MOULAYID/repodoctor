"""RepoDoctor CLI: check, fix, report. ASCII-safe output (Windows CP1252-safe)."""
from __future__ import annotations

import argparse
import json
import os
import sys
import textwrap
from pathlib import Path

from . import __version__
from .ai import ai_configured, ai_suggestions
from .audit import load_audit, save_audit
from .checks import run_checks, score
from .comparison import compare_audits, comparison_text
from .fixes import create_fix_pr, estimated_score, plan_fixes, unified_fix_diff
from .report import as_html, as_json, markdown, terminal, terminal_coverage
from .sources import load_github, load_local, parse_repo


def _load(args):
    if args.target and args.local:
        raise ValueError("Choose either owner/repo or --local, not both.")
    if args.local:
        return load_local(args.local)
    if not args.target:
        raise ValueError("Give owner/repo or --local PATH.")
    owner, repo = parse_repo(args.target)
    return load_github(owner, repo)


def _audit(args):
    data = _load(args)
    checks = run_checks(data)
    value, grade = score(checks)
    ai_text = None
    if getattr(args, "ai", False):
        if not ai_configured():
            print("Note: --ai needs REPODOCTOR_API_KEY; showing the full audit without AI.",
                  file=sys.stderr)
        else:
            readme = next((v for k, v in data["contents"].items()
                           if k.lower() == "readme.md"), "")
            ai_text = ai_suggestions(data["owner"], data["repo"], checks, readme,
                                     data.get("issues"))
    return data, checks, value, grade, ai_text


def cmd_check(args):
    data, checks, value, grade, ai_text = _audit(args)
    if args.save_audit:
        save_audit(args.save_audit, data, checks, value, grade, ai_text, plan_fixes(data, checks))
    if args.format == "json":
        print(as_json(data["owner"], data["repo"], checks, value, grade, ai_text), end="")
    elif args.format == "md":
        print(markdown(data["owner"], data["repo"], checks, value, grade, ai_text), end="")
    elif args.format == "html":
        print(as_html(data["owner"], data["repo"], checks, value, grade, ai_text), end="")
    else:
        print(terminal(data["owner"], data["repo"], checks, value, grade, ai_text))
    return 0


def cmd_report(args):
    if args.from_audit:
        if args.target or args.local or args.ai:
            raise ValueError("--from-audit cannot be combined with a target, --local, or --ai.")
        if args.output:
            output, source = Path(args.output), Path(args.from_audit)
            if output.resolve() == source.resolve() or (output.exists() and output.samefile(source)):
                raise ValueError("The report output must be different from the saved audit.")
        audit = load_audit(args.from_audit)
        owner, repo = audit["owner"], audit["repo"]
        checks, value, grade, ai_text = audit["checks"], audit["score"], audit["grade"], audit["ai"]
    else:
        data, checks, value, grade, ai_text = _audit(args)
        owner, repo = data["owner"], data["repo"]
    render = {"md": markdown, "json": as_json, "html": as_html}[args.format]
    text = render(owner, repo, checks, value, grade, ai_text)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as fh:
            fh.write(text)
        print(f"Wrote {args.output} (score {value}/100, grade {grade}).")
        print(terminal_coverage(checks))
    else:
        print(text, end="")
    return 0


def cmd_fix(args):
    if args.from_audit:
        if args.target or args.local or args.owner_name or args.yes or not args.dry_run:
            raise ValueError("--from-audit requires --dry-run and cannot be combined with "
                             "a target, --local, --owner-name, or --yes.")
        audit = load_audit(args.from_audit)
        owner, repo = audit["owner"], audit["repo"]
        checks, value, grade = audit["checks"], audit["score"], audit["grade"]
        plan = audit["plan"]
    else:
        data = _load(args)
        owner, repo = data["owner"], data["repo"]
        checks = run_checks(data)
        value, grade = score(checks)
        plan = plan_fixes(data, checks, owner_name=args.owner_name)
    after, _ = estimated_score(checks, plan, score)
    print(f"{owner}/{repo}: score {value}/100 (grade {grade}) "
          f"-> ~{after}/100 after fixes.")
    print(terminal_coverage(checks))
    if args.from_audit:
        print(f"Saved audit captured {audit['captured_at']}.")
    if not plan:
        print("No safe mechanical fixes to apply. Nice repo.")
        return 0
    print(f"\nPlanned changes ({len(plan)} file(s)):")
    for item in plan:
        print(f"  {item['action']:6} {item['path']} - {item['reason']}")
        if args.dry_run or args.local:
            print(unified_fix_diff(item), end="")
        if args.show_content:
            print(textwrap.indent(item["content"].rstrip("\n"), "  "))
    if args.dry_run or args.local:
        print("\nDry run: nothing was changed.")
        if args.from_audit:
            print("To open a PR, run fix against the live repository with --yes and GITHUB_TOKEN.")
        elif not args.local:
            print("Re-run with --yes and GITHUB_TOKEN to open one PR.")
        return 0
    if not args.yes:
        print("\nApproval required: re-run with --yes to create branch "
              f"repodoctor/fixes-<date>-<id> and open ONE pull request. "
              "RepoDoctor never pushes to the default branch and never merges.")
        return 2
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        print("GITHUB_TOKEN is required to open a fix PR.", file=sys.stderr)
        return 2
    url = create_fix_pr(owner, repo, plan, token, value, after)
    print(f"\nFix PR opened: {url}")
    return 0


def cmd_compare(args):
    comparison = compare_audits(load_audit(args.before), load_audit(args.after))
    if args.format == "json":
        print(json.dumps(comparison, indent=2))
    else:
        print(comparison_text(comparison))
    return 0


def build_parser():
    p = argparse.ArgumentParser(
        prog="repodoctor",
        description="RepoDoctor - your repo, maintained while you sleep. "
                    "Audit a GitHub repo, score its health, and open approval-gated fix PRs.")
    p.add_argument("--version", action="version", version=f"repodoctor {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    c = sub.add_parser("check", help="Audit a repo and print its health score")
    c.add_argument("target", nargs="?", help="owner/repo or GitHub URL")
    c.add_argument("--local", metavar="PATH", help="Audit a local folder instead")
    c.add_argument("--ai", action="store_true",
                   help="Add LLM suggestions (needs REPODOCTOR_API_KEY)")
    c.add_argument("--format", choices=["text", "md", "json", "html"], default="text")
    c.add_argument("--save-audit", metavar="PATH", help="Save this audit for offline reuse")
    c.set_defaults(func=cmd_check)

    r = sub.add_parser("report", help="Shareable report (md/json/html)")
    r.add_argument("target", nargs="?", help="owner/repo or GitHub URL")
    r.add_argument("--local", metavar="PATH")
    r.add_argument("--ai", action="store_true")
    r.add_argument("--format", choices=["md", "json", "html"], default="md")
    r.add_argument("-o", "--output", help="Write to this file instead of stdout")
    r.add_argument("--from-audit", metavar="PATH", help="Render a saved audit offline")
    r.set_defaults(func=cmd_report)

    f = sub.add_parser("fix", help="Preview or open an approval-gated fix PR")
    f.add_argument("target", nargs="?", help="owner/repo or GitHub URL")
    f.add_argument("--local", metavar="PATH", help="Preview fixes for a local folder")
    f.add_argument("--dry-run", action="store_true", help="Print planned changes and unified diffs")
    f.add_argument("--yes", action="store_true",
                   help="Approve: create the fix branch and open one PR (needs GITHUB_TOKEN)")
    f.add_argument("--owner-name", help="Name for the generated MIT LICENSE copyright")
    f.add_argument("--show-content", action="store_true", help="Print generated file contents")
    f.add_argument("--from-audit", metavar="PATH", help="Preview a saved audit offline (requires --dry-run)")
    f.set_defaults(func=cmd_fix)
    compare = sub.add_parser("compare", help="Compare two saved audits offline")
    compare.add_argument("before", help="Baseline audit file")
    compare.add_argument("after", help="Current audit file")
    compare.add_argument("--format", choices=["text", "json"], default="text")
    compare.set_defaults(func=cmd_compare)
    return p


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="backslashreplace")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
