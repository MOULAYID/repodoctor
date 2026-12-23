"""Load RepoData from GitHub REST API or a local folder."""
from __future__ import annotations

import json
import os
import re
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

API = "https://api.github.com"
_WANT_CONTENT = ("readme", "license", "licence", "contributing", "security.md")


class GitHubError(RuntimeError):
    pass


def _request(url, token=None, accept="application/vnd.github+json", method="GET", payload=None):
    headers = {"Accept": accept, "User-Agent": "repodoctor"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(payload).encode() if payload is not None else None
    if data:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = resp.read()
    except urllib.error.HTTPError as exc:
        with exc:
            detail = exc.read().decode("utf-8", "replace")
        if exc.code in (403, 429) and (
            exc.code == 429 or exc.headers.get("X-RateLimit-Remaining") == "0"
            or exc.headers.get("Retry-After") or "rate limit exceeded" in detail.lower()
        ):
            advice = ("Wait for the GitHub API quota to reset." if token else
                      "Wait for the GitHub API quota to reset or set GITHUB_TOKEN.")
            raise GitHubError(f"GitHub API rate limit reached. {advice}") from exc
        raise GitHubError(f"GitHub API {exc.code} for {url}: {detail[:300]}") from exc
    except urllib.error.URLError as exc:
        raise GitHubError(f"Network error reaching GitHub: {exc.reason}") from exc
    if "raw" in accept:
        return body.decode("utf-8", "replace")
    return json.loads(body) if body else {}


def parse_repo(text):
    text = text.strip().removesuffix(".git")
    for prefix in ("https://github.com/", "http://github.com/", "github.com/"):
        if text.startswith(prefix):
            text = text[len(prefix):]
    parts = text.rstrip("/").split("/")
    if (len(parts) != 2 or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*", parts[0])
            or not re.fullmatch(r"[A-Za-z0-9_.-]+", parts[1]) or parts[1] in (".", "..")):
        raise ValueError(f"Expected owner/repo, got: {text!r}")
    return parts[0], parts[1]


def load_github(owner, repo, token=None):
    token = token or os.environ.get("GITHUB_TOKEN") or None
    base = f"{API}/repos/{owner}/{repo}"
    meta = _request(base, token)
    branch = meta.get("default_branch") or "main"
    tree = _request(f"{base}/git/trees/{branch}?recursive=1", token)
    files = {item["path"] for item in tree.get("tree", []) if item.get("type") == "blob"}
    contents = {}
    for path in sorted(files):
        low = path.lower()
        if (any(k in low for k in _WANT_CONTENT) and "/" not in path) or \
                path.startswith(".github/workflows/"):
            try:
                contents[path] = _request(
                    f"{base}/contents/{path}?ref={branch}", token,
                    accept="application/vnd.github.raw+json")
            except GitHubError:
                pass
    issues = [i for i in _request(f"{base}/issues?state=open&per_page=100", token)
              if "pull_request" not in i]
    prs = _request(f"{base}/pulls?state=open&per_page=100", token)
    releases = _request(f"{base}/releases?per_page=1", token)
    commits = _request(f"{base}/commits?per_page=1", token)
    last_commit = None
    if commits:
        last_commit = (commits[0].get("commit", {}).get("committer", {}) or {}).get("date")
    protection = None
    try:
        _request(f"{base}/branches/{branch}/protection", token)
        protection = True
    except GitHubError as exc:
        protection = False if " 404" in str(exc) else None
    return {"meta": meta, "files": files, "contents": contents, "issues": issues,
            "prs": prs, "releases": len(releases), "last_commit": last_commit,
            "branch_protection": protection, "local": False,
            "owner": owner, "repo": repo, "default_branch": branch}


def load_local(path):
    root = Path(path).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"Not a directory: {path}")
    skip = {".git", "__pycache__", "node_modules", ".venv", "venv", "dist", "build"}
    files, contents = set(), {}
    for p in root.rglob("*"):
        if any(part in skip for part in p.parts):
            continue
        if p.is_file():
            rel = p.relative_to(root).as_posix()
            files.add(rel)
            low = rel.lower()
            if (any(k in low for k in _WANT_CONTENT) and "/" not in rel) or \
                    rel.startswith(".github/workflows/"):
                try:
                    contents[rel] = p.read_text(encoding="utf-8", errors="replace")[:200_000]
                except OSError:
                    pass
    last_commit = None
    try:
        out = subprocess.run(["git", "-C", str(root), "log", "-1", "--format=%cI"],
                             capture_output=True, text=True, timeout=10)
        if out.returncode == 0 and out.stdout.strip():
            last_commit = out.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        pass
    return {"meta": {}, "files": files, "contents": contents, "issues": [], "prs": [],
            "releases": None, "last_commit": last_commit, "branch_protection": None,
            "local": True, "owner": root.name, "repo": root.name, "default_branch": "main"}
