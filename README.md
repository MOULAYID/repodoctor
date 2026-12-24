# RepoDoctor

[![Tests](https://github.com/MOULAYID/repodoctor/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/MOULAYID/repodoctor/actions/workflows/tests.yml?query=branch%3Amain)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://github.com/MOULAYID/repodoctor/blob/main/LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-blue.svg)](https://www.python.org/)

**Your repo, maintained while you sleep.**

RepoDoctor audits a small or solo GitHub repo in one pass, scores its health
0–100, and prepares **approval-gated fix pull requests** you just review and
merge. Audits tell you what's wrong; RepoDoctor also writes the fix — and
nothing happens without your explicit approval.

Website / demo: https://moulayid.github.io/repodoctor/

## Quickstart

No runtime dependencies. Python 3.11+ standard library only.

```bash
git clone https://github.com/MOULAYID/repodoctor
cd repodoctor
python -m repodoctor check MOULAYID/foundercrew
```

The examples below use `owner/repo` as a placeholder. The bare `repodoctor` command requires installing the package.

Public audits use GitHub's anonymous quota by default. Each audit makes several
API requests, so repeated checks, previews, and exports can exhaust that quota.
Set `GITHUB_TOKEN` for higher limits or private repos. Audit a local folder instead:

```bash
python -m repodoctor check --local .
```

Preview the safe fixes RepoDoctor would make — this changes nothing:

```bash
python -m repodoctor fix MOULAYID/foundercrew --dry-run
```

## Example output

Example from the anonymous v0.2.0 Windows smoke test (trimmed). The score depends on the repository and API access.

```text
RepoDoctor report for MOULAYID/foundercrew
Health score: 95/100 (grade A)
Audit coverage: 22/23 checks evaluated (1 unknown).
  Unknown - Branch protection: Could not read protection (needs admin/token).

[PASS] README exists: README.md present (17558 chars).
[PASS] CI workflow: 1 workflow(s): .github/workflows/tests.yml
[PASS] Actions avoid @main/@master: No @main/@master action refs.
[WARN] Dependabot config: No dependabot.yml.
       fix: Add dependabot.yml for dependency + action updates.
[WARN] SECURITY.md: No SECURITY.md.
       fix: Add SECURITY.md with a private reporting path.
[WARN] Issue templates: No issue templates.
[PASS] Releases: At least one release published.

0 fail, 3 warn. Run 'repodoctor fix <owner/repo> --dry-run' to preview safe fixes.
```

## What it checks

| Area | Checks |
|---|---|
| README | exists, substance, install + usage sections, badges, screenshot/demo link |
| Trust | LICENSE, SECURITY.md, CONTRIBUTING, issue templates |
| CI & supply chain | workflow exists, actions checked for `@main`/`@master`, workflow `permissions:` block, dependabot |
| Repo setup | description, topics, website, branch protection, `.gitignore`, tests present |
| Maintenance | stale issues (>90d), aging PRs (>30d), releases, last-commit recency |

Checks show evidence and include a fix hint where applicable. Audit coverage
counts the checks evaluated as pass, warn, or fail out of all checks listed for
the audit. Each unknown check appears with its reason and is excluded from the
weighted score. Coverage can differ between a local, anonymous, or authenticated
audit, so read it alongside the score.

Markdown and HTML reports show the same coverage summary. JSON includes a
`coverage` object with `evaluated`, `total`, `unknown_count`, and an `unknown`
list. Each unknown entry has an `id`, `title`, and `reason`.

## Fix pull requests (approval-gated)

```bash
python -m repodoctor fix owner/repo --dry-run   # preview unified diffs, changes nothing
python -m repodoctor fix owner/repo --dry-run --show-content
python -m repodoctor fix owner/repo --yes       # requires GITHUB_TOKEN in the environment
```

For safe mechanical fixes, RepoDoctor generates exact file contents:
`LICENSE` (MIT), `SECURITY.md`, `CONTRIBUTING.md`, `.github/dependabot.yml`,
issue templates, language-aware `.gitignore`, a README badge row, and
least-privilege `permissions:` blocks for workflows.

With `--yes` and your token it creates branch `repodoctor/fixes-<date>-<id>`,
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

## Save one audit and reuse it offline

Run these commands from the clone in Windows PowerShell or a POSIX shell:

```powershell
python -m repodoctor check MOULAYID/foundercrew --save-audit audit.json
python -m repodoctor fix --from-audit audit.json --dry-run
python -m repodoctor report --from-audit audit.json --format md -o health.md
python -m repodoctor report --from-audit audit.json --format json -o health.json
python -m repodoctor report --from-audit audit.json --format html -o health.html
```

Only the first command calls GitHub. The timestamped audit records the score,
checks, and proposed fixes from that run. Each export uses those same results.
Dry-run shows the full unified diff for each proposed file. Saved audits can
include planned file contents and original text for updated files, so handle
them as you would the audited repository. To open a fix PR, run `fix --yes`
against the live repository for a fresh audit.

## Compare two saved audits

Run a fresh check when you want an updated snapshot. Compare it with an earlier
audit of the same repository, including saved audits from v0.2:

```powershell
python -m repodoctor check MOULAYID/foundercrew --save-audit current.json
python -m repodoctor compare audit.json current.json
python -m repodoctor compare audit.json current.json --format json
```

Comparison is offline and shows both capture times, scores, and coverage.
Checks are matched by ID. A change toward failure is a regression. A change
toward passing is a recovery. Newly unknown and newly evaluated checks appear
in their own groups with the evidence from both audits. Added and removed
checks appear separately, because the two audits may have different check
lists. Compare snapshots collected with similar access when interpreting a
score change.

## Install from a package

To install from this checkout, run `python -m pip install .`. The installed
command is `repodoctor`. Once v0.3.0 is published to PyPI, run
`pipx install repodoctor==0.3.0` for an isolated install, or
`python -m pip install repodoctor==0.3.0` in a virtual environment.

Maintainers can build and validate the wheel and source distribution in a
build environment:

```powershell
python -m pip install build twine
python -m build
python -m twine check --strict dist/*
```

## Optional AI suggestions

With any OpenAI-compatible key (OpenAI, Gemini, Ollama, …), `--ai` adds
LLM-written README improvements and an issue-triage summary:

```bash
python -m repodoctor check owner/repo --ai     # requires REPODOCTOR_API_KEY in the environment
# optional: REPODOCTOR_BASE_URL, REPODOCTOR_MODEL
```

Without a key everything else works fully. RepoDoctor never fakes AI output.

## Run it weekly (GitHub Action)

Copy [`examples/weekly-health.yml`](https://github.com/MOULAYID/repodoctor/blob/main/examples/weekly-health.yml) into your repo
as `.github/workflows/repodoctor.yml`: it audits your repo every Monday and
puts the report in the workflow summary (optionally as a tracking issue). It
reads by default; fix PRs are still opened by you, locally, with `--yes`.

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
rate limits and is required for private repos and fix PRs.

**Will it spam my repo?** No. Audits are read-only; fixes need `--yes`, land on
one branch, and arrive as one reviewable PR.

**Windows?** Yes — console output escapes characters unsupported by its encoding and CI runs Windows + Ubuntu on
Python 3.11 and 3.14.

**Why not just a checklist?** Because the checklist is the easy part. The
annoying part is writing the six boilerplate files correctly. RepoDoctor
writes them; you approve them.

## Development

```bash
python -m unittest discover -s tests
python -m repodoctor check --local .
```

MIT © Moulay. Contributions welcome — see [CONTRIBUTING.md](https://github.com/MOULAYID/repodoctor/blob/main/CONTRIBUTING.md).
