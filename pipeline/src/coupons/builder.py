"""Autonomous 5-Strategy Combined Coupon Builder (Logical Direction + De-Vigged Edge + Hard Exposure Cap).

Constructs up to 5 distinct combined coupons per round strictly from verified pre-match
READY/PARTIAL matches in PublicSnapshot, enforcing:
- Zero started/finished or unverified/quarantined matches
- Strictly settleable markets (100% gradeable on 90-min FT + HT scores)
- Closed-odd & implied heavy-favorite detection (blocks all Under traps on heavy/strong favorites)
- De-vigged market edge (`devig_edge`) so İddaa's 13-17% margin never filters out clean consensus favorites
- Zero underdog Team-Over, zero Team-Under, zero coin-flip Odd/Even, zero 3.5+ Under blowout traps
- Hard portfolio exposure cap: <= 1 coupon per match when >= 15 matches exist, STRICT <= 2 ceiling always
- Official İddaa minimum 100,00 TL stake per coupon with compounding bankroll-growth sizing
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from src.coupons.settle import SETTLEABLE_MARKET_KINDS
from src.markets.parser import classify_iddaa_market
from src.resolution.normalizer import fold_text
from src.verify.schemas import (
    CouponLeg,
    CouponRecord,
    CouponStrategy,
    IddaaMarket,
    MatchPredictionRecord,
    PublicSnapshot,
)

MIN_COUPON_STAKE_TL = 100.0

# Clean analytical primary markets (excludes coin-flip FT_ODD_EVEN and dead-odds HT/H2 BTTS filler)
STANDARD_PRIMARY_KINDS = {
    "FT_1X2",
    "FT_DC",
    "FT_DNB",
    "FT_BTTS",
    "FT_OU",
    "HOME_OU",
    "AWAY_OU",
    "HT_1X2",
    "HT_DC",
    "HT_OU",
    "H2_OU",
    "H2_1X2",
}

SIDE_MARKET_KINDS = {"FT_1X2", "FT_DC", "FT_DNB", "HT_1X2", "HT_DC", "H2_1X2"}

COMBO_BOOST_KINDS = {
    "COMBO_1X2_OU",
    "COMBO_1X2_BTTS",
    "COMBO_DC_OU",
    "COMBO_DC_BTTS",
    "COMBO_OU_BTTS",
    "FT_HANDICAP",
    "HT_FT",
}

GOAL_KINDS = {
    "FT_OU",
    "FT_BTTS",
    "HOME_OU",
    "AWAY_OU",
    "HT_OU",
    "COMBO_OU_BTTS",
    "COMBO_1X2_OU",
}

HIGH_ODDS_LOGICAL_KINDS = {
    "COMBO_1X2_OU",
    "COMBO_1X2_BTTS",
    "COMBO_DC_OU",
    "COMBO_OU_BTTS",
    "FT_HANDICAP",
    "HT_FT",
    "FT_1X2",
    "FT_OU",
    "FT_BTTS",
}

HIGH_CONF_ACCUMULATOR_KINDS = {
    "FT_1X2",
    "FT_DC",
    "FT_OU",
    "FT_BTTS",
    "HOME_OU",
    "AWAY_OU",
    "COMBO_1X2_OU",
}

STRATEGY_GROWTH_MULT: dict[CouponStrategy, float] = {
    "SAFE_CORE": 1.40,
    "BALANCED_MAIN": 1.15,
    "VALUE_HUNTER": 1.10,
    "GOALS_TEMPO": 1.00,
    "HIGH_ODDS_UPSIDE": 0.0,
}


@dataclass
class _CandidatePick:
    match: MatchPredictionRecord
    market_key: str
    market_name: str
    market_kind: str
    line: str | None
    line_float: float | None
    pick: str
    p_model: float
    fair_odds: float
    odds_iddaa: float
    ev: float
    devig_edge: float
    confidence_score: int
    is_core: bool
    mbc: int
    is_under: bool


def _match_favorite_profile(
    match: MatchPredictionRecord,
) -> tuple[str | None, str | None, bool, float | None, float | None, float, float]:
    """Return (fav_side, heavy_fav_side, strong_fav, o1, o2, p1, p2) including closed-odd favorites."""
    ms = next((mk for mk in match.markets if mk.market_key == "1_1" and mk.status == "PREDICTED"), None)
    if ms is None:
        return None, None, False, None, None, 0.0, 0.0

    p1 = p2 = 0.0
    o1: float | None = None
    o0: float | None = None
    o2: float | None = None
    for o in ms.outcomes:
        fn = fold_text(o.name)
        if fn in ("1", "ev", "ev sahibi"):
            p1 = float(o.p_model or 0.0)
            if o.is_tradable and o.odds_iddaa and o.odds_iddaa > 1.0:
                o1 = float(o.odds_iddaa)
        elif fn in ("0", "x", "beraberlik"):
            if o.is_tradable and o.odds_iddaa and o.odds_iddaa > 1.0:
                o0 = float(o.odds_iddaa)
        elif fn in ("2", "dep", "deplasman"):
            p2 = float(o.p_model or 0.0)
            if o.is_tradable and o.odds_iddaa and o.odds_iddaa > 1.0:
                o2 = float(o.odds_iddaa)

    heavy_fav_side: str | None = None
    if (
        (o1 is not None and o1 <= 1.35)
        or p1 >= 0.70
        or (o1 is None and o2 is not None and o2 >= 6.50)
        or (o2 is not None and o2 >= 8.50 and o0 is not None and o0 >= 5.00)
    ):
        heavy_fav_side = "1"
    elif (
        (o2 is not None and o2 <= 1.35)
        or p2 >= 0.70
        or (o2 is None and o1 is not None and o1 >= 6.50)
        or (o1 is not None and o1 >= 8.50 and o0 is not None and o0 >= 5.00)
    ):
        heavy_fav_side = "2"

    fav_side: str | None = heavy_fav_side
    if fav_side is None:
        if (
            (p1 >= 0.47 and p1 >= p2 + 0.11)
            or (o1 is not None and o1 <= 1.85)
            or (o1 is None and o2 is not None and o2 >= 4.00)
        ):
            fav_side = "1"
        elif (
            (p2 >= 0.47 and p2 >= p1 + 0.11)
            or (o2 is not None and o2 <= 1.85)
            or (o2 is None and o1 is not None and o1 >= 4.00)
        ):
            fav_side = "2"

    fav_odd = (o1 if fav_side == "1" else o2) if fav_side else None
    strong_fav = (heavy_fav_side is not None) or (fav_odd is not None and fav_odd <= 1.58)

    return fav_side, heavy_fav_side, strong_fav, o1, o2, p1, p2


def _outcome_backs_side(kind: str, pick: str, side: str) -> bool:
    """Return True if pick unambiguously backs `side` ('1' = home, '2' = away)."""
    fn = fold_text(pick)
    if kind in ("FT_1X2", "FT_DNB", "HT_1X2", "H2_1X2", "FT_HANDICAP"):
        if side == "1":
            return fn in ("1", "ev", "ev sahibi")
        return fn in ("2", "dep", "deplasman")
    if kind in ("FT_DC", "HT_DC", "COMBO_DC_OU", "COMBO_DC_BTTS"):
        dc_fn = re.sub(r"\s+ve\s+(?:[0-9\s]+)?(?:alt|ust|var|yok|evet|hayir).*$", "", fn).strip()
        if side == "1":
            return "1" in dc_fn and ("0" in dc_fn or "x" in dc_fn) and "2" not in dc_fn
        return ("0" in dc_fn or "x" in dc_fn) and "2" in dc_fn and "1" not in dc_fn
    if kind in ("COMBO_1X2_OU", "COMBO_1X2_BTTS"):
        return fn.startswith(side)
    if kind == "HT_FT":
        parts = [p.strip() for p in pick.replace("-", "/").split("/")]
        if len(parts) == 2:
            if side == "1":
                return parts[0] in ("1", "0", "x", "X") and parts[1] == "1"
            return parts[0] in ("2", "0", "x", "X") and parts[1] == "2"
    return False


def _outcome_opposes_side(kind: str, pick: str, fav_side: str) -> bool:
    other = "2" if fav_side == "1" else "1"
    return _outcome_backs_side(kind, pick, other)


def _extract_candidates(
    snapshot: PublicSnapshot,
    *,
    now_utc: datetime,
    horizon_hours: int,
) -> list[_CandidatePick]:
    min_ko = now_utc + timedelta(minutes=10)
    max_ko = now_utc + timedelta(hours=horizon_hours)
    cands: list[_CandidatePick] = []

    for m in snapshot.matches:
        if m.status not in ("READY", "PARTIAL"):
            continue
        if not (min_ko < m.kickoff_utc <= max_ko):
            continue

        fav_side, heavy_fav_side, strong_fav, o1, o2, p1, p2 = _match_favorite_profile(m)

        for mk in m.markets:
            if mk.status != "PREDICTED" or mk.confidence_score is None:
                continue
            # Never stake bankroll money on high model-vs-market divergence traps
            if mk.divergence_note is not None:
                continue

            dummy = IddaaMarket(
                market_id=0,
                market_type=0,
                market_subtype=0,
                market_key=mk.market_key,
                name=mk.market_name,
                line=mk.line,
                outcomes=[],
            )
            spec = classify_iddaa_market(dummy)
            if spec.kind not in SETTLEABLE_MARKET_KINDS:
                continue
            if spec.kind not in (STANDARD_PRIMARY_KINDS | COMBO_BOOST_KINDS):
                continue

            tradable = [
                o
                for o in mk.outcomes
                if o.is_tradable and o.odds_iddaa is not None and o.odds_iddaa > 1.0 and o.p_model is not None
            ]
            raw_sum = sum(1.0 / float(o.odds_iddaa) for o in tradable)
            p_sum_tr = sum(float(o.p_model) for o in tradable)

            # Predatory high-margin gate: reject >21% overround secondary/lower-league traps
            if len(tradable) >= 2 and raw_sum > 1.21:
                continue

            hl5 = m.home_last5_all
            al5 = m.away_last5_all
            has_l5_goals = (
                hl5 is not None
                and al5 is not None
                and hl5.avg_goals_for is not None
                and hl5.avg_goals_against is not None
                and al5.avg_goals_for is not None
                and al5.avg_goals_against is not None
            )

            for o in tradable:
                odd = float(o.odds_iddaa)
                p = float(o.p_model)
                if not (1.24 <= odd <= 2.95):
                    continue
                ev = (p * odd) - 1.0
                if len(tradable) >= 2 and raw_sum > 0 and p_sum_tr > 0.15:
                    p_mkt = ((1.0 / odd) / raw_sum) * p_sum_tr
                else:
                    p_mkt = 1.0 / (odd * 1.13)
                devig_edge = p - p_mkt

                # De-vigged edge gate: allows clean İddaa-vigged consensus favorites while rejecting bad value
                if devig_edge < -0.048 or ev < -0.145:
                    continue

                fn_pick = fold_text(o.name)
                is_under = "alt" in fn_pick

                # Empirical Last-5 goal/tempo confirmation for 2.5+ Over and BTTS Yes
                if has_l5_goals and hl5 is not None and al5 is not None:
                    h_gf = float(hl5.avg_goals_for or 0.0)
                    h_ga = float(hl5.avg_goals_against or 0.0)
                    a_gf = float(al5.avg_goals_for or 0.0)
                    a_ga = float(al5.avg_goals_against or 0.0)
                    if spec.kind in ("FT_OU", "COMBO_OU_BTTS") and not is_under and (spec.line_float or 0.0) >= 2.5:
                        if ((h_gf + h_ga) + (a_gf + a_ga)) / 2.0 < 2.30:
                            continue
                    if spec.kind in ("FT_BTTS", "COMBO_OU_BTTS") and "var" in fn_pick:
                        if h_gf < 0.75 or a_gf < 0.75 or (h_ga + a_ga) < 1.60:
                            continue

                # Exclude 3.5+ Under blowout traps (only 2.5 Alt on balanced low-tempo games allowed)
                if spec.kind == "FT_OU" and is_under and spec.line_float is not None and spec.line_float >= 3.5:
                    continue

                # Heavy/strong favorite blowout protection: never play Under on strong/heavy favorite matches
                if (heavy_fav_side is not None or strong_fav) and is_under:
                    continue

                # Team OU trap protection: never play Team Under, and never play Underdog Team Over
                if spec.kind == "HOME_OU":
                    if is_under or fav_side == "2" or p1 < p2 - 0.02 or (o1 is not None and o1 > 2.35):
                        continue
                if spec.kind == "AWAY_OU":
                    if is_under or fav_side == "1" or p2 < p1 - 0.02 or (o2 is not None and o2 > 2.35):
                        continue

                # Strong favorite (<= 1.58) win-to-nil protection: avoid needing underdog to score
                if strong_fav and spec.kind in ("FT_BTTS", "COMBO_OU_BTTS") and "var" in fn_pick:
                    continue

                # Exclude low-odd +1 handicap filler (FT_DC handles double chance cleanly)
                if spec.kind == "FT_HANDICAP" and odd < 1.55:
                    continue

                # Strict logical direction rules: NEVER bet against expected winner / primary pick
                if spec.kind in STANDARD_PRIMARY_KINDS:
                    if o.name != mk.primary_pick:
                        continue
                    if p < 0.48:
                        continue
                    if fav_side is not None and spec.kind in SIDE_MARKET_KINDS:
                        if _outcome_opposes_side(spec.kind, o.name, fav_side):
                            continue
                elif spec.kind in COMBO_BOOST_KINDS:
                    if spec.kind == "COMBO_OU_BTTS":
                        if o.name != mk.primary_pick or p < 0.46:
                            continue
                    elif fav_side is not None:
                        if not _outcome_backs_side(spec.kind, o.name, fav_side):
                            continue
                        min_p_combo = 0.40 if spec.kind == "HT_FT" else 0.44
                        if p < min_p_combo:
                            continue
                    else:
                        if o.name != mk.primary_pick or p < 0.47:
                            continue
                else:
                    continue

                cands.append(
                    _CandidatePick(
                        match=m,
                        market_key=mk.market_key,
                        market_name=mk.market_name,
                        market_kind=spec.kind,
                        line=mk.line,
                        line_float=spec.line_float,
                        pick=o.name,
                        p_model=round(p, 5),
                        fair_odds=round(1.0 / p, 2),
                        odds_iddaa=round(odd, 2),
                        ev=round(ev, 4),
                        devig_edge=round(devig_edge, 4),
                        confidence_score=int(mk.confidence_score),
                        is_core=bool(mk.is_core_market),
                        mbc=max(1, int(mk.mbc)),
                        is_under=is_under,
                    )
                )
    return cands


def _pick_legs(
    scored_pool: list[tuple[float, _CandidatePick]],
    *,
    target_legs: int,
    used_match_counts: dict[str, int],
    max_match_reuse: int,
    existing_signatures: set[frozenset[tuple[str, str, str | None, str]]],
    max_unders_allowed: int = 1,
) -> list[_CandidatePick]:
    # Hard ceiling: NEVER allow any match in > 2 coupons (try cap=1 first when bulletin is large)
    caps_to_try = (1, 2) if max_match_reuse == 1 else (2,)
    for cap in caps_to_try:
        chosen: list[_CandidatePick] = []
        used_in_coupon: set[str] = set()
        under_cnt = 0
        for _, cand in scored_pool:
            if cand.mbc > target_legs:
                continue
            if cand.is_under and under_cnt >= max_unders_allowed:
                continue
            mid = cand.match.id
            if mid in used_in_coupon:
                continue
            if used_match_counts.get(mid, 0) >= cap:
                continue
            chosen.append(cand)
            used_in_coupon.add(mid)
            if cand.is_under:
                under_cnt += 1
            if len(chosen) >= target_legs:
                break

        if len(chosen) < 2:
            continue
        if len(chosen) < max(c.mbc for c in chosen):
            continue

        sig = frozenset((c.match.id, c.market_key, c.line, c.pick) for c in chosen)
        if sig not in existing_signatures:
            return chosen

        # If signature collided, try swapping the last leg with the next best distinct candidate respecting cap
        for _, alt in scored_pool:
            if alt.mbc > len(chosen):
                continue
            if alt.match.id in {c.match.id for c in chosen[:-1]}:
                continue
            if used_match_counts.get(alt.match.id, 0) >= cap:
                continue
            trial = chosen[:-1] + [alt]
            if len(trial) < max(c.mbc for c in trial):
                continue
            if sum(1 for c in trial if c.is_under) > max_unders_allowed:
                continue
            t_sig = frozenset((c.match.id, c.market_key, c.line, c.pick) for c in trial)
            if t_sig not in existing_signatures and len({c.match.id for c in trial}) == len(trial):
                return trial
    return []


def _pick_high_conf_accumulator_legs(
    scored_pool: list[tuple[float, _CandidatePick]],
    *,
    target_min_odds: float,
    max_legs: int,
    used_match_counts: dict[str, int],
    max_match_reuse: int,
    existing_signatures: set[frozenset[tuple[str, str, str | None, str]]],
    max_unders_allowed: int = 1,
) -> list[_CandidatePick]:
    """Greedily build a high-confidence accumulator stopping as soon as odds >= target_min_odds.

    Respects hard portfolio reuse ceiling (<= 2 always, prefers unused matches cap=1 first),
    stops immediately at `target_min_odds` (up to `max_legs`), and on quiet bulletins gracefully
    returns the best available >= 2-leg combination (Seçenek B).
    """
    best_per_match: list[_CandidatePick] = []
    seen_mids: set[str] = set()
    for _, cand in scored_pool:
        if cand.match.id not in seen_mids:
            seen_mids.add(cand.match.id)
            best_per_match.append(cand)

    chosen: list[_CandidatePick] = []
    used_in_coupon: set[str] = set()
    under_cnt = 0
    cum_odds = 1.0

    def _reached_target() -> bool:
        if len(chosen) < 2:
            return False
        if len(chosen) < max(c.mbc for c in chosen):
            return False
        return cum_odds >= target_min_odds

    caps = (1, 2) if max_match_reuse == 1 else (2,)
    for cap in caps:
        for cand in best_per_match:
            if len(chosen) >= max_legs or _reached_target():
                break
            if cand.mbc > max_legs:
                continue
            mid = cand.match.id
            if mid in used_in_coupon:
                continue
            if used_match_counts.get(mid, 0) >= cap:
                continue
            if cand.is_under and under_cnt >= max_unders_allowed:
                continue
            chosen.append(cand)
            used_in_coupon.add(mid)
            cum_odds *= cand.odds_iddaa
            if cand.is_under:
                under_cnt += 1

    # Ensure MBS constraint is met (drop high-mbc tail if needed)
    while len(chosen) >= 2 and len(chosen) < max(c.mbc for c in chosen):
        chosen.pop()
    if len(chosen) < 2:
        return []

    sig = frozenset((c.match.id, c.market_key, c.line, c.pick) for c in chosen)
    if sig not in existing_signatures:
        return chosen

    # If signature collided with an earlier coupon, swap the last leg with next available match
    prefix_ids = {c.match.id for c in chosen[:-1]}
    for alt in best_per_match:
        if alt.match.id in prefix_ids or alt.match.id == chosen[-1].match.id:
            continue
        if used_match_counts.get(alt.match.id, 0) >= 2:
            continue
        trial = chosen[:-1] + [alt]
        if len(trial) < max(c.mbc for c in trial):
            continue
        if sum(1 for c in trial if c.is_under) > max_unders_allowed:
            continue
        t_sig = frozenset((c.match.id, c.market_key, c.line, c.pick) for c in trial)
        if t_sig not in existing_signatures:
            return trial
    return []


def _allocate_compounding_stakes(
    drafts: list[tuple[int, CouponStrategy, str, str, list[_CandidatePick]]],
    available_balance_tl: float,
) -> list[float]:
    """Allocate stakes >= 100,00 TL (in clean 10 TL steps) to compound bankroll growth safely."""
    k = len(drafts)
    if k == 0:
        return []

    base_total = k * MIN_COUPON_STAKE_TL
    if available_balance_tl < base_total:
        return []

    # Target ~14% of available bankroll per round (minimum k * 100 TL, capped at available cash)
    raw_target = round((available_balance_tl * 0.14) / 10.0) * 10.0
    target_budget = max(base_total, min(math.floor(available_balance_tl / 10.0) * 10.0, raw_target))
    surplus = max(0.0, target_budget - base_total)
    surplus_units = int(round(surplus / 10.0))

    stakes = [MIN_COUPON_STAKE_TL for _ in range(k)]
    if surplus_units <= 0:
        return stakes

    weights: list[float] = []
    for _, strat, _, _, chosen in drafts:
        mult = STRATEGY_GROWTH_MULT.get(strat, 1.0)
        if mult <= 0.0:
            weights.append(0.0)
            continue
        comb_prob = math.prod(c.p_model for c in chosen)
        avg_edge = sum(c.devig_edge for c in chosen) / len(chosen)
        w = max(0.05, comb_prob * (1.0 + max(0.0, avg_edge) * 2.0) * mult)
        weights.append(w)

    w_sum = sum(weights)
    if w_sum <= 0.0:
        return stakes
    exact_units = [(w / w_sum) * surplus_units for w in weights]
    floor_units = [int(math.floor(u)) for u in exact_units]
    rem = surplus_units - sum(floor_units)
    order = sorted(range(k), key=lambda i: (exact_units[i] - floor_units[i], weights[i]), reverse=True)
    for idx in order[:rem]:
        floor_units[idx] += 1

    for i in range(k):
        stakes[i] = round(MIN_COUPON_STAKE_TL + floor_units[i] * 10.0, 2)

    return stakes


def build_five_combined_coupons(
    snapshot: PublicSnapshot,
    *,
    round_id: int,
    available_balance_tl: float,
    now_utc: datetime,
) -> tuple[list[CouponRecord], str | None]:
    """Build up to 5 distinct logical combined coupons (each >= 100,00 TL) from available_balance_tl."""
    if available_balance_tl < MIN_COUPON_STAKE_TL:
        return [], "Kullanılabilir kasa 100,00 TL minimum İddaa kupon tutarının altında olduğu için yeni kupon açılmadı"

    max_coupons = min(5, int(available_balance_tl // MIN_COUPON_STAKE_TL))

    # Prefer matches within 48h so rounds settle promptly; expand to 72h if quiet midweek
    cands = _extract_candidates(snapshot, now_utc=now_utc, horizon_hours=48)
    unique_matches = {c.match.id for c in cands}
    if len(unique_matches) < 8:
        cands = _extract_candidates(snapshot, now_utc=now_utc, horizon_hours=72)
        unique_matches = {c.match.id for c in cands}

    if len(unique_matches) < 2:
        return [], "Yeni kombine turu için en az 2 doğrulanmış maç bekleniyor"

    n_avail = len(unique_matches)
    max_match_reuse = 1 if n_avail >= 15 else 2

    strategies: list[tuple[int, CouponStrategy, str, str, int, int]] = [
        (
            1,
            "SAFE_CORE",
            "Kupon 1 · Güvenli Çekirdek",
            "2 maçlı yüksek olasılıklı çekirdek ikili (MS, ÇŞ, KG, 1.5/2.5 Alt-Üst)",
            min(2, n_avail),
            1,
        ),
        (
            2,
            "BALANCED_MAIN",
            "Kupon 2 · Dengeli Model",
            "2 maçlı model olasılığı, güven skoru ve oran dengesi optimize edilmiş ikili",
            min(2, n_avail),
            1,
        ),
        (
            3,
            "VALUE_HUNTER",
            "Kupon 3 · Değer Fırsatı (+EV)",
            "2 maçlı marjdan arındırılmış oran avantajı en yüksek ikili",
            min(2, n_avail),
            1,
        ),
        (
            4,
            "GOALS_TEMPO",
            "Kupon 4 · Gol ve Tempo",
            "2 maçlı Dixon-Coles ve Son-5 gol ortalaması teyitli tempo ikilisi",
            min(2, n_avail),
            0,
        ),
        (
            5,
            "HIGH_ODDS_UPSIDE",
            "Kupon 5 · Yüksek Güven 10+ Oran",
            "En yüksek güvenli çekirdek maçlarla 10.00+ oran hedefleyen çoklu kombine",
            min(8, n_avail),
            1,
        ),
    ]

    used_match_counts: dict[str, int] = {}
    existing_sigs: set[frozenset[tuple[str, str, str | None, str]]] = set()
    drafts: list[tuple[int, CouponStrategy, str, str, list[_CandidatePick]]] = []

    for slot, strat, title, desc, target_legs, max_unders in strategies[:max_coupons]:
        if strat == "SAFE_CORE":
            pool = [
                (
                    c.p_model * 1.35
                    + (c.confidence_score / 100.0) * 0.45
                    + min(0.08, c.devig_edge) * 0.90
                    + (0.05 if c.match.tier == 1 else 0.0)
                    + (0.025 if c.mbc == 1 else 0.0),
                    c,
                )
                for c in cands
                if (c.is_core or c.market_kind in ("FT_1X2", "FT_DC", "FT_OU", "HOME_OU", "AWAY_OU"))
                and c.p_model >= 0.58
                and 1.25 <= c.odds_iddaa <= 1.78
                and c.devig_edge >= -0.035
            ]
        elif strat == "BALANCED_MAIN":
            pool = [
                (
                    c.p_model * (c.confidence_score / 100.0) * (1.0 + min(0.10, c.devig_edge))
                    + (0.05 if c.match.tier == 1 else 0.0)
                    + (0.025 if c.mbc == 1 else 0.0),
                    c,
                )
                for c in cands
                if c.p_model >= 0.53 and 1.36 <= c.odds_iddaa <= 2.10 and c.devig_edge >= -0.035
            ]
        elif strat == "VALUE_HUNTER":
            pool = [
                (
                    min(0.12, c.devig_edge) * 2.2
                    + c.p_model * 0.85
                    + (c.confidence_score / 100.0) * 0.30
                    + (0.05 if c.match.tier == 1 else 0.0)
                    + (0.025 if c.mbc == 1 else 0.0),
                    c,
                )
                for c in cands
                if c.p_model >= 0.49 and 1.42 <= c.odds_iddaa <= 2.60 and 0.012 <= c.devig_edge <= 0.15
            ]
            if len({c.match.id for _, c in pool}) < 2:
                pool = [
                    (
                        min(0.12, c.devig_edge) * 1.8
                        + c.p_model * 0.85
                        + (0.05 if c.match.tier == 1 else 0.0)
                        + (0.025 if c.mbc == 1 else 0.0),
                        c,
                    )
                    for c in cands
                    if c.p_model >= 0.48 and 1.38 <= c.odds_iddaa <= 2.65 and c.devig_edge >= -0.015
                ]
        elif strat == "GOALS_TEMPO":
            pool = [
                (
                    c.p_model * 1.20
                    + min(0.09, c.devig_edge) * 0.90
                    + (c.confidence_score / 100.0) * 0.35
                    + (0.05 if c.match.tier == 1 else 0.0)
                    + (0.025 if c.mbc == 1 else 0.0),
                    c,
                )
                for c in cands
                if c.market_kind in GOAL_KINDS
                and not c.is_under
                and c.p_model >= 0.54
                and 1.34 <= c.odds_iddaa <= 2.15
            ]
        else:  # HIGH_ODDS_UPSIDE — Yüksek Güven 10+ Oran (5-8 high-confidence core picks, stop at >= 10.00)
            pool = [
                (
                    (c.confidence_score / 100.0) * 0.85
                    + c.p_model * 1.15
                    + min(0.10, c.devig_edge) * 1.35
                    + (0.06 if c.match.tier == 1 else 0.0)
                    + (0.025 if c.mbc == 1 else 0.0),
                    c,
                )
                for c in cands
                if c.market_kind in HIGH_CONF_ACCUMULATOR_KINDS
                and c.confidence_score >= 72
                and c.p_model >= 0.56
                and 1.28 <= c.odds_iddaa <= 1.98
                and c.devig_edge >= -0.038
            ]
            # Seçenek B graceful supplement on quiet bulletins: prioritize strict high-conf first, then logical picks
            if len({c.match.id for _, c in pool}) < 4:
                strict_ids = {c.match.id for _, c in pool}
                boosted = [(sc + 0.50, c) for sc, c in pool]
                extra = [
                    (
                        (c.confidence_score / 100.0) * 0.70
                        + c.p_model * 1.05
                        + min(0.10, c.devig_edge) * 1.10
                        + (0.05 if c.match.tier == 1 else 0.0),
                        c,
                    )
                    for c in cands
                    if c.match.id not in strict_ids
                    and c.market_kind in (HIGH_CONF_ACCUMULATOR_KINDS | HIGH_ODDS_LOGICAL_KINDS)
                    and c.p_model >= 0.48
                    and 1.25 <= c.odds_iddaa <= 2.50
                ]
                pool = boosted + extra

        # Graceful fallback within strictly logical candidates if strict filter pool is small
        if len({c.match.id for _, c in pool}) < 2:
            pool = [
                (
                    c.p_model * (c.confidence_score / 100.0) * (1.0 + min(0.08, c.devig_edge))
                    + (0.05 if c.match.tier == 1 else 0.0)
                    + (0.025 if c.mbc == 1 else 0.0),
                    c,
                )
                for c in cands
                if c.p_model >= 0.48 and (max_unders > 0 or not c.is_under)
            ]

        pool.sort(key=lambda x: x[0], reverse=True)
        if strat == "HIGH_ODDS_UPSIDE":
            chosen = _pick_high_conf_accumulator_legs(
                pool,
                target_min_odds=10.0,
                max_legs=min(8, n_avail),
                used_match_counts=used_match_counts,
                max_match_reuse=max_match_reuse,
                existing_signatures=existing_sigs,
                max_unders_allowed=max_unders,
            )
        else:
            chosen = _pick_legs(
                pool,
                target_legs=max(2, target_legs),
                used_match_counts=used_match_counts,
                max_match_reuse=max_match_reuse,
                existing_signatures=existing_sigs,
                max_unders_allowed=max_unders,
            )
            # If 2-leg pick was blocked purely by MBS=3 on a tiny slate, allow 3-leg fallback
            if len(chosen) < 2 and target_legs == 2 and n_avail >= 3:
                chosen = _pick_legs(
                    pool,
                    target_legs=3,
                    used_match_counts=used_match_counts,
                    max_match_reuse=max_match_reuse,
                    existing_signatures=existing_sigs,
                    max_unders_allowed=max_unders,
                )
        if len(chosen) < 2:
            continue

        sig = frozenset((c.match.id, c.market_key, c.line, c.pick) for c in chosen)
        existing_sigs.add(sig)
        for c in chosen:
            used_match_counts[c.match.id] = used_match_counts.get(c.match.id, 0) + 1
        drafts.append((slot, strat, title, desc, chosen))

    if not drafts:
        return [], "Yeni kombine turu için kriterleri sağlayan maç kombinasyonu bulunamadı"

    stakes = _allocate_compounding_stakes(drafts, available_balance_tl)
    coupons: list[CouponRecord] = []

    for (slot, strat, title, desc, chosen), stake in zip(drafts, stakes):
        total_odds = round(math.prod(c.odds_iddaa for c in chosen), 2)
        comb_prob = round(math.prod(c.p_model for c in chosen), 5)
        pot_payout = round(stake * total_odds, 2)

        legs = [
            CouponLeg(
                match_id=c.match.id,
                iddaa_event_id=c.match.iddaa_event_id,
                kickoff_utc=c.match.kickoff_utc,
                league_name=c.match.league_name,
                home_team=c.match.home_team,
                away_team=c.match.away_team,
                home_canonical_id=c.match.home_canonical_id,
                away_canonical_id=c.match.away_canonical_id,
                market_key=c.market_key,
                market_name=c.market_name,
                line=c.line,
                pick=c.pick,
                mbc=c.mbc,
                p_model=c.p_model,
                fair_odds=c.fair_odds,
                odds_iddaa=c.odds_iddaa,
                ev=c.ev,
                confidence_score=c.confidence_score,
                status="PENDING",
            )
            for c in sorted(chosen, key=lambda x: x.match.kickoff_utc)
        ]

        coupons.append(
            CouponRecord(
                coupon_id=f"R{round_id:03d}-K{slot}",
                round_id=round_id,
                slot=slot,
                strategy=strat,
                title=title,
                description=desc,
                created_at_utc=now_utc,
                status="PENDING",
                stake_tl=stake,
                initial_total_odds=total_odds,
                effective_total_odds=total_odds,
                combined_prob=comb_prob,
                potential_payout_tl=pot_payout,
                payout_tl=0.0,
                net_profit_tl=0.0,
                legs=legs,
            )
        )

    return coupons, None
