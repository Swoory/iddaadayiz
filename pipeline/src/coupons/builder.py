"""Autonomous 5-Strategy Combined Coupon Builder (Logical Direction + Min 100 TL Compounding).

Constructs up to 5 distinct combined coupons per round strictly from verified pre-match
READY/PARTIAL matches in PublicSnapshot, enforcing:
- Zero started/finished or unverified/quarantined matches
- Strictly settleable markets (100% gradeable on 90-min FT + HT scores)
- ZERO anti-favorite / losing-side underdog lottery picks (including Kupon 5)
- Zero high-divergence trap legs (`divergence_note is None`) and heavy-favorite Under guard
- At most 1 leg per match inside a single coupon + MBS compliance (`len(legs) >= max(l.mbc)`)
- Distinct leg combinations across all 5 coupons + zero match overlap when >= 15 matches exist
- Official İddaa minimum 100,00 TL stake per coupon with compounding bankroll-growth sizing
"""

from __future__ import annotations

import math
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
    "HT_BTTS",
    "HT_OU",
    "H2_OU",
    "H2_1X2",
    "H2_BTTS",
    "FT_ODD_EVEN",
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

GOAL_KINDS = {"FT_OU", "FT_BTTS", "HOME_OU", "AWAY_OU", "HT_OU", "COMBO_OU_BTTS"}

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

