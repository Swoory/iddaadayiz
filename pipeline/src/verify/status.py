"""Atomic reader/writer for data/public/status.json."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from src.verify.schemas import PublicStatus


def read_status(status_path: Path) -> PublicStatus | None:
    if not status_path.exists():
        return None
    raw = json.loads(status_path.read_text(encoding="utf-8"))
    return PublicStatus.model_validate(raw)


def write_status(
    status_path: Path,
    *,
    ok: bool,
    reason: str | None = None,
    valid_snapshot_at: datetime | None = None,
    attempt_at: datetime | None = None,
) -> PublicStatus:
    now = attempt_at or datetime.now(timezone.utc)
    prev = read_status(status_path)
    if ok:
        last_valid = valid_snapshot_at or now
        payload = PublicStatus(
            last_attempt_at=now,
            status="ok",
            reason=None,
            last_valid_snapshot_at=last_valid,
        )
    else:
        payload = PublicStatus(
            last_attempt_at=now,
            status="failed",
            reason=reason or "Bilinmeyen doğrulama hatası",
            last_valid_snapshot_at=prev.last_valid_snapshot_at if prev else valid_snapshot_at,
        )

    status_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = status_path.with_suffix(".json.tmp")
    tmp.write_text(payload.model_dump_json(indent=2), encoding="utf-8")
    tmp.replace(status_path)
    return payload
