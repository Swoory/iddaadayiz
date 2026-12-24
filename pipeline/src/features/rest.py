"""Rest days and 14-day fixture congestion calculator (plan.md Section 7.5)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from src.verify.schemas import CachedMatch


@dataclass
class RestSummary:
    rest_days: float | None
    matches_last_14d: int
    fatigue_factor: float  # multiplicative goal/energy adjustment around 1.0


def compute_rest(
    team_id: str,
    matches: list[CachedMatch],
    *,
    as_of_utc: datetime,
) -> RestSummary:
    played = [
        m
        for m in matches
        if m.kickoff_utc < as_of_utc
        and m.status == "FINISHED"
        and m.is_official
        and (m.home_team_id == team_id or m.away_team_id == team_id)
    ]
    if not played:
        return RestSummary(rest_days=None, matches_last_14d=0, fatigue_factor=1.0)

    played.sort(key=lambda x: x.kickoff_utc, reverse=True)
    last_dt = played[0].kickoff_utc
    rest_days = round((as_of_utc - last_dt).total_seconds() / 86400.0, 1)

    cutoff_14d = as_of_utc - timedelta(days=14)
    recent_14d = sum(1 for m in played if m.kickoff_utc >= cutoff_14d)

    # Short turnaround (< 3.5 days) or heavy congestion (>= 4 matches in 14d) applies mild fatigue factor
    factor = 1.0
    if rest_days < 3.0:
        factor -= 0.04
    elif rest_days < 4.0:
        factor -= 0.02
    if recent_14d >= 4:
        factor -= 0.025

    return RestSummary(
        rest_days=rest_days,
        matches_last_14d=recent_14d,
        fatigue_factor=round(max(0.92, factor), 4),
    )
