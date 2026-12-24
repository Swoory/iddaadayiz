"""Audit logging, unmatched/unmapped quarantine writers, and 30-day retention cleanup."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


def prune_old_audit_logs(audit_dir: Path, retention_days: int = 30, now_utc: datetime | None = None) -> list[str]:
    """Delete run_*.json audit files older than retention_days."""
    if not audit_dir.exists():
        return []
    now = now_utc or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=retention_days)
    removed: list[str] = []
    for path in sorted(audit_dir.glob("run_*.json")):
        stem = path.stem  # run_YYYYMMDD_HHMMSSZ
        ts: datetime | None = None
        parts = stem.split("_")
        if len(parts) >= 3:
            raw_ts = f"{parts[1]}_{parts[2]}"
            try:
                ts = datetime.strptime(raw_ts, "%Y%m%d_%H%M%SZ").replace(tzinfo=timezone.utc)
            except ValueError:
                ts = None
        if ts is None:
            ts = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
        if ts < cutoff:
            path.unlink(missing_ok=True)
            removed.append(path.name)
    return removed


def write_audit_artifacts(
    audit_dir: Path,
    *,
    run_summary: dict[str, Any],
    unmatched: list[dict[str, Any]],
    unmapped_markets: list[dict[str, Any]],
    now_utc: datetime | None = None,
) -> Path:
    now = now_utc or datetime.now(timezone.utc)
    audit_dir.mkdir(parents=True, exist_ok=True)

    (audit_dir / "unmatched.json").write_text(
        json.dumps(
            {"updated_at_utc": now.isoformat(), "count": len(unmatched), "items": unmatched},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (audit_dir / "unmapped_markets.json").write_text(
        json.dumps(
            {
                "updated_at_utc": now.isoformat(),
                "count": len(unmapped_markets),
                "items": unmapped_markets,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    run_file = audit_dir / f"run_{now.strftime('%Y%m%d_%H%M%SZ')}.json"
    run_file.write_text(json.dumps(run_summary, ensure_ascii=False, indent=2), encoding="utf-8")
    prune_old_audit_logs(audit_dir, retention_days=30, now_utc=now)
    return run_file
