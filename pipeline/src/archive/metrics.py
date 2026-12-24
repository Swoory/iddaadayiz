"""Walk-forward out-of-sample backtest evaluator over active-season 2026-27 cached matches."""

from __future__ import annotations

import math
from typing import Any

from src.features.context import ContextAdjustment
from src.features.derby import DerbyEngine
from src.features.h2h import compute_h2h
from src.features.last5 import build_last5_aggregate
from src.models.dixon_coles import build_dixon_coles_matrix, compute_expected_goals
from src.ratings.elo import RatingEngine
from src.verify.schemas import CachedMatch


def run_walk_forward_backtest(
    matches: list[CachedMatch],
    derby_engine: DerbyEngine,
    *,
    league_keys: set[str] | None = None,
    max_eval_matches: int = 250,
) -> dict[str, Any]:
    """Strict chronological walk-forward evaluation (zero future leakage)."""
    finished = [
        m
        for m in matches
        if m.status == "FINISHED"
        and m.is_official
        and not m.is_awarded
        and not m.is_abandoned
        and m.ft_home is not None
        and m.ft_away is not None
    ]
    finished.sort(key=lambda m: (m.kickoff_utc, m.match_id))

    if league_keys:
        targets = [m for m in finished if m.league_key in league_keys]
    else:
        targets = finished

    # Evaluate the most recent chronological slice where teams have >= 3 prior matches
    eval_slice = targets[-max_eval_matches:] if len(targets) > max_eval_matches else targets
    # Group by matchday date to refit chronological rating engine strictly before each matchday
    by_day: dict[str, list[CachedMatch]] = {}
    for m in eval_slice:
        by_day.setdefault(m.kickoff_utc.strftime("%Y-%m-%d"), []).append(m)

    ms_brier_sum = 0.0
    ms_ll_sum = 0.0
    ms_hits = 0
    ou25_brier_sum = 0.0
    ou25_hits = 0
    btts_brier_sum = 0.0
    btts_hits = 0
    evaluated = 0

    for day_str in sorted(by_day.keys()):
        day_matches = by_day[day_str]
        as_of = min(m.kickoff_utc for m in day_matches)
        eng = RatingEngine()
        eng.fit_chronological(finished, as_of_utc=as_of)

        for m in day_matches:
            hl5 = build_last5_aggregate(m.home_team_id, finished, as_of_utc=m.kickoff_utc, rating_engine=eng)
            al5 = build_last5_aggregate(m.away_team_id, finished, as_of_utc=m.kickoff_utc, rating_engine=eng)
            if hl5.match_count < 3 or al5.match_count < 3:
                continue

            hl5_v = None if m.is_neutral_venue else build_last5_aggregate(
                m.home_team_id, finished, as_of_utc=m.kickoff_utc, rating_engine=eng, venue_filter="HOME"
            )
            al5_v = None if m.is_neutral_venue else build_last5_aggregate(
                m.away_team_id, finished, as_of_utc=m.kickoff_utc, rating_engine=eng, venue_filter="AWAY"
            )
            h2h = compute_h2h(m.home_team_id, m.away_team_id, finished, as_of_utc=m.kickoff_utc)
            derby = derby_engine.detect(home_names=[m.home_team_name], away_names=[m.away_team_name], h2h_matches=h2h.matches)
            from src.features.rest import compute_rest

            hr = compute_rest(m.home_team_id, finished, as_of_utc=m.kickoff_utc)
            ar = compute_rest(m.away_team_id, finished, as_of_utc=m.kickoff_utc)

            lam_h, lam_a, sh_h, sh_a = compute_expected_goals(
                home_rating=eng.get_team_rating(m.home_team_id, m.league_key),
                away_rating=eng.get_team_rating(m.away_team_id, m.league_key),
                league_key=m.league_key,
                rating_engine=eng,
                is_neutral_venue=m.is_neutral_venue,
                home_last5_all=hl5,
                away_last5_all=al5,
                home_last5_venue=hl5_v,
                away_last5_venue=al5_v,
                derby=derby,
                h2h=h2h,
                home_rest=hr,
                away_rest=ar,
                context=ContextAdjustment(),
            )
            gm = build_dixon_coles_matrix(lam_h, lam_a, first_half_share_home=sh_h, first_half_share_away=sh_a)
            p_ft = gm.p_ft
            import numpy as np

            hi, ai = np.meshgrid(np.arange(11), np.arange(11), indexing="ij")
            p1 = float(p_ft[hi > ai].sum())
            px = float(p_ft[hi == ai].sum())
            p2 = float(p_ft[hi < ai].sum())
            p_over25 = float(p_ft[(hi + ai) > 2.5].sum())
            p_btts = float(p_ft[(hi >= 1) & (ai >= 1)].sum())

            gh, ga = int(m.ft_home or 0), int(m.ft_away or 0)
            y = [1.0 if gh > ga else 0.0, 1.0 if gh == ga else 0.0, 1.0 if gh < ga else 0.0]
            ps = [max(1e-6, p1), max(1e-6, px), max(1e-6, p2)]
            ms_brier_sum += sum((ps[i] - y[i]) ** 2 for i in range(3))
            ms_ll_sum += -sum(y[i] * math.log(ps[i]) for i in range(3))
            if ps.index(max(ps)) == y.index(1.0):
                ms_hits += 1

            y_o25 = 1.0 if (gh + ga) > 2 else 0.0
            ou25_brier_sum += (p_over25 - y_o25) ** 2
            if (p_over25 >= 0.5) == (y_o25 == 1.0):
                ou25_hits += 1

            y_btts = 1.0 if (gh >= 1 and ga >= 1) else 0.0
            btts_brier_sum += (p_btts - y_btts) ** 2
            if (p_btts >= 0.5) == (y_btts == 1.0):
                btts_hits += 1

            evaluated += 1

    if evaluated == 0:
        return {"evaluated": 0}

    return {
        "evaluated": evaluated,
        "ms_1x2_hit_rate": round(ms_hits / evaluated, 4),
        "ms_1x2_brier": round(ms_brier_sum / evaluated, 4),
        "ms_1x2_logloss": round(ms_ll_sum / evaluated, 4),
        "ou_2_5_hit_rate": round(ou25_hits / evaluated, 4),
        "ou_2_5_brier": round(ou25_brier_sum / evaluated, 4),
        "btts_hit_rate": round(btts_hits / evaluated, 4),
        "btts_brier": round(btts_brier_sum / evaluated, 4),
    }
