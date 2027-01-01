"""Deterministic 90-minute FT & HT coupon leg settlement (official İddaa VOID=1.00 rules)."""

from __future__ import annotations

import math
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from src.markets.parser import classify_iddaa_market
from src.resolution.normalizer import fold_text
from src.verify.schemas import CachedMatch, CouponLeg, CouponRecord, IddaaMarket, LegStatus

SETTLEABLE_MARKET_KINDS = {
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
    "HT_FT",
    "FT_ODD_EVEN",
    "FT_HANDICAP",
    "COMBO_1X2_OU",
    "COMBO_1X2_BTTS",
    "COMBO_OU_BTTS",
    "COMBO_DC_OU",
    "COMBO_DC_BTTS",
}

NEEDS_HT_KINDS = {"HT_1X2", "HT_DC", "HT_BTTS", "HT_OU", "H2_OU", "H2_1X2", "H2_BTTS", "HT_FT"}


def _eval_side_1x2(pick: str, g_home: int, g_away: int) -> bool | None:
    fn = fold_text(pick)
    if fn in ("1", "ev", "ev sahibi", "ms 1"):
        return g_home > g_away
    if fn in ("0", "x", "beraberlik", "esit", "ms 0", "ms x"):
        return g_home == g_away
    if fn in ("2", "dep", "deplasman", "ms 2"):
        return g_home < g_away
    return None


def _eval_dc(pick: str, g_home: int, g_away: int) -> bool | None:
    folded = fold_text(pick)
    dc_part = re.sub(r"\s+ve\s+(?:[0-9\s]+)?(?:alt|ust|var|yok|evet|hayir).*$", "", folded).strip()
    has_1 = "1" in dc_part
    has_x = ("0" in dc_part) or ("x" in dc_part)
    has_2 = "2" in dc_part
    if has_1 and has_x and not has_2:
        return g_home >= g_away
    if has_1 and has_2 and not has_x:
        return g_home != g_away
    if has_x and has_2 and not has_1:
        return g_home <= g_away
    return None


def _eval_ou(pick: str, total: float, line: float) -> bool | None:
    fn = fold_text(pick)
    if "ust" in fn:
        return total > line
    if "alt" in fn:
        return total < line
    return None


def _eval_btts(pick: str, g_home: int, g_away: int) -> bool | None:
    btts = (g_home >= 1) and (g_away >= 1)
    fn = fold_text(pick)
    if fn in ("var", "evet", "kg var"):
        return btts
    if fn in ("yok", "hayir", "kg yok"):
        return not btts
    return None


