"""Time-weighted Dixon-Coles 90-minute bivariate Poisson goal matrix (`0..10 x 0..10`)."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy.stats import poisson

from src.features.context import ContextAdjustment
from src.features.derby import DerbySignal
from src.features.h2h import H2HSummary
from src.features.rest import RestSummary
from src.markets.ev_confidence import de_vig_proportional
from src.ratings.elo import RatingEngine, TeamRatingState
from src.resolution.normalizer import fold_text
from src.verify.schemas import IddaaMarket, LastFiveAggregate

MAX_GOALS = 10  # 0..10 inclusive -> 11x11 matrix
_K_RANGE = np.arange(MAX_GOALS + 1)
_H_GRID, _A_GRID = np.meshgrid(_K_RANGE, _K_RANGE, indexing="ij")
_HOME_WIN_MASK = _H_GRID > _A_GRID
_AWAY_WIN_MASK = _H_GRID < _A_GRID


def _infer_market_lambdas(
    iddaa_markets: list[IddaaMarket] | None,
    stat_total: float,
) -> tuple[float, float] | None:
    """Infer de-vigged implied (lambda_home, lambda_away) from pre-match 1X2 + 2.5 O/U odds.

    Used strictly as a gentle Bayesian anchor (28% weight) to prevent single-season Elo
    over-shrinkage on heavy favorites (e.g. 1.09–1.25 odds) while preserving 72% independent model DNA.
    """
    if not iddaa_markets:
        return None

    ms_mkt = next((m for m in iddaa_markets if m.market_key == "1_1"), None)
    if ms_mkt is None or len(ms_mkt.outcomes) != 3:
        return None

    odds_by_side: dict[str, float | None] = {"1": None, "X": None, "2": None}
    for o in ms_mkt.outcomes:
        if not o.is_tradable or o.odds_iddaa is None or o.odds_iddaa <= 1.0:
            continue
        fn = fold_text(o.name)
        if fn in ("1", "ev", "ev sahibi"):
            odds_by_side["1"] = float(o.odds_iddaa)
        elif fn in ("0", "x", "beraberlik"):
            odds_by_side["X"] = float(o.odds_iddaa)
        elif fn in ("2", "dep", "deplasman"):
            odds_by_side["2"] = float(o.odds_iddaa)

    if any(v is None for v in odds_by_side.values()):
        return None

    devig_1x2 = de_vig_proportional([odds_by_side["1"], odds_by_side["X"], odds_by_side["2"]])
    if any(p is None for p in devig_1x2):
        return None
    p1_m, _, p2_m = float(devig_1x2[0] or 0.0), float(devig_1x2[1] or 0.0), float(devig_1x2[2] or 0.0)
    target_diff = p1_m - p2_m

    # Estimate total goals L from de-vigged 2.5 O/U if available; else fall back to stat_total
    total_l = max(1.30, min(4.60, stat_total))
    ou25 = next(
        (m for m in iddaa_markets if m.market_key == "2_101" and m.line is not None and abs(float(m.line.replace(",", ".")) - 2.5) < 1e-6),
        None,
    )
    if ou25 is not None and len(ou25.outcomes) == 2:
        u_odd = next((float(o.odds_iddaa) for o in ou25.outcomes if o.is_tradable and o.odds_iddaa and o.odds_iddaa > 1.0 and "alt" in fold_text(o.name)), None)
        o_odd = next((float(o.odds_iddaa) for o in ou25.outcomes if o.is_tradable and o.odds_iddaa and o.odds_iddaa > 1.0 and "ust" in fold_text(o.name)), None)
        if u_odd is not None and o_odd is not None:
            dv_ou = de_vig_proportional([u_odd, o_odd])
            if dv_ou[1] is not None:
                p_over25 = max(0.08, min(0.92, float(dv_ou[1])))
                lo, hi = 1.10, 5.20
                for _ in range(16):
                    mid = 0.5 * (lo + hi)
                    p_mid = 1.0 - math.exp(-mid) * (1.0 + mid + 0.5 * mid * mid)
                    if p_mid < p_over25:
                        lo = mid
                    else:
                        hi = mid
                total_l = 0.5 * (lo + hi)

    # Solve home goal share s_h in [0.12, 0.88] matching P(H>A) - P(H<A) to p1_m - p2_m
    lo_s, hi_s = 0.12, 0.88
    for _ in range(16):
        mid_s = 0.5 * (lo_s + hi_s)
        lh = total_l * mid_s
        la = total_l * (1.0 - mid_s)
        mat = np.outer(poisson.pmf(_K_RANGE, lh), poisson.pmf(_K_RANGE, la))
        diff = float(mat[_HOME_WIN_MASK].sum() - mat[_AWAY_WIN_MASK].sum())
        if diff < target_diff:
            lo_s = mid_s
        else:
            hi_s = mid_s
    best_s = 0.5 * (lo_s + hi_s)
    return round(total_l * best_s, 4), round(total_l * (1.0 - best_s), 4)


@dataclass
class GoalModelResult:
    lambda_home: float
    lambda_away: float
    rho: float
    p_ft: np.ndarray  # shape (11, 11), sum == 1.0
    first_half_share_home: float
    first_half_share_away: float


def compute_expected_goals(
    *,
    home_rating: TeamRatingState,
    away_rating: TeamRatingState,
    league_key: str | None,
    rating_engine: RatingEngine,
    is_neutral_venue: bool,
    home_last5_all: LastFiveAggregate,
    away_last5_all: LastFiveAggregate,
    home_last5_venue: LastFiveAggregate | None,
    away_last5_venue: LastFiveAggregate | None,
    derby: DerbySignal,
    h2h: H2HSummary,
    home_rest: RestSummary,
    away_rest: RestSummary,
    context: ContextAdjustment,
    iddaa_markets: list[IddaaMarket] | None = None,
) -> tuple[float, float, float, float]:
    """Compute (lambda_home, lambda_away, first_half_share_home, first_half_share_away)."""
    avg_h, avg_a = rating_engine.league_avg_goals.get(league_key or "", (1.46, 1.18))
    if is_neutral_venue:
        base_h = base_a = 0.5 * (avg_h + avg_a)
    else:
        # Apply derby home advantage compression when applicable
        mid = 0.5 * (avg_h + avg_a)
        half_diff = 0.5 * (avg_h - avg_a) * derby.home_adv_scale
        base_h = mid + half_diff
        base_a = mid - half_diff

    # Elo difference factor (smooth log-linear scaling; wide enough for genuine heavy favorites)
    h_adv_elo = rating_engine.get_home_advantage_elo(league_key, is_neutral_venue) * derby.home_adv_scale
    elo_diff = (home_rating.elo_overall + h_adv_elo) - away_rating.elo_overall
    elo_mult_h = math.exp(max(-0.85, min(0.85, elo_diff / 550.0)))
    elo_mult_a = math.exp(max(-0.85, min(0.85, -elo_diff / 550.0)))

    # 3-way Attack vs Defense rating factor
    att_def_h = (home_rating.attack_rating / 100.0) * (100.0 / max(65.0, away_rating.defense_rating))
    att_def_a = (away_rating.attack_rating / 100.0) * (100.0 / max(65.0, home_rating.defense_rating))

    # Structural Elo + Attack/Defense baseline lambda
    struct_h = base_h * (0.55 * att_def_h + 0.45 * elo_mult_h)
    struct_a = base_a * (0.55 * att_def_a + 0.45 * elo_mult_a)

    # Last-5 Bayesian-shrunk empirical rate (higher weight for 5/5 full sample, stronger shrinkage for 3-4)
    def _last5_goal_blend(
        l5_all: LastFiveAggregate,
        l5_venue: LastFiveAggregate | None,
        opp_all: LastFiveAggregate,
        opp_venue: LastFiveAggregate | None,
        fallback: float,
    ) -> float:
        gf_all = l5_all.avg_goals_for if l5_all.avg_goals_for is not None else fallback
        ga_opp = opp_all.avg_goals_against if opp_all.avg_goals_against is not None else fallback
        base_blend = 0.52 * gf_all + 0.48 * ga_opp

        if not is_neutral_venue and l5_venue and l5_venue.match_count >= 3 and l5_venue.avg_goals_for is not None:
            v_gf = l5_venue.avg_goals_for
            v_ga = (
                opp_venue.avg_goals_against
                if (opp_venue and opp_venue.match_count >= 3 and opp_venue.avg_goals_against is not None)
                else ga_opp
            )
            venue_blend = 0.52 * v_gf + 0.48 * v_ga
            base_blend = 0.62 * base_blend + 0.38 * venue_blend

        # Elo-adjusted form micro-nudge
        if l5_all.elo_adjusted_form_score is not None:
            base_blend *= 1.0 + max(-0.08, min(0.08, l5_all.elo_adjusted_form_score * 0.05))
        return max(0.25, base_blend)

    emp_h = _last5_goal_blend(home_last5_all, home_last5_venue, away_last5_all, away_last5_venue, struct_h)
    emp_a = _last5_goal_blend(away_last5_all, away_last5_venue, home_last5_all, home_last5_venue, struct_a)

    # Shrinkage weight: 5/5 matches -> 0.38 weight on Last-5; 3-4 matches -> 0.22 weight (stronger shrinkage)
    min_n = min(home_last5_all.match_count, away_last5_all.match_count)
    w_l5 = 0.38 if min_n >= 5 else 0.22

    lam_h = (1.0 - w_l5) * struct_h + w_l5 * emp_h
    lam_a = (1.0 - w_l5) * struct_a + w_l5 * emp_a

    # Apply derby tempo, rest/congestion, H2H micro-signal, and verified context
    lam_h *= derby.goal_tempo_mult * home_rest.fatigue_factor * context.home_attack_mult * (1.0 + h2h.goal_diff_signal)
    lam_a *= derby.goal_tempo_mult * away_rest.fatigue_factor * context.away_attack_mult * (1.0 - h2h.goal_diff_signal)

    # Gentle Bayesian blend (72% statistical model + 28% de-vigged market prior) to avoid single-season Elo compression
    mkt_lams = _infer_market_lambdas(iddaa_markets, lam_h + lam_a)
    if mkt_lams is not None:
        lam_h = 0.72 * lam_h + 0.28 * mkt_lams[0]
        lam_a = 0.72 * lam_a + 0.28 * mkt_lams[1]

    lam_h = max(0.18, min(4.40, lam_h))
    lam_a = max(0.18, min(4.40, lam_a))

    # Empirical 1st-half goal share (Bayesian-shrunk toward football prior 0.445)
    def _ht_share(l5: LastFiveAggregate) -> float:
        if l5.avg_ht_goals_for is not None and l5.avg_goals_for is not None and l5.avg_goals_for > 0.2:
            raw_share = l5.avg_ht_goals_for / max(0.2, l5.avg_goals_for)
            raw_share = max(0.25, min(0.65, raw_share))
            return round(0.75 * 0.445 + 0.25 * raw_share, 4)
        return 0.445

    return round(lam_h, 4), round(lam_a, 4), _ht_share(home_last5_all), _ht_share(away_last5_all)


def build_dixon_coles_matrix(
    lambda_home: float,
    lambda_away: float,
    *,
    rho: float = -0.08,
    first_half_share_home: float = 0.445,
    first_half_share_away: float = 0.445,
) -> GoalModelResult:
    """Build normalized 11x11 (0..10 x 0..10) Dixon-Coles 90-min joint score matrix."""
    k = np.arange(MAX_GOALS + 1)
    pmf_h = poisson.pmf(k, lambda_home)
    pmf_a = poisson.pmf(k, lambda_away)
    mat = np.outer(pmf_h, pmf_a)

    # Clamp rho to ensure non-negative probabilities on (0,0), (1,0), (0,1), (1,1)
    rho_min = max(-0.99 / max(lambda_home * lambda_away, 1e-6), -0.18)
    rho_max = min(0.99 / max(lambda_home, lambda_away, 1e-6), 0.18)
    r = max(rho_min, min(rho_max, rho))

    mat[0, 0] *= max(0.0, 1.0 - lambda_home * lambda_away * r)
    mat[0, 1] *= max(0.0, 1.0 + lambda_home * r)
    mat[1, 0] *= max(0.0, 1.0 + lambda_away * r)
    mat[1, 1] *= max(0.0, 1.0 - r)

    total = float(mat.sum())
    if total <= 0.0 or not math.isfinite(total):
        raise ValueError(f"Invalid Dixon-Coles matrix sum: {total}")
    mat = mat / total

    return GoalModelResult(
        lambda_home=lambda_home,
        lambda_away=lambda_away,
        rho=r,
        p_ft=mat,
        first_half_share_home=first_half_share_home,
        first_half_share_away=first_half_share_away,
    )
