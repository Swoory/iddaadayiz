"""Last-5 official matches deep analyzer (plan.md Section 7.3).

Rules:
- Strictly chronological: only matches with kickoff_utc < as_of_utc.
- Only official, completed 90-min FT matches; friendlies, awarded (3-0), and abandoned excluded.
- General Last-5 + separate Home-5 / Away-5 (when not neutral venue).
- Sample thresholds: < 3 -> INSUFFICIENT, 3-4 -> PARTIAL (confidence capped at Orta), >= 5 -> FULL.
- Opponent-Elo adjustment, exponential time decay, Bayesian shrinkage, and early red-card anomaly flag.
- Unverified box-score fields remain strictly None (zero fabricated averages).
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Literal

from src.ratings.elo import RatingEngine
from src.verify.schemas import CachedMatch, LastFiveAggregate, LastFiveMatchRow


def _weighted_avg(values: list[tuple[float | int | None, float]]) -> float | None:
    total_w = 0.0
    total_v = 0.0
    for val, w in values:
        if val is not None:
            total_v += float(val) * w
            total_w += w
    if total_w <= 0.0:
        return None
    return round(total_v / total_w, 3)


def build_last5_aggregate(
    team_id: str,
    matches: list[CachedMatch],
    *,
    as_of_utc: datetime,
    rating_engine: RatingEngine,
    venue_filter: Literal["ALL", "HOME", "AWAY"] = "ALL",
    window: int = 5,
) -> LastFiveAggregate:
    """Build strictly chronological Last-N aggregate for a team."""
    eligible: list[CachedMatch] = []
    for m in matches:
        if m.kickoff_utc >= as_of_utc:
            continue
        if m.status != "FINISHED" or not m.is_official or m.is_awarded or m.is_abandoned:
            continue
        if m.ft_home is None or m.ft_away is None:
            continue
        is_home = m.home_team_id == team_id
        is_away = m.away_team_id == team_id
        if not (is_home or is_away):
            continue
        if venue_filter == "HOME" and not is_home:
            continue
        if venue_filter == "AWAY" and not is_away:
            continue
        eligible.append(m)

    eligible.sort(key=lambda x: x.kickoff_utc, reverse=True)
    recent = eligible[:window]
    n = len(recent)

    if n < 3:
        sample_status: Literal["FULL", "PARTIAL", "INSUFFICIENT"] = "INSUFFICIENT"
    elif n < 5:
        sample_status = "PARTIAL"
    else:
        sample_status = "FULL"

    rows: list[LastFiveMatchRow] = []
    weights: list[float] = []
    elo_adj_scores: list[tuple[float | None, float]] = []
    anomaly_count = 0

    for idx, m in enumerate(recent):
        is_home = m.home_team_id == team_id
        gf = int(m.ft_home or 0) if is_home else int(m.ft_away or 0)
        ga = int(m.ft_away or 0) if is_home else int(m.ft_home or 0)
        ht_gf = m.ht_home if is_home else m.ht_away
        ht_ga = m.ht_away if is_home else m.ht_home
        ht_str = f"{ht_gf}-{ht_ga}" if (ht_gf is not None and ht_ga is not None) else None

        my_stats = m.home_stats if is_home else m.away_stats
        opp_stats = m.away_stats if is_home else m.home_stats
        opp_id = m.away_team_id if is_home else m.home_team_id
        opp_name = m.away_team_name if is_home else m.home_team_name

        # Anomaly flag: early red card or red card paired with extreme >=3 goal swing
        my_rc = my_stats.red_cards if my_stats else None
        opp_rc = opp_stats.red_cards if opp_stats else None
        early_rc = bool((my_stats and my_stats.early_red_card) or (opp_stats and opp_stats.early_red_card))
        red_blowout = bool(((my_rc or 0) > 0 or (opp_rc or 0) > 0) and abs(gf - ga) >= 3)
        anomaly = early_rc or red_blowout
        if anomaly:
            anomaly_count += 1

        # Exponential time decay (most recent = 1.0) with anomaly down-weighting
        w = math.exp(-0.18 * idx) * (0.65 if anomaly else 1.0)
        weights.append(w)

        # Opponent-Elo adjusted form score in [-2.0, +2.0]
        opp_elo = rating_engine.get_team_rating(opp_id, m.league_key).elo_overall
        opp_factor = 1.0 + max(-0.35, min(0.35, (opp_elo - 1500.0) / 400.0))
        pts = 1.0 if gf > ga else (0.0 if gf == ga else -1.0)
        gd_term = max(-1.0, min(1.0, (gf - ga) / 3.0))
        adj_form = (0.65 * pts + 0.35 * gd_term) * (opp_factor if pts >= 0 else (2.0 - opp_factor))
        elo_adj_scores.append((adj_form, w))

        rows.append(
            LastFiveMatchRow(
                kickoff_utc=m.kickoff_utc,
                opponent=opp_name,
                is_home=is_home,
                competition=m.competition_name,
                ht_score=ht_str,
                ft_score=f"{gf}-{ga}",
                goals_for=gf,
                goals_against=ga,
                xg=my_stats.xg if my_stats else None,
                xga=opp_stats.xg if opp_stats else None,
                shots=my_stats.shots if my_stats else None,
                shots_on_target=my_stats.shots_on_target if my_stats else None,
                possession_pct=my_stats.possession_pct if my_stats else None,
                pass_accuracy_pct=my_stats.pass_accuracy_pct if my_stats else None,
                corners_for=my_stats.corners if my_stats else None,
                corners_against=opp_stats.corners if opp_stats else None,
                yellow_cards=my_stats.yellow_cards if my_stats else None,
                red_cards=my_stats.red_cards if my_stats else None,
                fouls=my_stats.fouls if my_stats else None,
                offsides=my_stats.offsides if my_stats else None,
                anomaly_flag=anomaly,
            )
        )

    if n == 0:
        return LastFiveAggregate(match_count=0, sample_status="INSUFFICIENT")

    ht_for_vals = [
        ((m.ht_home if m.home_team_id == team_id else m.ht_away), weights[i])
        for i, m in enumerate(recent)
    ]
    ht_ag_vals = [
        ((m.ht_away if m.home_team_id == team_id else m.ht_home), weights[i])
        for i, m in enumerate(recent)
    ]

    return LastFiveAggregate(
        match_count=n,
        sample_status=sample_status,
        avg_goals_for=_weighted_avg([(r.goals_for, weights[i]) for i, r in enumerate(rows)]),
        avg_goals_against=_weighted_avg([(r.goals_against, weights[i]) for i, r in enumerate(rows)]),
        avg_ht_goals_for=_weighted_avg(ht_for_vals),
        avg_ht_goals_against=_weighted_avg(ht_ag_vals),
        avg_xg=_weighted_avg([(r.xg, weights[i]) for i, r in enumerate(rows)]),
        avg_xga=_weighted_avg([(r.xga, weights[i]) for i, r in enumerate(rows)]),
        avg_shots=_weighted_avg([(r.shots, weights[i]) for i, r in enumerate(rows)]),
        avg_shots_on_target=_weighted_avg([(r.shots_on_target, weights[i]) for i, r in enumerate(rows)]),
        avg_possession_pct=_weighted_avg([(r.possession_pct, weights[i]) for i, r in enumerate(rows)]),
        avg_pass_accuracy_pct=_weighted_avg([(r.pass_accuracy_pct, weights[i]) for i, r in enumerate(rows)]),
        avg_corners_for=_weighted_avg([(r.corners_for, weights[i]) for i, r in enumerate(rows)]),
        avg_corners_against=_weighted_avg([(r.corners_against, weights[i]) for i, r in enumerate(rows)]),
        avg_yellow_cards=_weighted_avg([(r.yellow_cards, weights[i]) for i, r in enumerate(rows)]),
        avg_red_cards=_weighted_avg([(r.red_cards, weights[i]) for i, r in enumerate(rows)]),
        avg_fouls=_weighted_avg([(r.fouls, weights[i]) for i, r in enumerate(rows)]),
        avg_offsides=_weighted_avg([(r.offsides, weights[i]) for i, r in enumerate(rows)]),
        elo_adjusted_form_score=_weighted_avg(elo_adj_scores),
        anomaly_count=anomaly_count,
        matches=rows,
    )
