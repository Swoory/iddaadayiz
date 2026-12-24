"""EV calculation, value opportunity notes, and 4-input deterministic confidence (0-100).

Golden guarantee (plan.md Section 8.4):
- Primary selection is ALWAYS `argmax p_model`.
- Iddaa vig or odds divergence NEVER blocks or hides a derivable market prediction.
- Partial sample (3-4 matches) hard-caps confidence at Orta (<= 69).
"""

from __future__ import annotations

import math
from typing import Literal

from src.verify.schemas import MarketOutcomePrediction


def de_vig_proportional(odds_list: list[float | None]) -> list[float | None]:
    """Convert raw iddaa odds to proportional de-vigged implied probabilities."""
    inv = [1.0 / o if (o is not None and o > 1.0) else None for o in odds_list]
    valid = [x for x in inv if x is not None]
    if len(valid) < 2:
        return [None for _ in odds_list]
    overround = sum(valid)
    if overround <= 0.0:
        return [None for _ in odds_list]
    return [round(x / overround, 6) if x is not None else None for x in inv]


def score_to_label(score: int) -> Literal["Düşük", "Orta", "Yüksek"]:
    if score >= 70:
        return "Yüksek"
    if score >= 45:
        return "Orta"
    return "Düşük"


def build_market_summary_metrics(
    *,
    outcomes: list[MarketOutcomePrediction],
    data_completeness_ratio: float,   # 0.0 .. 1.0 (5/5 full + boxscore)
    stability_ratio: float,           # 0.0 .. 1.0 (absence of red-card anomaly / low RD / stable coach)
    is_partial_sample: bool,
) -> dict:
    """Compute primary pick, fair odds, EV, value note, deterministic confidence (0-100), and divergence note."""
    valid_outcomes = [o for o in outcomes if o.p_model is not None]
    if not valid_outcomes:
        return {}

    # 1. Primary pick = ALWAYS max p_model
    sorted_by_p = sorted(valid_outcomes, key=lambda o: float(o.p_model or 0.0), reverse=True)
    primary = sorted_by_p[0]
    p1 = float(primary.p_model or 0.0)
    p2 = float(sorted_by_p[1].p_model or 0.0) if len(sorted_by_p) >= 2 else 0.0

    # 2. Optional Value Opportunity Note: any NON-primary tradable outcome with EV >= +5%
    best_alt_val: tuple[str, float] | None = None
    for o in valid_outcomes:
        if o.name == primary.name:
            continue
        if o.is_tradable and o.odds_iddaa is not None and o.ev is not None and o.ev >= 0.05:
            if best_alt_val is None or o.ev > best_alt_val[1]:
                best_alt_val = (o.name, o.ev)
    value_note = (
        f"Değer fırsatı: {best_alt_val[0]} (+%{best_alt_val[1] * 100:.1f} EV)"
        if best_alt_val is not None
        else None
    )

    # 3. Deterministic 4-input confidence (0-100)
    # Input A: Data completeness (0-30)
    score_data = 30.0 * max(0.0, min(1.0, data_completeness_ratio))

    # Input B: Probability separation p1 - p2 scaled by outcome count (0-30)
    k = max(2, len(valid_outcomes))
    # Normalize margin: 2-way margin of 0.30 -> strong; 3-way margin of 0.25 -> strong; 9-way margin of 0.15 -> strong
    ref_margin = 0.34 if k == 2 else (0.28 if k == 3 else 0.20)
    margin_norm = max(0.0, min(1.0, (p1 - p2) / ref_margin))
    score_margin = 30.0 * (0.30 * p1 + 0.70 * margin_norm)

    # Input C: Sample & stability (0-25)
    score_stab = 25.0 * max(0.0, min(1.0, stability_ratio))

    # Input D: De-vigged market agreement (0-15) — moderates ceiling ONLY, never blocks prediction
    devig_probs = de_vig_proportional([o.odds_iddaa if o.is_tradable else None for o in outcomes])
    primary_idx = next((i for i, o in enumerate(outcomes) if o.name == primary.name), 0)
    p_mkt = devig_probs[primary_idx] if primary_idx < len(devig_probs) else None

    divergence_note: str | None = None
    if p_mkt is not None:
        diff = abs(p1 - p_mkt)
        score_mkt = 15.0 * max(0.0, 1.0 - diff / 0.28)
        if diff >= 0.18:
            divergence_note = "Oranla yüksek sapma"
    else:
        score_mkt = 10.0  # neutral when one side is closed in iddaa

    raw_score = int(round(score_data + score_margin + score_stab + score_mkt))
    if divergence_note is not None:
        raw_score = min(raw_score, 68)  # balance ceiling, never hide prediction
    if is_partial_sample:
        raw_score = min(raw_score, 69)  # Section 7.3 & 8.4 strict Orta ceiling for 3-4 matches

    score = max(0, min(100, raw_score))
    return {
        "primary_pick": primary.name,
        "primary_prob": round(p1, 4),
        "fair_odds": primary.fair_odds,
        "odds_iddaa": primary.odds_iddaa,
        "ev": primary.ev,
        "value_note": value_note,
        "confidence_score": score,
        "confidence_label": score_to_label(score),
        "divergence_note": divergence_note,
    }
