"""Head-to-head (H2H) feature extraction with measured low shrinkage weight."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from src.verify.schemas import CachedMatch


@dataclass
class H2HSummary:
    match_count: int = 0
    home_wins: int = 0
    draws: int = 0
    away_wins: int = 0
    avg_total_goals: float | None = None
    goal_diff_signal: float = 0.0  # bounded micro-adjustment in [-0.10, +0.10]
    matches: list[CachedMatch] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.matches is None:
            self.matches = []


def compute_h2h(
    home_team_id: str,
    away_team_id: str,
    matches: list[CachedMatch],
    *,
    as_of_utc: datetime,
    max_matches: int = 6,
) -> H2HSummary:
    h2h = [
        m
        for m in matches
        if m.kickoff_utc < as_of_utc
        and m.status == "FINISHED"
        and m.is_official
        and not m.is_awarded
        and not m.is_abandoned
        and m.ft_home is not None
        and m.ft_away is not None
        and {m.home_team_id, m.away_team_id} == {home_team_id, away_team_id}
    ]
    h2h.sort(key=lambda x: x.kickoff_utc, reverse=True)
    h2h = h2h[:max_matches]

    if not h2h:
        return H2HSummary(matches=[])

    hw = dr = aw = 0
    total_goals = 0
    gd_sum = 0
    for m in h2h:
        gh = int(m.ft_home or 0)
        ga = int(m.ft_away or 0)
        total_goals += gh + ga
        if m.home_team_id == home_team_id:
            diff = gh - ga
        else:
            diff = ga - gh
        gd_sum += diff
        if diff > 0:
            hw += 1
        elif diff == 0:
            dr += 1
        else:
            aw += 1

    # Measured low shrinkage weight: shrinks toward 0 with 8 pseudo-matches, capped to ±0.08
    shrunk_gd = gd_sum / (len(h2h) + 8.0)
    signal = max(-0.08, min(0.08, shrunk_gd * 0.08))

    return H2HSummary(
        match_count=len(h2h),
        home_wins=hw,
        draws=dr,
        away_wins=aw,
        avg_total_goals=round(total_goals / len(h2h), 2),
        goal_diff_signal=round(signal, 4),
        matches=h2h,
    )
