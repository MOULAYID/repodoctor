"""Versioned audit files for reproducible offline reports and fix previews."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

_SCHEMA = 1
_CHECK_FIELDS = {"id": str, "title": str, "status": str, "evidence": str,
                 "fix": str, "weight": int}
_PLAN_FIELDS = dict.fromkeys(("path", "content", "reason", "check_id", "action", "original"), str)


def save_audit(path, data, checks, value, grade, ai_text, plan):
    output = Path(path)
    audit = {
        "schema_version": _SCHEMA,
        "captured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "owner": data["owner"],
        "repo": data["repo"],
        "checks": checks,
        "score": value,
        "grade": grade,
        "ai": ai_text,
        "plan": plan,
    }
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                                dir=output.parent, delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(audit, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        temporary.replace(output)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _has_fields(value, fields):
    return isinstance(value, dict) and all(type(value.get(k)) is t for k, t in fields.items())


def load_audit(path):
    try:
        audit = json.loads(Path(path).read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        raise ValueError(f"Could not read saved audit {path}: {exc}") from exc
    if not _has_fields(audit, {"schema_version": int}):
        raise ValueError(f"Invalid saved audit: {path}")
    if audit["schema_version"] != _SCHEMA:
        raise ValueError(f"Unsupported saved audit schema {audit['schema_version']}: {path}")
    if (not _has_fields(audit, {"captured_at": str, "owner": str, "repo": str, "checks": list,
                               "score": int, "grade": str, "plan": list})
            or "ai" not in audit or not isinstance(audit["ai"], (str, type(None)))
            or not 0 <= audit["score"] <= 100
            or any(not _has_fields(check, _CHECK_FIELDS)
                   or check["status"] not in ("pass", "warn", "fail", "unknown")
                   or check["weight"] <= 0 for check in audit["checks"])
            or any(not _has_fields(item, _PLAN_FIELDS) or item["action"] not in ("create", "update")
                   for item in audit["plan"])):
        raise ValueError(f"Invalid saved audit: {path}")
    if len({check["id"] for check in audit["checks"]}) != len(audit["checks"]):
        raise ValueError(f"Duplicate check IDs in saved audit: {path}")
    return audit