def grade_leg_on_scores(
    leg: CouponLeg,
    *,
    ft_home: int,
    ft_away: int,
    ht_home: int | None = None,
    ht_away: int | None = None,
) -> tuple[LegStatus | None, str | None]:
    """Deterministically evaluate a CouponLeg on 90-min FT (+ HT if needed).

    Returns (LegStatus, turkish_note) or (None, None) if HT score is still needed.
    """
    dummy = IddaaMarket(
        market_id=0,
        market_type=0,
        market_subtype=0,
        market_key=leg.market_key,
        name=leg.market_name,
        line=leg.line,
        outcomes=[],
    )
    spec = classify_iddaa_market(dummy)
    kind = spec.kind
    line = spec.line_float

    if kind in NEEDS_HT_KINDS and (ht_home is None or ht_away is None):
        return None, None

    h2_h = (ft_home - ht_home) if ht_home is not None else 0
    h2_a = (ft_away - ht_away) if ht_away is not None else 0
    hit: bool | None = None

    if kind == "FT_1X2":
        hit = _eval_side_1x2(leg.pick, ft_home, ft_away)
    elif kind == "FT_DC":
        hit = _eval_dc(leg.pick, ft_home, ft_away)
    elif kind == "FT_DNB":
        if ft_home == ft_away:
            return "VOID", "Beraberlikte iade — Oran 1.00"
        hit = _eval_side_1x2(leg.pick, ft_home, ft_away)
    elif kind == "FT_BTTS":
        hit = _eval_btts(leg.pick, ft_home, ft_away)
    elif kind == "FT_OU" and line is not None:
        if abs((ft_home + ft_away) - line) < 1e-9:
            return "VOID", f"Tam sınır iadesi (1.00) — 90 dk: {ft_home}-{ft_away}"
        hit = _eval_ou(leg.pick, ft_home + ft_away, line)
    elif kind == "HOME_OU" and line is not None:
        if abs(ft_home - line) < 1e-9:
            return "VOID", f"Tam sınır iadesi (1.00) — 90 dk: {ft_home}-{ft_away}"
        hit = _eval_ou(leg.pick, ft_home, line)
    elif kind == "AWAY_OU" and line is not None:
        if abs(ft_away - line) < 1e-9:
            return "VOID", f"Tam sınır iadesi (1.00) — 90 dk: {ft_home}-{ft_away}"
        hit = _eval_ou(leg.pick, ft_away, line)
    elif kind == "HT_1X2" and ht_home is not None and ht_away is not None:
        hit = _eval_side_1x2(leg.pick, ht_home, ht_away)
    elif kind == "HT_DC" and ht_home is not None and ht_away is not None:
        hit = _eval_dc(leg.pick, ht_home, ht_away)
    elif kind == "HT_BTTS" and ht_home is not None and ht_away is not None:
        hit = _eval_btts(leg.pick, ht_home, ht_away)
    elif kind == "HT_OU" and line is not None and ht_home is not None and ht_away is not None:
        if abs((ht_home + ht_away) - line) < 1e-9:
            return "VOID", f"Tam sınır iadesi (1.00) — İY: {ht_home}-{ht_away}"
        hit = _eval_ou(leg.pick, ht_home + ht_away, line)
    elif kind == "H2_1X2":
        hit = _eval_side_1x2(leg.pick, h2_h, h2_a)
    elif kind == "H2_BTTS":
        hit = _eval_btts(leg.pick, h2_h, h2_a)
    elif kind == "H2_OU" and line is not None:
        if abs((h2_h + h2_a) - line) < 1e-9:
            return "VOID", f"Tam sınır iadesi (1.00) — 2Y: {h2_h}-{h2_a}"
        hit = _eval_ou(leg.pick, h2_h + h2_a, line)
    elif kind == "HT_FT" and ht_home is not None and ht_away is not None:
        m = re.match(r"^\s*([102xX])\s*[/\-]\s*([102xX])\s*$", leg.pick)
        if m:
            ht_ok = _eval_side_1x2(m.group(1), ht_home, ht_away)
            ft_ok = _eval_side_1x2(m.group(2), ft_home, ft_away)
            if ht_ok is not None and ft_ok is not None:
                hit = ht_ok and ft_ok
    elif kind == "FT_ODD_EVEN":
        is_odd = ((ft_home + ft_away) % 2) == 1
        fn = fold_text(leg.pick)
        hit = is_odd if "tek" in fn else (not is_odd if "cift" in fn else None)
    elif kind == "FT_HANDICAP" and spec.handicap_home_adj is not None:
        adj_h = ft_home + spec.handicap_home_adj
        fn = fold_text(leg.pick)
        is_asian = "asya" in fold_text(leg.market_name)
        if is_asian and abs(adj_h - ft_away) < 1e-6 and fn not in ("0", "x", "beraberlik"):
            return "VOID", f"Asya handikap eşitlik iadesi (1.00) — 90 dk: {ft_home}-{ft_away}"
        if fn in ("1", "ev", "ev sahibi"):
            hit = adj_h > ft_away
        elif fn in ("0", "x", "beraberlik"):
            hit = abs(adj_h - ft_away) < 1e-6
        elif fn in ("2", "dep", "deplasman"):
            hit = adj_h < ft_away
    elif kind == "COMBO_1X2_OU" and line is not None:
        fn = fold_text(leg.pick)
        side = "1" if fn.startswith("1") else ("0" if fn.startswith("0") or fn.startswith("x") else ("2" if fn.startswith("2") else None))
        if side:
            s_ok = _eval_side_1x2(side, ft_home, ft_away)
            o_ok = _eval_ou(fn, ft_home + ft_away, line)
            if s_ok is not None and o_ok is not None:
                hit = s_ok and o_ok
    elif kind == "COMBO_1X2_BTTS":
        fn = fold_text(leg.pick)
        side = "1" if fn.startswith("1") else ("0" if fn.startswith("0") or fn.startswith("x") else ("2" if fn.startswith("2") else None))
        if side:
            s_ok = _eval_side_1x2(side, ft_home, ft_away)
            b_ok = _eval_btts("var" if ("var" in fn or "evet" in fn) else "yok", ft_home, ft_away)
            if s_ok is not None and b_ok is not None:
                hit = s_ok and b_ok
    elif kind == "COMBO_OU_BTTS" and line is not None:
        fn = fold_text(leg.pick)
        o_ok = _eval_ou(fn, ft_home + ft_away, line)
        b_ok = _eval_btts("var" if ("var" in fn or "evet" in fn) else "yok", ft_home, ft_away)
        if o_ok is not None and b_ok is not None:
            hit = o_ok and b_ok
    elif kind == "COMBO_DC_OU" and line is not None:
        fn = fold_text(leg.pick)
        d_ok = _eval_dc(fn, ft_home, ft_away)
        o_ok = _eval_ou(fn, ft_home + ft_away, line)
        if d_ok is not None and o_ok is not None:
            hit = d_ok and o_ok
    elif kind == "COMBO_DC_BTTS":
        fn = fold_text(leg.pick)
        d_ok = _eval_dc(fn, ft_home, ft_away)
        b_ok = _eval_btts("var" if ("var" in fn or "evet" in fn) else "yok", ft_home, ft_away)
        if d_ok is not None and b_ok is not None:
            hit = d_ok and b_ok

    if hit is None:
        return None, None
    return ("WON" if hit else "LOST"), f"90 dk: {ft_home}-{ft_away}"


