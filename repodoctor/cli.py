"""RepoDoctor CLI: check, fix, report. ASCII-safe output (Windows CP1252-safe)."""
from __future__ import annotations

import argparse
import os
import sys
import textwrap

from . import __version__
from .ai import ai_configured, ai_suggestions
from .checks import run_checks, score
from .fixes import create_fix_pr, estimated_score, plan_fixes
from .report import as_html, as_json, markdown, terminal, terminal_coverage
from .sources import GitHubError, load_github, load_local, parse_repo


def _load(args):
    if getattr(args, "local", None):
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
    data, checks, value, grade, ai_text = _audit(args)
    render = {"md": markdown, "json": as_json, "html": as_html}[args.format]
    text = render(data["owner"], data["repo"], checks, value, grade, ai_text)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as fh:
            fh.write(text)
        print(f"Wrote {args.output} (score {value}/100, grade {grade}).")
        print(terminal_coverage(checks))
    else:
        print(text, end="")
    return 0


def cmd_fix(args):
    if args.local:
        data = load_local(args.local)
    else:
        if not args.target:
            raise ValueError("Give owner/repo (fix PRs need a GitHub repo).")
        owner, repo = parse_repo(args.target)
        data = load_github(owner, repo)
    checks = run_checks(data)
    value, grade = score(checks)
    plan = plan_fixes(data, checks, owner_name=args.owner_name)
    after, _ = estimated_score(checks, plan, score)
    print(f"{data['owner']}/{data['repo']}: score {value}/100 (grade {grade}) "
          f"-> ~{after}/100 after fixes.")
    print(terminal_coverage(checks))
    if not plan:
        print("No safe mechanical fixes to apply. Nice repo.")
        return 0
    print(f"\nPlanned changes ({len(plan)} file(s)):")
    for item in plan:
        print(f"  {item['action']:6} {item['path']} - {item['reason']}")
        if args.show_content:
            print(textwrap.indent(item["content"].rstrip("\n"), "  "))
    if args.dry_run or args.local:
        print("\nDry run: nothing was changed."
              + (" Local mode never writes; run fix on owner/repo to open a PR."
                 if args.local else " Re-run with --yes and GITHUB_TOKEN to open one PR."))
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
    url = create_fix_pr(data["owner"], data["repo"], plan, token, value, after)
    print(f"\nFix PR opened: {url}")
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
    c.set_defaults(func=cmd_check)

    r = sub.add_parser("report", help="Shareable report (md/json/html)")
    r.add_argument("target", nargs="?", help="owner/repo or GitHub URL")
    r.add_argument("--local", metavar="PATH")
    r.add_argument("--ai", action="store_true")
    r.add_argument("--format", choices=["md", "json", "html"], default="md")
    r.add_argument("-o", "--output", help="Write to this file instead of stdout")
    r.set_defaults(func=cmd_report)

    f = sub.add_parser("fix", help="Preview or open an approval-gated fix PR")
    f.add_argument("target", nargs="?", help="owner/repo or GitHub URL")
    f.add_argument("--local", metavar="PATH", help="Preview fixes for a local folder")
    f.add_argument("--dry-run", action="store_true", help="Print planned changes only")
    f.add_argument("--yes", action="store_true",
                   help="Approve: create the fix branch and open one PR (needs GITHUB_TOKEN)")
    f.add_argument("--owner-name", help="Name for the generated MIT LICENSE copyright")
    f.add_argument("--show-content", action="store_true", help="Print generated file contents")
    f.set_defaults(func=cmd_fix)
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
    except (ValueError, GitHubError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
