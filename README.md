# RepoDoctor

[![Tests](https://github.com/MOULAYID/repodoctor/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/MOULAYID/repodoctor/actions/workflows/tests.yml?query=branch%3Amain)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-blue.svg)](https://www.python.org/)

**Your repo, maintained while you sleep.**

RepoDoctor audits a small or solo GitHub repo in one pass, scores its health
0–100, and prepares **approval-gated fix pull requests** you just review and
merge. Audits tell you what's wrong; RepoDoctor also writes the fix — and
nothing happens without your explicit approval.

Website / demo: https://moulayid.github.io/repodoctor/

## Quickstart

No dependencies. Python 3.11+ standard library only.

```bash
git clone https://github.com/MOULAYID/repodoctor
cd repodoctor
python -m repodoctor check MOULAYID/foundercrew
```

That audits a public repo through the GitHub API (no token needed; set
`GITHUB_TOKEN` for higher rate limits or private repos). Audit a local folder
instead:

```bash
python -m repodoctor check --local .
```

Preview the safe fixes RepoDoctor would make — this changes nothing:

```bash
python -m repodoctor fix MOULAYID/foundercrew --dry-run
```

## Example output

Real output against a real repo (trimmed):

```text
RepoDoctor report for MOULAYID/foundercrew
Health score: 93/100 (grade A)

[PASS] README exists: README.md present (17000 chars).
[PASS] CI workflow: 1 workflow(s): .github/workflows/tests.yml
[PASS] Actions pinned (not @main/@master): No @main/@master action refs.
[WARN] Dependabot config: No dependabot.yml.
       fix: Add dependabot.yml for dependency + action updates.
[WARN] SECURITY.md: No SECURITY.md.
       fix: Add SECURITY.md with a private reporting path.
[WARN] Issue templates: No issue templates.
[WARN] Releases: No releases published.

0 fail, 4 warn. Run 'repodoctor fix <owner/repo> --dry-run' to preview safe fixes.
```

## What it checks

| Area | Checks |
|---|---|
| README | exists, substance, install + usage sections, badges, screenshot/demo link |
| Trust | LICENSE, SECURITY.md, CONTRIBUTING, issue templates |
| CI & supply chain | workflow exists, actions pinned (not `@main`), workflow `permissions:` block, dependabot |
| Repo setup | description, topics, website, branch protection, `.gitignore`, tests present |
| Maintenance | stale issues (>90d), aging PRs (>30d), releases, last-commit recency |

Each check is pass / warn / fail with evidence and a fix hint. The score is
weighted; checks that can't be read (e.g. branch protection without admin
access, API-only checks in local mode) are marked unknown and excluded —
never guessed.

## Fix pull requests (approval-gated)

```bash
python -m repodoctor fix owner/repo --dry-run   # preview, changes nothing
GITHUB_TOKEN=... python -m repodoctor fix owner/repo --yes
```

For safe mechanical fixes, RepoDoctor generates exact file contents:
`LICENSE` (MIT), `SECURITY.md`, `CONTRIBUTING.md`, `.github/dependabot.yml`,
issue templates, language-aware `.gitignore`, a README badge row, and
least-privilege `permissions:` blocks for workflows.

With `--yes` and your token it creates branch `repodoctor/fixes-<date>`,
commits those files, and opens **one** PR explaining what and why per file,
with the score before/after estimate.

Safety model, by design:

- **Dry-run first.** Nothing is written until you pass `--yes`.
- **Never pushes to the default branch. Never merges. Never closes issues.**
- Your token, your repo, your review. Edit or drop any file in the PR.
- No token, no write: unauthenticated use is read-only audit.

## Reports

```bash
python -m repodoctor report owner/repo --format md -o health.md
python -m repodoctor report owner/repo --format html -o health.html
python -m repodoctor check owner/repo --format json
```

## Optional AI suggestions

With any OpenAI-compatible key (OpenAI, Gemini, Ollama, …), `--ai` adds
LLM-written README improvements and an issue-triage summary:

```bash
REPODOCTOR_API_KEY=... python -m repodoctor check owner/repo --ai
# optional: REPODOCTOR_BASE_URL, REPODOCTOR_MODEL
```

Without a key everything else works fully. RepoDoctor never fakes AI output.

## Run it weekly (GitHub Action)

Copy [`examples/weekly-health.yml`](examples/weekly-health.yml) into your repo
as `.github/workflows/repodoctor.yml`: it audits your repo every Monday and
puts the report in the workflow summary (optionally as a tracking issue). It
only reads; fix PRs are still opened by you, locally, with `--yes`.

## How it compares

| | RepoDoctor | OpenSSF Scorecard | Renovate | Apache Magpie |
|---|---|---|---|---|
| Audience | solo / small repos | security teams | any repo | Apache projects |
| Audits health | yes | security only | no | process |
| **Opens fix PRs** | **yes, approval-gated** | no | dependency PRs only | drafts, human posts |
| Setup | one command, zero deps | Action + config | app + config | skills + process |

Honest limits: RepoDoctor's fixes are mechanical (files and config), not code
changes. It does not review your code, run your tests, or replace Scorecard's
deep security analysis. Branch protection and private repos need a token with
the right access.

## FAQ

**Does it need a token?** No for public-repo audits. `GITHUB_TOKEN` raises
rate limits and is required only to open a fix PR.

**Will it spam my repo?** No. Audits are read-only; fixes need `--yes`, land on
one branch, and arrive as one reviewable PR.

**Windows?** Yes — output is ASCII-safe and CI runs Windows + Ubuntu on
Python 3.11 and 3.14.

**Why not just a checklist?** Because the checklist is the easy part. The
annoying part is writing the six boilerplate files correctly. RepoDoctor
writes them; you approve them.

## Development

```bash
python -m unittest discover -s tests
python -m repodoctor check --local .
```

MIT © Moulay. Contributions welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).