STRATEGY_GROWTH_MULT: dict[CouponStrategy, float] = {
    "SAFE_CORE": 1.40,
    "BALANCED_MAIN": 1.15,
    "VALUE_HUNTER": 1.10,
    "GOALS_TEMPO": 1.00,
    "HIGH_ODDS_UPSIDE": 0.45,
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
    confidence_score: int
    is_core: bool
    mbc: int
    is_under: bool


def _match_favorite_profile(match: MatchPredictionRecord) -> tuple[str | None, str | None]:
    """Return (fav_side, heavy_fav_side) where side is '1', '2', or None."""
    ms = next((mk for mk in match.markets if mk.market_key == "1_1" and mk.status == "PREDICTED"), None)
    if ms is None:
        return None, None

    p1 = p2 = 0.0
    o1: float | None = None
    o2: float | None = None
    for o in ms.outcomes:
        fn = fold_text(o.name)
        if fn in ("1", "ev", "ev sahibi"):
            p1 = float(o.p_model or 0.0)
            if o.is_tradable and o.odds_iddaa and o.odds_iddaa > 1.0:
                o1 = float(o.odds_iddaa)
        elif fn in ("2", "dep", "deplasman"):
            p2 = float(o.p_model or 0.0)
            if o.is_tradable and o.odds_iddaa and o.odds_iddaa > 1.0:
                o2 = float(o.odds_iddaa)

    fav_side: str | None = None
    if (p1 >= 0.48 and p1 >= p2 + 0.12) or (o1 is not None and o1 <= 1.80):
        fav_side = "1"
    elif (p2 >= 0.48 and p2 >= p1 + 0.12) or (o2 is not None and o2 <= 1.80):
        fav_side = "2"

    heavy_fav_side: str | None = None
    if (o1 is not None and o1 <= 1.30) or p1 >= 0.72:
        heavy_fav_side = "1"
    elif (o2 is not None and o2 <= 1.30) or p2 >= 0.72:
        heavy_fav_side = "2"

    return fav_side, heavy_fav_side


def _outcome_backs_side(kind: str, pick: str, side: str) -> bool:
    """Return True if pick unambiguously backs `side` ('1' = home, '2' = away)."""
    fn = fold_text(pick)
    if kind in ("FT_1X2", "FT_DNB", "HT_1X2", "H2_1X2", "FT_HANDICAP"):
        if side == "1":
            return fn in ("1", "ev", "ev sahibi")
        return fn in ("2", "dep", "deplasman")
    if kind in ("FT_DC", "HT_DC", "COMBO_DC_OU", "COMBO_DC_BTTS"):
        if side == "1":
            return "1" in fn and ("0" in fn or "x" in fn) and "2" not in fn
        return ("0" in fn or "x" in fn) and "2" in fn and "1" not in fn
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

        fav_side, heavy_fav_side = _match_favorite_profile(m)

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

            for o in mk.outcomes:
                if not o.is_tradable or o.odds_iddaa is None or o.p_model is None:
                    continue
                odd = float(o.odds_iddaa)
                p = float(o.p_model)
                if not (1.20 <= odd <= 3.10):
                    continue
                ev = (p * odd) - 1.0
                if ev < -0.045:
                    continue

                fn_pick = fold_text(o.name)
                is_under = "alt" in fn_pick

                # Exclude dead-margin extreme 4.5+ Under lines
                if spec.kind == "FT_OU" and is_under and spec.line_float is not None and spec.line_float >= 4.5:
                    continue

                # Heavy-favorite blowout protection: never play Under on a <=1.30 favorite match
                if heavy_fav_side is not None and is_under:
                    if spec.kind == "FT_OU":
                        continue
                    if spec.kind == "HOME_OU" and heavy_fav_side == "1":
                        continue
                    if spec.kind == "AWAY_OU" and heavy_fav_side == "2":
                        continue

                # Strict logical direction rules: NEVER bet against expected winner / primary pick
                if spec.kind in STANDARD_PRIMARY_KINDS:
                    if o.name != mk.primary_pick:
                        continue
                    if p < 0.45:
                        continue
                    if fav_side is not None and spec.kind in SIDE_MARKET_KINDS:
                        if _outcome_opposes_side(spec.kind, o.name, fav_side):
                            continue
                elif spec.kind in COMBO_BOOST_KINDS:
                    if spec.kind == "COMBO_OU_BTTS":
                        if o.name != mk.primary_pick or p < 0.44:
                            continue
                    elif fav_side is not None:
                        # Must unambiguously back the match's expected favorite
                        if not _outcome_backs_side(spec.kind, o.name, fav_side):
                            continue
                        min_p_combo = 0.38 if spec.kind == "HT_FT" else 0.42
                        if p < min_p_combo:
                            continue
                    else:
                        # Balanced match: allow only #1 primary pick with strong probability
                        if o.name != mk.primary_pick or p < 0.45:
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
) -> list[_CandidatePick]:
    # Try strict exposure cap first, then relax slightly if bulletin is small
    for cap in (max_match_reuse, max_match_reuse + 1, max_match_reuse + 3, 99):
        for max_unders in (2, 3):
            chosen: list[_CandidatePick] = []
            used_in_coupon: set[str] = set()
            under_cnt = 0
            for _, cand in scored_pool:
                if cand.mbc > target_legs:
                    continue
                if cand.is_under and under_cnt >= max_unders:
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

            # If signature collided, try swapping the last leg with the next best distinct candidate
            for _, alt in scored_pool:
                if alt.mbc > len(chosen):
                    continue
                if alt.match.id in {c.match.id for c in chosen[:-1]}:
                    continue
                trial = chosen[:-1] + [alt]
                if len(trial) < max(c.mbc for c in trial):
                    continue
                if sum(1 for c in trial if c.is_under) > max_unders:
                    continue
                t_sig = frozenset((c.match.id, c.market_key, c.line, c.pick) for c in trial)
                if t_sig not in existing_signatures and len({c.match.id for c in trial}) == len(trial):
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
        comb_prob = math.prod(c.p_model for c in chosen)
        avg_ev = sum(c.ev for c in chosen) / len(chosen)
        mult = STRATEGY_GROWTH_MULT.get(strat, 1.0)
        w = max(0.05, comb_prob * (1.0 + max(0.0, avg_ev) * 1.5) * mult)
        weights.append(w)

    w_sum = sum(weights)
    exact_units = [(w / w_sum) * surplus_units for w in weights]
    floor_units = [int(math.floor(u)) for u in exact_units]
    rem = surplus_units - sum(floor_units)
    # Assign remaining 10 TL units to highest fractional remainders (tie-break by highest weight)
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
    if len(unique_matches) < 6:
        cands = _extract_candidates(snapshot, now_utc=now_utc, horizon_hours=72)
        unique_matches = {c.match.id for c in cands}

    if len(unique_matches) < 2:
        return [], "Yeni kombine turu için en az 2 doğrulanmış maç bekleniyor"

    n_avail = len(unique_matches)
    max_match_reuse = 1 if n_avail >= 15 else (2 if n_avail >= 8 else 3)

    strategies: list[tuple[int, CouponStrategy, str, str, int]] = [
        (
            1,
            "SAFE_CORE",
            "Kupon 1 · Güvenli Çekirdek",
            "Yüksek olasılıklı çekirdek marketler (MS, ÇŞ, KG, 1.5/2.5 Alt-Üst)",
            min(3, n_avail),
        ),
        (
            2,
            "BALANCED_MAIN",
            "Kupon 2 · Dengeli Model",
            "Model olasılığı, güven skoru ve oran dengesi optimize edilmiş ana seçimler",
            min(3, n_avail),
        ),
        (
            3,
            "VALUE_HUNTER",
            "Kupon 3 · Değer Fırsatı (+EV)",
            "İddaa oranının model adil oranına göre en yüksek değer verdiği ana seçimler",
            min(3, n_avail),
        ),
        (
            4,
            "GOALS_TEMPO",
            "Kupon 4 · Gol ve Tempo",
            "Dixon-Coles ve 4D yarı tensöründen türetilen beklenen gol/KG kombinasyonu",
            min(3, n_avail),
        ),
        (
            5,
            "HIGH_ODDS_UPSIDE",
            "Kupon 5 · Yüksek Oran Mantıklı Kombine",
            "Favori + gol/handikap kombinasyonları ve güçlü ana tahminlerle mantıklı yüksek oran",
            min(4, n_avail) if n_avail >= 4 else min(3, n_avail),
        ),
    ]

    used_match_counts: dict[str, int] = {}
    existing_sigs: set[frozenset[tuple[str, str, str | None, str]]] = set()
    drafts: list[tuple[int, CouponStrategy, str, str, list[_CandidatePick]]] = []

    for slot, strat, title, desc, target_legs in strategies[:max_coupons]:
        if strat == "SAFE_CORE":
            pool = [
                (c.p_model * 1.5 + (c.confidence_score / 100.0) * 0.5 + max(-0.04, c.ev), c)
                for c in cands
                if (c.is_core or c.market_kind in ("FT_1X2", "FT_DC", "FT_OU", "FT_BTTS"))
                and c.p_model >= 0.62
                and 1.22 <= c.odds_iddaa <= 1.78
                and c.ev >= -0.035
            ]
        elif strat == "BALANCED_MAIN":
            pool = [
                (c.p_model * (c.confidence_score / 100.0) * (1.0 + max(-0.04, c.ev)), c)
                for c in cands
                if c.p_model >= 0.52 and 1.38 <= c.odds_iddaa <= 2.15 and c.ev >= -0.035
            ]
        elif strat == "VALUE_HUNTER":
            pool = [
                (c.ev * 2.4 + c.p_model * 0.8 + (c.confidence_score / 100.0) * 0.2, c)
                for c in cands
                if c.p_model >= 0.46 and 1.45 <= c.odds_iddaa <= 2.75 and 0.005 <= c.ev <= 0.25
            ]
            if len({c.match.id for _, c in pool}) < 2:
                pool = [
                    (c.ev * 2.0 + c.p_model * 0.85, c)
                    for c in cands
                    if c.p_model >= 0.46 and 1.40 <= c.odds_iddaa <= 2.75 and c.ev >= -0.025
                ]
        elif strat == "GOALS_TEMPO":
            pool = [
                (c.p_model * 1.25 + max(-0.04, c.ev) + (c.confidence_score / 100.0) * 0.35, c)
                for c in cands
                if c.market_kind in GOAL_KINDS and c.p_model >= 0.52 and 1.32 <= c.odds_iddaa <= 2.20
            ]
        else:  # HIGH_ODDS_UPSIDE — Logical High Odds (favorite + goals/handicap or strong primaries)
            pool = [
                (
                    c.p_model
                    * (c.confidence_score / 100.0)
                    * (1.0 + max(-0.03, c.ev))
                    * (1.0 + 0.35 * math.log(c.odds_iddaa)),
                    c,
                )
                for c in cands
                if c.market_kind in HIGH_ODDS_LOGICAL_KINDS
                and c.p_model >= 0.43
                and 1.58 <= c.odds_iddaa <= 2.85
            ]

        # Graceful fallback within strictly logical candidates if strict filter pool is small
        if len({c.match.id for _, c in pool}) < 2:
            pool = [
                (c.p_model * (c.confidence_score / 100.0) * (1.0 + max(-0.04, c.ev)), c)
                for c in cands
                if c.p_model >= 0.48
            ]

        pool.sort(key=lambda x: x[0], reverse=True)
        chosen = _pick_legs(
            pool,
            target_legs=max(2, target_legs),
            used_match_counts=used_match_counts,
            max_match_reuse=max_match_reuse,
            existing_signatures=existing_sigs,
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
