"""Autonomous 5-Strategy Combined Coupon Builder.

Constructs 5 distinct combined coupons per round strictly from verified pre-match
READY/PARTIAL matches in PublicSnapshot, enforcing:
- Zero started/finished or unverified/quarantined matches
- Strictly settleable markets (100% gradeable on 90-min FT + HT scores)
- At most 1 leg per match inside a single coupon
- MBS compliance (`len(legs) >= max(l.mbc)`)
- Distinct leg combinations across all 5 coupons + match exposure cap
- Proportional risk staking (12% of current available bankroll split across the 5 strategies)
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta

from src.coupons.settle import SETTLEABLE_MARKET_KINDS
from src.markets.parser import classify_iddaa_market
from src.verify.schemas import (
    CouponLeg,
    CouponRecord,
    CouponStrategy,
    IddaaMarket,
    MatchPredictionRecord,
    PublicSnapshot,
)


@dataclass
class _CandidatePick:
    match: MatchPredictionRecord
    market_key: str
    market_name: str
    market_kind: str
    line: str | None
    pick: str
    p_model: float
    fair_odds: float
    odds_iddaa: float
    ev: float
    confidence_score: int
    is_core: bool
    mbc: int


GOAL_KINDS = {"FT_OU", "FT_BTTS", "HOME_OU", "AWAY_OU", "HT_OU", "COMBO_OU_BTTS"}
COMBO_HIGH_KINDS = {"COMBO_1X2_OU", "COMBO_1X2_BTTS", "COMBO_OU_BTTS", "FT_HANDICAP", "HT_FT", "FT_1X2"}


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

        for mk in m.markets:
            if mk.status != "PREDICTED" or mk.confidence_score is None:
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
                if not (1.14 <= odd <= 5.80) or p < 0.28:
                    continue
                ev = (p * odd) - 1.0
                cands.append(
                    _CandidatePick(
                        match=m,
                        market_key=mk.market_key,
                        market_name=mk.market_name,
                        market_kind=spec.kind,
                        line=mk.line,
                        pick=o.name,
                        p_model=round(p, 5),
                        fair_odds=round(1.0 / p, 2),
                        odds_iddaa=round(odd, 2),
                        ev=round(ev, 4),
                        confidence_score=int(mk.confidence_score),
                        is_core=bool(mk.is_core_market),
                        mbc=max(1, int(mk.mbc)),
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
    # Try strict exposure cap first, then relax cap slightly if bulletin is small
    for cap in (max_match_reuse, max_match_reuse + 2, 99):
        chosen: list[_CandidatePick] = []
        used_in_coupon: set[str] = set()
        for _, cand in scored_pool:
            if cand.mbc > target_legs:
                continue
            mid = cand.match.id
            if mid in used_in_coupon:
                continue
            if used_match_counts.get(mid, 0) >= cap:
                continue
            chosen.append(cand)
            used_in_coupon.add(mid)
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
            t_sig = frozenset((c.match.id, c.market_key, c.line, c.pick) for c in trial)
            if t_sig not in existing_signatures and len({c.match.id for c in trial}) == len(trial):
                return trial
    return []


def build_five_combined_coupons(
    snapshot: PublicSnapshot,
    *,
    round_id: int,
    available_balance_tl: float,
    now_utc: datetime,
) -> tuple[list[CouponRecord], str | None]:
    """Build 5 distinct combined coupons for a new round from available_balance_tl."""
    if available_balance_tl < 5.0:
        return [], "Kullanılabilir kasa 5,00 TL altında olduğu için yeni kupon açılmadı"

    # Prefer matches within 48h so rounds settle promptly; expand to 72h if quiet midweek
    cands = _extract_candidates(snapshot, now_utc=now_utc, horizon_hours=48)
    unique_matches = {c.match.id for c in cands}
    if len(unique_matches) < 5:
        cands = _extract_candidates(snapshot, now_utc=now_utc, horizon_hours=72)
        unique_matches = {c.match.id for c in cands}

    if len(unique_matches) < 2:
        return [], "Yeni kombine turu için en az 2 doğrulanmış maç bekleniyor"

    max_match_reuse = 2 if len(unique_matches) >= 8 else (3 if len(unique_matches) >= 5 else 5)
    # Cap leg count cleanly to available unique matches
    n_avail = len(unique_matches)

    strategies: list[tuple[int, CouponStrategy, str, str, float, int]] = [
        (
            1,
            "SAFE_CORE",
            "Kupon 1 · Güvenli Çekirdek",
            "Yüksek olasılıklı çekirdek marketler (MS, ÇŞ, KG, 2.5 Alt/Üst)",
            0.035,
            min(3, n_avail),
        ),
        (
            2,
            "BALANCED_MAIN",
            "Kupon 2 · Dengeli Model",
            "Model olasılığı, güven skoru ve oran dengesi optimize edilmiş kombine",
            0.025,
            min(3, n_avail),
        ),
        (
            3,
            "VALUE_HUNTER",
            "Kupon 3 · Değer Fırsatı (+EV)",
            "İddaa oranının model adil oranına göre en yüksek değer verdiği seçimler",
            0.025,
            min(3, n_avail),
        ),
        (
            4,
            "GOALS_TEMPO",
            "Kupon 4 · Gol ve Tempo",
            "Dixon-Coles ve 4D yarı tensöründen türetilen gol/KG kombinasyonu",
            0.020,
            min(3, n_avail),
        ),
        (
            5,
            "HIGH_ODDS_UPSIDE",
            "Kupon 5 · Yüksek Oran Sürpriz",
            "Düşük payla yüksek getiri hedefleyen handikap, kombine ve MS seçimleri",
            0.015,
            min(4, n_avail),
        ),
    ]

    used_match_counts: dict[str, int] = {}
    existing_sigs: set[frozenset[tuple[str, str, str | None, str]]] = set()
    coupons: list[CouponRecord] = []
    remaining_cash = available_balance_tl

    for slot, strat, title, desc, alloc_pct, target_legs in strategies:
        if strat == "SAFE_CORE":
            pool = [
                (c.p_model * 1.4 + (c.confidence_score / 100.0) * 0.5 + max(-0.08, c.ev), c)
                for c in cands
                if (c.is_core or c.market_kind in ("FT_1X2", "FT_DC", "FT_OU", "FT_BTTS"))
                and c.p_model >= 0.50
                and 1.16 <= c.odds_iddaa <= 2.25
            ]
        elif strat == "BALANCED_MAIN":
            pool = [
                (c.p_model * (c.confidence_score / 100.0) * (1.0 + max(-0.10, c.ev)), c)
                for c in cands
                if c.p_model >= 0.44 and 1.35 <= c.odds_iddaa <= 2.75
            ]
        elif strat == "VALUE_HUNTER":
            pool = [
                (c.ev * 2.5 + c.p_model * 0.65, c)
                for c in cands
                if c.p_model >= 0.36 and 1.45 <= c.odds_iddaa <= 3.80
            ]
        elif strat == "GOALS_TEMPO":
            pool = [
                (c.p_model * 1.2 + max(-0.08, c.ev) + (c.confidence_score / 100.0) * 0.3, c)
                for c in cands
                if c.market_kind in GOAL_KINDS and c.p_model >= 0.45 and 1.28 <= c.odds_iddaa <= 2.65
            ]
        else:  # HIGH_ODDS_UPSIDE
            pool = [
                (c.p_model * (1.0 + max(-0.05, c.ev) * 1.8) * math.log(c.odds_iddaa), c)
                for c in cands
                if c.market_kind in COMBO_HIGH_KINDS and c.p_model >= 0.30 and 1.75 <= c.odds_iddaa <= 5.20
            ]

        # Graceful fallback if strict filter pool is too small on a quiet day
        if len({c.match.id for _, c in pool}) < 2:
            pool = [(c.p_model * (1.0 + max(-0.10, c.ev)), c) for c in cands]

        pool.sort(key=lambda x: x[0], reverse=True)
        # Keep only best candidate per (match, market, pick) and best per match inside this strategy's ranked list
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

        raw_stake = round(available_balance_tl * alloc_pct, 2)
        stake = max(1.0, min(raw_stake, round(remaining_cash, 2)))
        if stake < 1.0:
            continue
        remaining_cash = round(remaining_cash - stake, 2)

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