def settle_coupon(
    coupon: CouponRecord,
    cached_matches: list[CachedMatch],
    espn_id_to_canonical: dict[str, str],
    *,
    now_utc: datetime,
) -> tuple[CouponRecord, bool]:
    """Update legs and finalize coupon if all legs have settled.

    Returns (updated_coupon, newly_finalized).
    """
    if coupon.status != "PENDING":
        return coupon, False

    by_pair: dict[tuple[str, str], list[CachedMatch]] = defaultdict(list)
    for cm in cached_matches:
        hc = espn_id_to_canonical.get(cm.home_team_id.replace("espn:", ""))
        ac = espn_id_to_canonical.get(cm.away_team_id.replace("espn:", ""))
        if hc and ac:
            by_pair[(hc, ac)].append(cm)

    updated_legs: list[CouponLeg] = []
    for leg in coupon.legs:
        if leg.status != "PENDING":
            updated_legs.append(leg)
            continue

        if leg.kickoff_utc + timedelta(hours=2) > now_utc:
            updated_legs.append(leg)
            continue

        matched_cm: CachedMatch | None = None
        if leg.home_canonical_id and leg.away_canonical_id:
            for cm in by_pair.get((leg.home_canonical_id, leg.away_canonical_id), []):
                if abs((cm.kickoff_utc - leg.kickoff_utc).total_seconds()) <= 48 * 3600:
                    matched_cm = cm
                    break

        if matched_cm is None:
            if now_utc - leg.kickoff_utc > timedelta(hours=48):
                updated_legs.append(
                    leg.model_copy(
                        update={
                            "status": "VOID",
                            "settled_at_utc": now_utc,
                            "settlement_note": "48 saat içinde 90 dk sonuç doğrulanamadı — İade (1.00)",
                        }
                    )
                )
            else:
                updated_legs.append(leg)
            continue

        if (
            matched_cm.status in ("POSTPONED", "CANCELLED", "ABANDONED", "AWARDED")
            or matched_cm.is_awarded
            or matched_cm.is_abandoned
        ):
            updated_legs.append(
                leg.model_copy(
                    update={
                        "status": "VOID",
                        "settled_at_utc": now_utc,
                        "settlement_note": f"Maç {matched_cm.status} — Oran 1.00 (İade)",
                    }
                )
            )
            continue

        if matched_cm.status == "FINISHED" and matched_cm.ft_home is not None and matched_cm.ft_away is not None:
            new_st, note = grade_leg_on_scores(
                leg,
                ft_home=int(matched_cm.ft_home),
                ft_away=int(matched_cm.ft_away),
                ht_home=int(matched_cm.ht_home) if matched_cm.ht_home is not None else None,
                ht_away=int(matched_cm.ht_away) if matched_cm.ht_away is not None else None,
            )
            if new_st is not None:
                ht_str = (
                    f"{matched_cm.ht_home}-{matched_cm.ht_away}"
                    if (matched_cm.ht_home is not None and matched_cm.ht_away is not None)
                    else None
                )
                updated_legs.append(
                    leg.model_copy(
                        update={
                            "status": new_st,
                            "settled_at_utc": now_utc,
                            "ft_score": f"{matched_cm.ft_home}-{matched_cm.ft_away}",
                            "ht_score": ht_str,
                            "settlement_note": note,
                        }
                    )
                )
                continue

        updated_legs.append(leg)

    # Recompute effective total odds (VOID legs become 1.00 multiplier per official İddaa rules)
    non_void_odds = [l.odds_iddaa for l in updated_legs if l.status != "VOID"]
    eff_odds = round(math.prod(non_void_odds), 2) if non_void_odds else 1.0
    pot_payout = round(coupon.stake_tl * eff_odds, 2)

    all_settled = all(l.status != "PENDING" for l in updated_legs)
    if not all_settled:
        return (
            coupon.model_copy(
                update={
                    "legs": updated_legs,
                    "effective_total_odds": eff_odds,
                    "potential_payout_tl": pot_payout,
                }
            ),
            False,
        )

    # Finalize coupon
    if any(l.status == "LOST" for l in updated_legs):
        return (
            coupon.model_copy(
                update={
                    "legs": updated_legs,
                    "status": "LOST",
                    "settled_at_utc": now_utc,
                    "effective_total_odds": eff_odds,
                    "potential_payout_tl": pot_payout,
                    "payout_tl": 0.0,
                    "net_profit_tl": round(-coupon.stake_tl, 2),
                }
            ),
            True,
        )

    if all(l.status == "VOID" for l in updated_legs):
        return (
            coupon.model_copy(
                update={
                    "legs": updated_legs,
                    "status": "VOID",
                    "settled_at_utc": now_utc,
                    "effective_total_odds": 1.0,
                    "potential_payout_tl": coupon.stake_tl,
                    "payout_tl": coupon.stake_tl,
                    "net_profit_tl": 0.0,
                }
            ),
            True,
        )

    payout = round(coupon.stake_tl * eff_odds, 2)
    return (
        coupon.model_copy(
            update={
                "legs": updated_legs,
                "status": "WON",
                "settled_at_utc": now_utc,
                "effective_total_odds": eff_odds,
                "potential_payout_tl": payout,
                "payout_tl": payout,
                "net_profit_tl": round(payout - coupon.stake_tl, 2),
            }
        ),
        True,
    )
