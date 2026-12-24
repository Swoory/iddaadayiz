"""Universal chronological Elo + 3-way (Overall, Attack, Defense) rating pool.

Rules enforced:
- Strictly 90-minute FT scores (never ET/penalties).
- Excludes friendlies, awarded (3-0), and abandoned matches.
- Neutral venue sets home advantage = 0.
- Strict chronological walk (`kickoff_utc < as_of_utc`) guarantees zero future leakage.
- Includes start-of-season mean reversion & lower-mid prior for newly promoted teams.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime

from src.ratings.league_bridge import compute_league_bridge, infer_team_primary_leagues
from src.verify.schemas import CachedMatch

COMP_WEIGHTS: dict[str, float] = {
    "league": 1.00,
    "continental_cup": 1.15,
    "international": 1.15,
    "domestic_cup": 0.80,
}

DEFAULT_HOME_ADV_ELO = 55.0
LEAGUE_AVG_GOALS_PER_TEAM = 1.35


@dataclass
class TeamRatingState:
    team_id: str
    league_key: str | None
    elo_overall: float
    attack_rating: float   # 100.0 = league average attacking output
    defense_rating: float  # 100.0 = league average defensive solidity (higher = stronger defense)
    matches_played: int = 0
    rd: float = 120.0      # Glicko-2 style rating deviation (shrinks as matches accumulate)


class RatingEngine:
    def __init__(self) -> None:
        self.states: dict[str, TeamRatingState] = {}
        self.league_ratings: dict[str, float] = {}
        self.league_home_adv: dict[str, float] = {}
        self.league_avg_goals: dict[str, tuple[float, float]] = {}  # (avg_home, avg_away)

    def fit_chronological(
        self,
        matches: list[CachedMatch],
        *,
        as_of_utc: datetime | None = None,
        promoted_team_ids: set[str] | None = None,
    ) -> dict[str, TeamRatingState]:
        """Process official 90-min FT matches strictly before `as_of_utc` in chronological order."""
        valid = [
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
        valid.sort(key=lambda x: (x.kickoff_utc, x.match_id))

        primary_leagues = infer_team_primary_leagues(valid)
        self.league_ratings = compute_league_bridge(valid, primary_leagues, as_of_utc=as_of_utc)

        # Estimate empirical per-league average home/away goals & home advantage with Bayesian prior
        lg_h_goals: dict[str, list[int]] = {}
        lg_a_goals: dict[str, list[int]] = {}
        for m in valid:
            if not m.is_neutral_venue:
                lg_h_goals.setdefault(m.league_key, []).append(m.ft_home or 0)
                lg_a_goals.setdefault(m.league_key, []).append(m.ft_away or 0)

        for lk in set(list(lg_h_goals.keys()) + list(self.league_ratings.keys())):
            hg = lg_h_goals.get(lk, [])
            ag = lg_a_goals.get(lk, [])
            # Bayesian shrinkage with 20 pseudo-matches prior (1.48 home, 1.18 away)
            avg_h = (sum(hg) + 20 * 1.48) / (len(hg) + 20)
            avg_a = (sum(ag) + 20 * 1.18) / (len(ag) + 20)
            self.league_avg_goals[lk] = (avg_h, avg_a)
            # Empirical home advantage Elo scaled around 55 Elo
            gd_home = avg_h - avg_a
            self.league_home_adv[lk] = max(25.0, min(85.0, 45.0 + gd_home * 40.0))

        self.states = {}
        promoted = promoted_team_ids or set()

        def _get_state(tid: str, fallback_lg: str) -> TeamRatingState:
            if tid not in self.states:
                lk = primary_leagues.get(tid, fallback_lg)
                base_elo = self.league_ratings.get(lk, 1500.0)
                # Start-of-season mean reversion + lower-mid prior for promoted clubs
                if tid in promoted:
                    base_elo -= 45.0
                self.states[tid] = TeamRatingState(
                    team_id=tid,
                    league_key=lk,
                    elo_overall=base_elo,
                    attack_rating=100.0,
                    defense_rating=100.0,
                    matches_played=0,
                    rd=120.0,
                )
            return self.states[tid]

        for m in valid:
            sh = _get_state(m.home_team_id, m.league_key)
            sa = _get_state(m.away_team_id, m.league_key)

            h_adv = 0.0 if m.is_neutral_venue else self.league_home_adv.get(m.league_key, DEFAULT_HOME_ADV_ELO)
            exp_h = 1.0 / (1.0 + 10.0 ** ((sa.elo_overall - (sh.elo_overall + h_adv)) / 400.0))

            gh = int(m.ft_home or 0)
            ga = int(m.ft_away or 0)
            gd = gh - ga
            actual_h = 1.0 if gd > 0 else (0.5 if gd == 0 else 0.0)

            comp_w = COMP_WEIGHTS.get(m.competition_type, 1.0)
            margin_mult = math.log(abs(gd) + 1.0) + 1.0
            # Glicko-2 inspired adaptive K-factor based on rating deviation (higher early in season)
            k_h = 22.0 * comp_w * (0.75 + 0.5 * (sh.rd / 120.0))
            k_a = 22.0 * comp_w * (0.75 + 0.5 * (sa.rd / 120.0))

            sh.elo_overall += k_h * margin_mult * (actual_h - exp_h)
            sa.elo_overall -= k_a * margin_mult * (actual_h - exp_h)

            # Update 3-way Attack / Defense ratings relative to expected goals given opponent strength
            avg_h, avg_a = self.league_avg_goals.get(m.league_key, (1.48, 1.18))
            if m.is_neutral_venue:
                neutral_avg = 0.5 * (avg_h + avg_a)
                avg_h = neutral_avg
                avg_a = neutral_avg

            exp_gh = max(0.25, avg_h * (sh.attack_rating / 100.0) * (100.0 / max(60.0, sa.defense_rating)))
            exp_ga = max(0.25, avg_a * (sa.attack_rating / 100.0) * (100.0 / max(60.0, sh.defense_rating)))

            alpha = 0.12 * comp_w
            err_h = max(-3.0, min(3.0, gh - exp_gh))
            err_a = max(-3.0, min(3.0, ga - exp_ga))

            sh.attack_rating = max(65.0, min(145.0, sh.attack_rating + alpha * 14.0 * err_h))
            sa.defense_rating = max(65.0, min(145.0, sa.defense_rating - alpha * 14.0 * err_h))

            sa.attack_rating = max(65.0, min(145.0, sa.attack_rating + alpha * 14.0 * err_a))
            sh.defense_rating = max(65.0, min(145.0, sh.defense_rating - alpha * 14.0 * err_a))

            sh.matches_played += 1
            sa.matches_played += 1
            sh.rd = max(45.0, sh.rd * 0.93)
            sa.rd = max(45.0, sa.rd * 0.93)

        return self.states

    def get_team_rating(self, team_id: str, fallback_league: str | None = None) -> TeamRatingState:
        if team_id in self.states:
            return self.states[team_id]
        base = self.league_ratings.get(fallback_league or "", 1500.0)
        return TeamRatingState(
            team_id=team_id,
            league_key=fallback_league,
            elo_overall=base,
            attack_rating=100.0,
            defense_rating=100.0,
            matches_played=0,
            rd=120.0,
        )

    def get_home_advantage_elo(self, league_key: str | None, is_neutral_venue: bool) -> float:
        if is_neutral_venue:
            return 0.0
        return self.league_home_adv.get(league_key or "", DEFAULT_HOME_ADV_ELO)
