"""Optional AI layer (OpenAI-compatible). Off unless REPODOCTOR_API_KEY is set.

Env: REPODOCTOR_API_KEY, REPODOCTOR_BASE_URL (default https://api.openai.com/v1),
REPODOCTOR_MODEL (default gpt-4o-mini). Works with OpenAI, Gemini's
OpenAI-compatible endpoint, Ollama, etc. Without a key, RepoDoctor is fully
functional and never fakes AI output.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request


def ai_configured():
    return bool(os.environ.get("REPODOCTOR_API_KEY"))


def ai_suggestions(owner, repo, checks, readme, issues):
    key = os.environ.get("REPODOCTOR_API_KEY")
    if not key:
        return None
    base = os.environ.get("REPODOCTOR_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.environ.get("REPODOCTOR_MODEL", "gpt-4o-mini")
    problems = [f"- {c['title']}: {c['evidence']}" for c in checks
                if c["status"] in ("warn", "fail")]
    issue_titles = [f"- #{i.get('number')}: {i.get('title')}" for i in (issues or [])[:20]]
    prompt = (
        f"You are RepoDoctor, advising the maintainer of {owner}/{repo}.\n"
        "Health problems found:\n" + ("\n".join(problems) or "- none") + "\n\n"
        "README (first 4000 chars):\n" + (readme or "(no README)")[:4000] + "\n\n"
        "Open issues:\n" + ("\n".join(issue_titles) or "- none") + "\n\n"
        "Give: (1) the 3 highest-impact README improvements, concrete; "
        "(2) an issue-triage summary grouping duplicates/stale/quick wins; "
        "(3) one sentence on the repo's biggest adoption blocker. Be specific, no fluff."
    )
    payload = {"model": model,
               "messages": [{"role": "user", "content": prompt}], "temperature": 0.3}
    req = urllib.request.Request(
        f"{base}/chat/completions", data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read())
    except (urllib.error.URLError, ValueError) as exc:
        raise RuntimeError(f"AI request failed: {exc}") from exc
    return data["choices"][0]["message"]["content"].strip()
