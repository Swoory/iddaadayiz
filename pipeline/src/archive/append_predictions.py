"""Append-only pre-kickoff prediction archive (`data/archive/predictions_YYYY-MM.jsonl`).

Never modifies or overwrites predictions after kickoff.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.verify.schemas import MatchPredictionRecord


def append_pre_kickoff_predictions(
    archive_dir: Path,
    matches: list[MatchPredictionRecord],
    *,
    now_utc: datetime | None = None,
) -> int:
    """Append newly predicted pre-kickoff core markets into monthly JSONL archive."""
    ref_now = now_utc or datetime.now(timezone.utc)
    archive_dir.mkdir(parents=True, exist_ok=True)
    month_file = archive_dir / f"predictions_{ref_now.strftime('%Y-%m')}.jsonl"

    # Load existing IDs across ALL monthly archive files to prevent cross-month duplicate archiving
    existing_ids: set[str] = set()
    for pfile in sorted(archive_dir.glob("predictions_*.jsonl")):
        for line in pfile.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
                existing_ids.add(str(rec.get("id")))
            except Exception:
                continue

    added = 0
    with month_file.open("a", encoding="utf-8") as fh:
        for m in matches:
            if m.status not in ("READY", "PARTIAL"):
                continue
            if m.kickoff_utc <= ref_now:
                continue  # NEVER archive post-kickoff
            if m.id in existing_ids:
                continue
            core_markets = [mk for mk in m.markets if mk.status == "PREDICTED" and mk.is_core_market]
            if not core_markets:
                continue

            entry: dict[str, Any] = {
                "id": m.id,
                "iddaa_event_id": m.iddaa_event_id,
                "archived_at_utc": ref_now.isoformat(),
                "kickoff_utc": m.kickoff_utc.isoformat(),
                "league_key": m.league_key,
                "home_canonical_id": m.home_canonical_id,
                "away_canonical_id": m.away_canonical_id,
                "home_team": m.home_team,
                "away_team": m.away_team,
                "tier": m.tier,
                "core_markets": [
                    {
                        "market_key": mk.market_key,
                        "market_name": mk.market_name,
                        "line": mk.line,
                        "primary_pick": mk.primary_pick,
                        "primary_prob": mk.primary_prob,
                        "odds_iddaa": mk.odds_iddaa,
                        "outcomes": [
                            {
                                "name": o.name,
                                "p_model": o.p_model,
                                "odds_iddaa": o.odds_iddaa,
                            }
                            for o in mk.outcomes
                        ],
                    }
                    for mk in core_markets
                ],
            }
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
            existing_ids.add(m.id)
            added += 1
    return added
