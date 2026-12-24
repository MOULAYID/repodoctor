"""Compare the recorded outcomes of two saved audits."""
from __future__ import annotations

from .report import audit_coverage

_STATUS_ORDER = {"fail": 0, "warn": 1, "pass": 2}
_CHANGE_LABELS = {
    "regressions": "Regressions",
    "recoveries": "Recoveries",
    "newly_unknown": "Newly unknown",
    "newly_evaluated": "Newly evaluated",
    "added": "Added checks",
    "removed": "Removed checks",
}


def compare_audits(before, after):
    old_repo = f"{before['owner']}/{before['repo']}"
    new_repo = f"{after['owner']}/{after['repo']}"
    if old_repo.casefold() != new_repo.casefold():
        raise ValueError(f"Compare audits for the same repository: {old_repo} and {new_repo}.")

    old_checks = {check["id"]: check for check in before["checks"]}
    new_checks = {check["id"]: check for check in after["checks"]}
    changes = {key: [] for key in _CHANGE_LABELS}
    for check_id in sorted(old_checks.keys() | new_checks.keys()):
        old = old_checks.get(check_id)
        new = new_checks.get(check_id)
        if old is None:
            category = "added"
        elif new is None:
            category = "removed"
        elif old["status"] == new["status"]:
            continue
        elif new["status"] == "unknown":
            category = "newly_unknown"
        elif old["status"] == "unknown":
            category = "newly_evaluated"
        elif _STATUS_ORDER[new["status"]] < _STATUS_ORDER[old["status"]]:
            category = "regressions"
        else:
            category = "recoveries"
        changes[category].append({"id": check_id, "before": old, "after": new})

    return {
        "repo": new_repo,
        "before": _summary(before),
        "after": _summary(after),
        "score_delta": after["score"] - before["score"],
        "changes": changes,
    }


def _summary(audit):
    return {"captured_at": audit["captured_at"], "score": audit["score"], "grade": audit["grade"],
            "coverage": audit_coverage(audit["checks"])}


def comparison_text(comparison):
    lines = [f"RepoDoctor audit comparison for {comparison['repo']}"]
    for label in ("before", "after"):
        audit = comparison[label]
        coverage = audit["coverage"]
        lines.append(f"{label.title()} ({audit['captured_at']}): "
                     f"{audit['score']}/100 (grade {audit['grade']}), "
                     f"{coverage['evaluated']}/{coverage['total']} checks evaluated "
                     f"({coverage['unknown_count']} unknown).")
    lines.append(f"Score change: {comparison['score_delta']:+d} points.")
    changes = comparison["changes"]
    if any(changes[key] for key in ("newly_unknown", "newly_evaluated", "added", "removed")):
        lines.append("Audit coverage changed. Review which checks were evaluated in each audit.")
    if not any(changes.values()):
        lines.append("No check status changes.")
    for key, label in _CHANGE_LABELS.items():
        if not changes[key]:
            continue
        lines.extend(("", f"{label} ({len(changes[key])})"))
        for change in changes[key]:
            old, new = change["before"], change["after"]
            lines.append(f"  {(new or old)['title']} [{change['id']}]")
            for side, check in (("Before", old), ("After", new)):
                detail = f"{check['status']} - {check['evidence']}" if check else "not listed"
                lines.append(f"    {side}: {detail}")
    return "\n".join(lines)
