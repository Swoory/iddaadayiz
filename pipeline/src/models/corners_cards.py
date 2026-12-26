"""Market-independent Negative Binomial / Poisson models for Corners, Cards, Shots, Fouls.

Strictly requires >= 3 verified matches with that specific box-score stat for both teams;
if unavailable, returns None for that sub-model ONLY (never fabricates averages, never blocks goal markets).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy.stats import nbinom, poisson

from src.features.derby import DerbySignal
from src.verify.schemas import LastFiveAggregate


@dataclass
class CountPairModel:
    mean_home: float
    mean_away: float
    p_joint: np.ndarray  # shape (max_k+1, max_k+1), sum == 1.0
    sample_home: int
    sample_away: int


@dataclass
class SubStatModels:
    corners: CountPairModel | None = None
    corners_ht: CountPairModel | None = None
    cards: CountPairModel | None = None
    red_card_prob: float | None = None
    shots: CountPairModel | None = None
    shots_on_target: CountPairModel | None = None
    fouls: CountPairModel | None = None


def _nb_or_poisson_pmf(mean: float, max_k: int, dispersion: float = 0.15) -> np.ndarray:
    k = np.arange(max_k + 1)
    m = max(0.05, mean)
    if dispersion <= 1e-4:
        pmf = poisson.pmf(k, m)
    else:
        r = 1.0 / dispersion
        p = r / (r + m)
        pmf = nbinom.pmf(k, r, p)
    s = float(pmf.sum())
    return pmf / s if s > 0 else poisson.pmf(k, m)


def _extract_non_null(l5: LastFiveAggregate, attr: str) -> list[float]:
    return [float(getattr(r, attr)) for r in l5.matches if getattr(r, attr) is not None]


def build_substat_models(
    *,
    home_l5: LastFiveAggregate,
    away_l5: LastFiveAggregate,
    derby: DerbySignal,
) -> SubStatModels:
    out = SubStatModels()

    # 1. Corners (requires >= 3 verified matches with corners_for/against for both teams)
    hc_for = _extract_non_null(home_l5, "corners_for")
    hc_ag = _extract_non_null(home_l5, "corners_against")
    ac_for = _extract_non_null(away_l5, "corners_for")
    ac_ag = _extract_non_null(away_l5, "corners_against")
    if len(hc_for) >= 3 and len(ac_for) >= 3:
        mean_h = 0.55 * (sum(hc_for) / len(hc_for)) + 0.45 * (
            (sum(ac_ag) / len(ac_ag)) if len(ac_ag) >= 3 else (sum(hc_for) / len(hc_for))
        )
        mean_a = 0.55 * (sum(ac_for) / len(ac_for)) + 0.45 * (
            (sum(hc_ag) / len(hc_ag)) if len(hc_ag) >= 3 else (sum(ac_for) / len(ac_for))
        )
        # Bayesian mild shrinkage toward realistic football corner rates
        mean_h = 0.80 * mean_h + 0.20 * 5.2
        mean_a = 0.80 * mean_a + 0.20 * 4.4
        pmf_h = _nb_or_poisson_pmf(mean_h, max_k=22, dispersion=0.14)
        pmf_a = _nb_or_poisson_pmf(mean_a, max_k=22, dispersion=0.14)
        joint = np.outer(pmf_h, pmf_a)
        joint /= joint.sum()
        out.corners = CountPairModel(
            mean_home=round(mean_h, 2),
            mean_away=round(mean_a, 2),
            p_joint=joint,
            sample_home=len(hc_for),
            sample_away=len(ac_for),
        )
        # True 1st-half corner count distribution (~47% of FT corner rate)
        mean_h_ht = mean_h * 0.47
        mean_a_ht = mean_a * 0.47
        pmf_h_ht = _nb_or_poisson_pmf(mean_h_ht, max_k=15, dispersion=0.14)
        pmf_a_ht = _nb_or_poisson_pmf(mean_a_ht, max_k=15, dispersion=0.14)
        joint_ht = np.outer(pmf_h_ht, pmf_a_ht)
        joint_ht /= joint_ht.sum()
        out.corners_ht = CountPairModel(
            mean_home=round(mean_h_ht, 2),
            mean_away=round(mean_a_ht, 2),
            p_joint=joint_ht,
            sample_home=len(hc_for),
            sample_away=len(ac_for),
        )

    # 2. Cards (yellow + red cards, scaled by derby card_mult)
    hy = _extract_non_null(home_l5, "yellow_cards")
    ay = _extract_non_null(away_l5, "yellow_cards")
    hr = _extract_non_null(home_l5, "red_cards")
    ar = _extract_non_null(away_l5, "red_cards")
    if len(hy) >= 3 and len(ay) >= 3:
        mh = (0.78 * (sum(hy) / len(hy)) + 0.22 * 2.0) * derby.card_mult
        ma = (0.78 * (sum(ay) / len(ay)) + 0.22 * 2.2) * derby.card_mult
        pmf_h = _nb_or_poisson_pmf(mh, max_k=12, dispersion=0.12)
        pmf_a = _nb_or_poisson_pmf(ma, max_k=12, dispersion=0.12)
        joint = np.outer(pmf_h, pmf_a)
        joint /= joint.sum()
        out.cards = CountPairModel(
            mean_home=round(mh, 2),
            mean_away=round(ma, 2),
            p_joint=joint,
            sample_home=len(hy),
            sample_away=len(ay),
        )
        if len(hr) >= 3 and len(ar) >= 3:
            # Red card rate shrunk toward football average (~0.10 per team per match) * derby mult
            rate_rc = (0.35 * ((sum(hr) / len(hr)) + (sum(ar) / len(ar))) + 0.65 * 0.20) * derby.card_mult
            out.red_card_prob = round(max(0.03, min(0.55, 1.0 - math.exp(-rate_rc))), 4)

    # 3. Shots & Shots on Target
    hs = _extract_non_null(home_l5, "shots")
    as_ = _extract_non_null(away_l5, "shots")
    if len(hs) >= 3 and len(as_) >= 3:
        mh = 0.80 * (sum(hs) / len(hs)) + 0.20 * 13.0
        ma = 0.80 * (sum(as_) / len(as_)) + 0.20 * 10.5
        joint = np.outer(_nb_or_poisson_pmf(mh, 35, 0.12), _nb_or_poisson_pmf(ma, 35, 0.12))
        joint /= joint.sum()
        out.shots = CountPairModel(round(mh, 2), round(ma, 2), joint, len(hs), len(as_))

    hsot = _extract_non_null(home_l5, "shots_on_target")
    asot = _extract_non_null(away_l5, "shots_on_target")
    if len(hsot) >= 3 and len(asot) >= 3:
        mh = 0.80 * (sum(hsot) / len(hsot)) + 0.20 * 4.5
        ma = 0.80 * (sum(asot) / len(asot)) + 0.20 * 3.6
        joint = np.outer(_nb_or_poisson_pmf(mh, 20, 0.14), _nb_or_poisson_pmf(ma, 20, 0.14))
        joint /= joint.sum()
        out.shots_on_target = CountPairModel(round(mh, 2), round(ma, 2), joint, len(hsot), len(asot))

    # 4. Fouls
    hf = _extract_non_null(home_l5, "fouls")
    af = _extract_non_null(away_l5, "fouls")
    if len(hf) >= 3 and len(af) >= 3:
        mh = (0.80 * (sum(hf) / len(hf)) + 0.20 * 11.5) * math.sqrt(derby.card_mult)
        ma = (0.80 * (sum(af) / len(af)) + 0.20 * 12.0) * math.sqrt(derby.card_mult)
        joint = np.outer(_nb_or_poisson_pmf(mh, 35, 0.10), _nb_or_poisson_pmf(ma, 35, 0.10))
        joint /= joint.sum()
        out.fouls = CountPairModel(round(mh, 2), round(ma, 2), joint, len(hf), len(af))

    return out
