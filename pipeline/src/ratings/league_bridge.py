"""Dynamic inter-league strength bridge calibrated from UEFA & international cross-league matches."""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime

from src.verify.schemas import CachedMatch

# Neutral baseline Elo per league tier at matchday 0 before active-season UEFA updates
DEFAULT_LEAGUE_PRIOR: dict[str, float] = {
    "eng_premier_league": 1620.0,
    "esp_la_liga": 1605.0,
    "ita_serie_a": 1595.0,
    "ger_bundesliga": 1595.0,
    "fra_ligue_1": 1565.0,
    "por_primeira_liga": 1530.0,
    "ned_eredivisie": 1525.0,
    "tur_super_lig": 1515.0,
    "bel_pro_league": 1500.0,
    "sco_premiership": 1475.0,
    "eng_championship": 1495.0,
    "ger_2_bundesliga": 1465.0,
    "esp_la_liga_2": 1460.0,
    "ita_serie_b": 1455.0,
    "fra_ligue_2": 1445.0,
    "tur_1_lig": 1410.0,
    "eng_league_one": 1415.0,
    "eng_league_two": 1370.0,
    "eng_national_league": 1320.0,
    "ned_eerste_divisie": 1390.0,
    "sco_championship": 1380.0,
    "bra_serie_a": 1545.0,
    "arg_primera": 1515.0,
    "mex_liga_mx": 1500.0,
    "aut_bundesliga": 1495.0,
    "den_superliga": 1490.0,
    "gre_super_league": 1485.0,
    "sui_super_league": 1485.0,
    "ksa_pro_league": 1485.0,
    "usa_mls": 1485.0,
    "jpn_j1_league": 1480.0,
    "nor_eliteserien": 1470.0,
    "swe_allsvenskan": 1460.0,
    "rou_liga_1": 1440.0,
    "aus_a_league": 1410.0,
}


def compute_league_bridge(
    matches: list[CachedMatch],
    team_primary_league: dict[str, str],
    *,
    as_of_utc: datetime | None = None,
) -> dict[str, float]:
    """Compute dynamic league offsets (relative to 1500.0) using active-season cross-league matches."""
    ratings: dict[str, float] = dict(DEFAULT_LEAGUE_PRIOR)

    cross_matches = [
        m
        for m in matches
        if m.status == "FINISHED"
        and m.is_official
        and not m.is_awarded
        and not m.is_abandoned
        and m.ft_home is not None
        and m.ft_away is not None
        and (as_of_utc is None or m.kickoff_utc < as_of_utc)
    ]
    cross_matches.sort(key=lambda x: (x.kickoff_utc, x.match_id))

    k_bridge = 10.0
    for m in cross_matches:
        lh = team_primary_league.get(m.home_team_id)
        la = team_primary_league.get(m.away_team_id)
        if not lh or not la or lh == la:
            continue
        rh = ratings.get(lh, 1500.0)
        ra = ratings.get(la, 1500.0)
        h_adv = 0.0 if m.is_neutral_venue else 45.0
        exp_h = 1.0 / (1.0 + 10.0 ** ((ra - (rh + h_adv)) / 400.0))

        gd = (m.ft_home or 0) - (m.ft_away or 0)
        actual_h = 1.0 if gd > 0 else (0.5 if gd == 0 else 0.0)
        mult = math.log(abs(gd) + 1.0) + 1.0
        delta = k_bridge * mult * (actual_h - exp_h)
        ratings[lh] = rh + delta
        ratings[la] = ra - delta

    return ratings


def infer_team_primary_leagues(matches: list[CachedMatch]) -> dict[str, str]:
    """Map each team_id to its primary domestic league_key based on league match frequency."""
    counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for m in matches:
        if m.competition_type == "league":
            counts[m.home_team_id][m.league_key] += 1
            counts[m.away_team_id][m.league_key] += 1
    out: dict[str, str] = {}
    for tid, lg_counts in counts.items():
        out[tid] = max(lg_counts.items(), key=lambda kv: kv[1])[0]
    return out
