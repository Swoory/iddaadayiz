"""Exact joint-distribution market derivation for all iddaa.com football markets.

Every score/half/combo market is summed directly from the single coherent 4D tensor `P_4D`
(guaranteeing exact ±0.0001 partition sums and P(HT > FT) == 0.0).
Sub-statistic markets (corners, cards) use independent CountPairModel instances and lock
cleanly ONLY when their own verified box-score sample is < 3.
"""

from __future__ import annotations

import re
from typing import Any

import numpy as np

from src.markets.ev_confidence import build_market_summary_metrics
from src.markets.parser import (
    LOCKED_NO_DATA_REASON,
    UNMAPPED_REASON,
    ParsedMarketSpec,
    classify_iddaa_market,
)
from src.models.corners_cards import CountPairModel, SubStatModels
from src.models.halves import JointHalfDistribution
from src.resolution.normalizer import fold_text
from src.verify.schemas import IddaaMarket, MarketOutcomePrediction, MarketPrediction

N = 11
H_IDX, A_IDX = np.meshgrid(np.arange(N), np.arange(N), indexing="ij")
H1_I, A1_I, H2_I, A2_I = np.meshgrid(
    np.arange(N), np.arange(N), np.arange(N), np.arange(N), indexing="ij"
)
FT_H = H1_I + H2_I
FT_A = A1_I + A2_I


def _prob_2d(mat: np.ndarray, mask: np.ndarray) -> float:
    return float(mat[mask].sum())


def _prob_4d(p4: np.ndarray, mask: np.ndarray) -> float:
    return float(p4[mask].sum())


def _count_ou(model: CountPairModel, line: float, mode: str) -> tuple[float, float]:
    n = model.p_joint.shape[0]
    hi, ai = np.meshgrid(np.arange(n), np.arange(n), indexing="ij")
    if mode == "TOTAL":
        vals = hi + ai
    elif mode == "HOME":
        vals = hi
    else:
        vals = ai
    p_under = float(model.p_joint[vals < line].sum())
    p_over = float(model.p_joint[vals > line].sum())
    s = p_under + p_over
    if s > 0:
        p_under /= s
        p_over /= s
    return p_under, p_over


def _map_1x2_label(name: str) -> str | None:
    fn = fold_text(name)
    if fn in ("1", "ev", "ev sahibi", "ms 1"):
        return "1"
    if fn in ("0", "x", "beraberlik", "esit", "ms 0", "ms x"):
        return "X"
    if fn in ("2", "dep", "deplasman", "ms 2"):
        return "2"
    return None


def _parse_dc_code(raw_name: str) -> str | None:
    """Parse Double Chance prefix while preserving '1 ve 0' and stripping combo suffixes ('ve 2.5 Üst' / 've Var')."""
    folded = fold_text(raw_name)
    dc_part = re.sub(r"\s+ve\s+(?:[0-9\s]+)?(?:alt|ust|var|yok|evet|hayir).*$", "", folded).strip()
    has_1 = "1" in dc_part
    has_x = ("0" in dc_part) or ("x" in dc_part)
    has_2 = "2" in dc_part
    if has_1 and has_x and not has_2:
        return "1X"
    if has_1 and has_2 and not has_x:
        return "12"
    if has_x and has_2 and not has_1:
        return "X2"
    return None


def _derive_probabilities(
    spec: ParsedMarketSpec,
    market: IddaaMarket,
    joint: JointHalfDistribution,
    substats: SubStatModels,
) -> tuple[dict[str, float] | None, str | None]:
    """Return ({outcome_name: prob}, extra_rationale) or (None, lock_reason)."""
    p_ft = joint.p_ft
    p_ht = joint.p_ht
    p_2h = joint.p_2h
    p4 = joint.p_4d
    kind = spec.kind
    line = spec.line_float

    probs: dict[str, float] = {}

    if kind == "FT_1X2":
        p1 = _prob_2d(p_ft, H_IDX > A_IDX)
        px = _prob_2d(p_ft, H_IDX == A_IDX)
        p2 = _prob_2d(p_ft, H_IDX < A_IDX)
        lookup = {"1": p1, "X": px, "2": p2}
        for o in market.outcomes:
            code = _map_1x2_label(o.name)
            if code:
                probs[o.name] = lookup[code]
        return (probs if len(probs) == len(market.outcomes) else None), None

    if kind == "FT_DC":
        p1 = _prob_2d(p_ft, H_IDX > A_IDX)
        px = _prob_2d(p_ft, H_IDX == A_IDX)
        p2 = _prob_2d(p_ft, H_IDX < A_IDX)
        dc_lookup = {"1X": p1 + px, "12": p1 + p2, "X2": px + p2}
        for o in market.outcomes:
            code = _parse_dc_code(o.name)
            if code:
                probs[o.name] = dc_lookup[code]
        return (probs if len(probs) == len(market.outcomes) else None), None

    if kind == "FT_DNB":
        p1 = _prob_2d(p_ft, H_IDX > A_IDX)
        p2 = _prob_2d(p_ft, H_IDX < A_IDX)
        denom = max(1e-9, p1 + p2)
        for o in market.outcomes:
            code = _map_1x2_label(o.name)
            if code == "1":
                probs[o.name] = p1 / denom
            elif code == "2":
                probs[o.name] = p2 / denom
        return (probs if len(probs) == len(market.outcomes) else None), None

    if kind == "FT_BTTS":
        p_yes = _prob_2d(p_ft, (H_IDX >= 1) & (A_IDX >= 1))
        p_no = 1.0 - p_yes
        for o in market.outcomes:
            fn = fold_text(o.name)
            if fn in ("var", "evet", "kg var"):
                probs[o.name] = p_yes
            elif fn in ("yok", "hayir", "kg yok"):
                probs[o.name] = p_no
        return (probs if len(probs) == len(market.outcomes) else None), None

    if kind in ("FT_OU", "HOME_OU", "AWAY_OU", "HT_OU", "H2_OU", "HT_HOME_OU", "HT_AWAY_OU") and line is not None:
        mat = p_ft if kind in ("FT_OU", "HOME_OU", "AWAY_OU") else (p_ht if kind in ("HT_OU", "HT_HOME_OU", "HT_AWAY_OU") else p_2h)
        if kind in ("FT_OU", "HT_OU", "H2_OU"):
            vals = H_IDX + A_IDX
        elif kind in ("HOME_OU", "HT_HOME_OU"):
            vals = H_IDX
        else:
            vals = A_IDX
        p_u = _prob_2d(mat, vals < line)
        p_o = _prob_2d(mat, vals > line)
        s = p_u + p_o
        if s > 0:
            p_u, p_o = p_u / s, p_o / s
        for o in market.outcomes:
            fn = fold_text(o.name)
            if "alt" in fn:
                probs[o.name] = p_u
            elif "ust" in fn:
                probs[o.name] = p_o
        return (probs if len(probs) == len(market.outcomes) else None), None

    if kind in ("HT_1X2", "H2_1X2"):
        mat = p_ht if kind == "HT_1X2" else p_2h
        lookup = {
            "1": _prob_2d(mat, H_IDX > A_IDX),
            "X": _prob_2d(mat, H_IDX == A_IDX),
            "2": _prob_2d(mat, H_IDX < A_IDX),
        }
        for o in market.outcomes:
            code = _map_1x2_label(o.name)
            if code:
                probs[o.name] = lookup[code]
        return (probs if len(probs) == len(market.outcomes) else None), None

    if kind == "HT_DC":
        p1 = _prob_2d(p_ht, H_IDX > A_IDX)
        px = _prob_2d(p_ht, H_IDX == A_IDX)
        p2 = _prob_2d(p_ht, H_IDX < A_IDX)
        dc_lookup = {"1X": p1 + px, "12": p1 + p2, "X2": px + p2}
        for o in market.outcomes:
            code = _parse_dc_code(o.name)
            if code:
                probs[o.name] = dc_lookup[code]
        return (probs if len(probs) == len(market.outcomes) else None), None

    if kind in ("HT_BTTS", "H2_BTTS"):
        mat = p_ht if kind == "HT_BTTS" else p_2h
        p_yes = _prob_2d(mat, (H_IDX >= 1) & (A_IDX >= 1))
        for o in market.outcomes:
            fn = fold_text(o.name)
            if fn in ("var", "evet"):
                probs[o.name] = p_yes
            elif fn in ("yok", "hayir"):
                probs[o.name] = 1.0 - p_yes
        return (probs if len(probs) == len(market.outcomes) else None), None

    if kind == "BOTH_HALVES_BTTS":
        b1 = (H1_I >= 1) & (A1_I >= 1)
        b2 = (H2_I >= 1) & (A2_I >= 1)
        p_yy = _prob_4d(p4, b1 & b2)
        p_yn = _prob_4d(p4, b1 & (~b2))
        p_ny = _prob_4d(p4, (~b1) & b2)
        p_nn = _prob_4d(p4, (~b1) & (~b2))
        for o in market.outcomes:
            parts = [fold_text(x) for x in re.split(r"[/\-]", o.name)]
            if len(parts) == 2:
                y1 = parts[0] in ("evet", "var")
                y2 = parts[1] in ("evet", "var")
                probs[o.name] = p_yy if (y1 and y2) else (p_yn if (y1 and not y2) else (p_ny if (not y1 and y2) else p_nn))
        return (probs if len(probs) == len(market.outcomes) else None), None

    if kind == "HT_FT":
        ht_masks = {"1": H1_I > A1_I, "0": H1_I == A1_I, "2": H1_I < A1_I}
        ft_masks = {"1": FT_H > FT_A, "0": FT_H == FT_A, "2": FT_H < FT_A}
        for o in market.outcomes:
            m = re.match(r"^\s*([102xX])\s*[/\-]\s*([102xX])\s*$", o.name)
            if m:
                c1 = "0" if m.group(1).lower() == "x" else m.group(1)
                c2 = "0" if m.group(2).lower() == "x" else m.group(2)
                probs[o.name] = _prob_4d(p4, ht_masks[c1] & ft_masks[c2])
        return (probs if len(probs) == len(market.outcomes) else None), None

    if kind == "FIRST_GOAL":
        p00 = float(p_ft[0, 0])
        mu_h = float((H_IDX * p_ft).sum())
        mu_a = float((A_IDX * p_ft).sum())
        if mu_h + mu_a > 1e-6:
            share_h = mu_h / (mu_h + mu_a)
            share_a = mu_a / (mu_h + mu_a)
        else:
            lam_sum = max(1e-6, joint.lambda_home + joint.lambda_away)
            share_h = joint.lambda_home / lam_sum
            share_a = joint.lambda_away / lam_sum
        p_home_first = (1.0 - p00) * share_h
        p_away_first = (1.0 - p00) * share_a
        for o in market.outcomes:
            fn = fold_text(o.name)
            if fn in ("1", "ev", "ev sahibi"):
                probs[o.name] = p_home_first
            elif fn in ("2", "dep", "deplasman"):
                probs[o.name] = p_away_first
            elif "gol olmaz" in fn or fn in ("0", "yok", "x"):
                probs[o.name] = p00
        return (probs if len(probs) == len(market.outcomes) else None), None

    if kind in ("FT_ODD_EVEN", "HT_ODD_EVEN"):
        mat = p_ft if kind == "FT_ODD_EVEN" else p_ht
        p_odd = _prob_2d(mat, ((H_IDX + A_IDX) % 2) == 1)
        p_even = 1.0 - p_odd
        for o in market.outcomes:
            fn = fold_text(o.name)
            if "tek" in fn:
                probs[o.name] = p_odd
            elif "cift" in fn:
                probs[o.name] = p_even
        return (probs if len(probs) == len(market.outcomes) else None), None

    if kind in ("HIGHEST_SCORING_HALF", "HOME_HIGHEST_SCORING_HALF", "AWAY_HIGHEST_SCORING_HALF"):
        if kind == "HIGHEST_SCORING_HALF":
            g1, g2 = H1_I + A1_I, H2_I + A2_I
        elif kind == "HOME_HIGHEST_SCORING_HALF":
            g1, g2 = H1_I, H2_I
        else:
            g1, g2 = A1_I, A2_I
        p_1 = _prob_4d(p4, g1 > g2)
        p_eq = _prob_4d(p4, g1 == g2)
        p_2 = _prob_4d(p4, g1 < g2)
        for o in market.outcomes:
            fn = fold_text(o.name)
            if "esit" in fn or fn in ("0", "x"):
                probs[o.name] = p_eq
            elif "1" in fn:
                probs[o.name] = p_1
            elif "2" in fn:
                probs[o.name] = p_2
        return (probs if len(probs) == len(market.outcomes) else None), None

    if kind in (
        "HOME_SCORE_BOTH_HALVES",
        "AWAY_SCORE_BOTH_HALVES",
        "HOME_WIN_BOTH_HALVES",
        "AWAY_WIN_BOTH_HALVES",
        "HOME_WIN_EITHER_HALF",
        "AWAY_WIN_EITHER_HALF",
    ):
        if kind == "HOME_SCORE_BOTH_HALVES":
            p_yes = _prob_4d(p4, (H1_I >= 1) & (H2_I >= 1))
        elif kind == "AWAY_SCORE_BOTH_HALVES":
            p_yes = _prob_4d(p4, (A1_I >= 1) & (A2_I >= 1))
        elif kind == "HOME_WIN_BOTH_HALVES":
            p_yes = _prob_4d(p4, (H1_I > A1_I) & (H2_I > A2_I))
        elif kind == "AWAY_WIN_BOTH_HALVES":
            p_yes = _prob_4d(p4, (A1_I > H1_I) & (A2_I > H2_I))
        elif kind == "HOME_WIN_EITHER_HALF":
            p_yes = _prob_4d(p4, (H1_I > A1_I) | (H2_I > A2_I))
        else:
            p_yes = _prob_4d(p4, (A1_I > H1_I) | (A2_I > H2_I))
        for o in market.outcomes:
            fn = fold_text(o.name)
            if fn in ("evet", "var"):
                probs[o.name] = p_yes
            elif fn in ("hayir", "yok"):
                probs[o.name] = 1.0 - p_yes
        return (probs if len(probs) == len(market.outcomes) else None), None

    if kind in ("HOME_WIN_TO_NIL", "AWAY_WIN_TO_NIL"):
        p_yes = _prob_2d(p_ft, (H_IDX > 0) & (A_IDX == 0)) if kind == "HOME_WIN_TO_NIL" else _prob_2d(p_ft, (A_IDX > 0) & (H_IDX == 0))
        for o in market.outcomes:
            fn = fold_text(o.name)
            if fn in ("evet", "var"):
                probs[o.name] = p_yes
            elif fn in ("hayir", "yok"):
                probs[o.name] = 1.0 - p_yes
        return (probs if len(probs) == len(market.outcomes) else None), None

    if kind == "FT_HANDICAP" and spec.handicap_home_adj is not None:
        adj = spec.handicap_home_adj
        diff = (H_IDX + adj) - A_IDX
        p1 = _prob_2d(p_ft, diff > 0)
        px = _prob_2d(p_ft, diff == 0)
        p2 = _prob_2d(p_ft, diff < 0)
        if len(market.outcomes) == 2 and px > 0 and "asya" in fold_text(market.name):
            # Asian whole-line refund conditional (matches settle.py)
            denom = max(1e-9, p1 + p2)
            p1, p2 = p1 / denom, p2 / denom
        for o in market.outcomes:
            code = _map_1x2_label(o.name)
            if code == "1":
                probs[o.name] = p1
            elif code == "X":
                probs[o.name] = px
            elif code == "2":
                probs[o.name] = p2
        return (probs if len(probs) == len(market.outcomes) else None), None

    if kind == "COMBO_1X2_OU" and line is not None:
        res_masks = {"1": H_IDX > A_IDX, "0": H_IDX == A_IDX, "2": H_IDX < A_IDX}
        tot = H_IDX + A_IDX
        for o in market.outcomes:
            fn = fold_text(o.name)
            side = "1" if fn.startswith("1") else ("0" if fn.startswith("0") or fn.startswith("x") else ("2" if fn.startswith("2") else None))
            if side and "alt" in fn:
                probs[o.name] = _prob_2d(p_ft, res_masks[side] & (tot < line))
            elif side and "ust" in fn:
                probs[o.name] = _prob_2d(p_ft, res_masks[side] & (tot > line))
        return (probs if len(probs) == len(market.outcomes) else None), None

    if kind == "COMBO_1X2_BTTS":
        res_masks = {"1": H_IDX > A_IDX, "0": H_IDX == A_IDX, "2": H_IDX < A_IDX}
        btts_y = (H_IDX >= 1) & (A_IDX >= 1)
        for o in market.outcomes:
            fn = fold_text(o.name)
            side = "1" if fn.startswith("1") else ("0" if fn.startswith("0") or fn.startswith("x") else ("2" if fn.startswith("2") else None))
            if side and ("var" in fn or "evet" in fn):
                probs[o.name] = _prob_2d(p_ft, res_masks[side] & btts_y)
            elif side and ("yok" in fn or "hayir" in fn):
                probs[o.name] = _prob_2d(p_ft, res_masks[side] & (~btts_y))
        return (probs if len(probs) == len(market.outcomes) else None), None

    if kind == "COMBO_OU_BTTS" and line is not None:
        tot = H_IDX + A_IDX
        btts_y = (H_IDX >= 1) & (A_IDX >= 1)
        for o in market.outcomes:
            fn = fold_text(o.name)
            m_ou = (tot < line) if "alt" in fn else ((tot > line) if "ust" in fn else None)
            m_bt = btts_y if ("var" in fn or "evet" in fn) else ((~btts_y) if ("yok" in fn or "hayir" in fn) else None)
            if m_ou is not None and m_bt is not None:
                probs[o.name] = _prob_2d(p_ft, m_ou & m_bt)
        return (probs if len(probs) == len(market.outcomes) else None), None

    if kind == "COMBO_DC_OU" and line is not None:
        tot = H_IDX + A_IDX
        dc_masks = {"1X": H_IDX >= A_IDX, "12": H_IDX != A_IDX, "X2": H_IDX <= A_IDX}
        for o in market.outcomes:
            parts = re.split(r"\s+ve\s+", o.name.strip(), maxsplit=1, flags=re.IGNORECASE)
            code = _parse_dc_code(o.name)
            ou_fn = fold_text(parts[1] if len(parts) == 2 else o.name)
            m_ou = (tot < line) if "alt" in ou_fn else ((tot > line) if "ust" in ou_fn else None)
            if code and m_ou is not None:
                probs[o.name] = _prob_2d(p_ft, dc_masks[code] & m_ou)
        return (probs if len(probs) == len(market.outcomes) else None), None

    if kind == "COMBO_DC_BTTS":
        btts_y = (H_IDX >= 1) & (A_IDX >= 1)
        dc_masks = {"1X": H_IDX >= A_IDX, "12": H_IDX != A_IDX, "X2": H_IDX <= A_IDX}
        for o in market.outcomes:
            parts = re.split(r"\s+ve\s+", o.name.strip(), maxsplit=1, flags=re.IGNORECASE)
            code = _parse_dc_code(o.name)
            bt_fn = fold_text(parts[1] if len(parts) == 2 else o.name)
            m_bt = btts_y if ("var" in bt_fn or "evet" in bt_fn) else ((~btts_y) if ("yok" in bt_fn or "hayir" in bt_fn) else None)
            if code and m_bt is not None:
                probs[o.name] = _prob_2d(p_ft, dc_masks[code] & m_bt)
        return (probs if len(probs) == len(market.outcomes) else None), None

    if kind == "FT_GOAL_RANGE":
        tot = H_IDX + A_IDX
        for o in market.outcomes:
            cleaned = re.sub(r"\bgol\b", "", fold_text(o.name)).strip()
            m_rng = re.match(r"^\s*(\d+)\s*-\s*(\d+)\s*$", o.name.replace("gol", "").strip())
            m_plus = re.match(r"^\s*(\d+)\s*\+\s*$", o.name.replace("gol", "").strip())
            if m_rng:
                lo, hi = int(m_rng.group(1)), int(m_rng.group(2))
                probs[o.name] = _prob_2d(p_ft, (tot >= lo) & (tot <= hi))
            elif m_plus:
                lo = int(m_plus.group(1))
                probs[o.name] = _prob_2d(p_ft, tot >= lo)
        return (probs if len(probs) == len(market.outcomes) else None), None

    if kind == "HT_1X2_BTTS":
        res_masks = {"1": H_IDX > A_IDX, "0": H_IDX == A_IDX, "2": H_IDX < A_IDX}
        btts_y = (H_IDX >= 1) & (A_IDX >= 1)
        for o in market.outcomes:
            fn = fold_text(o.name)
            side = "1" if fn.startswith("1") else ("0" if fn.startswith("0") or fn.startswith("x") else ("2" if fn.startswith("2") else None))
            if side and ("var" in fn or "evet" in fn):
                probs[o.name] = _prob_2d(p_ht, res_masks[side] & btts_y)
            elif side and ("yok" in fn or "hayir" in fn):
                probs[o.name] = _prob_2d(p_ht, res_masks[side] & (~btts_y))
        return (probs if len(probs) == len(market.outcomes) else None), None

    if kind == "HT_1X2_OU" and line is not None:
        res_masks = {"1": H_IDX > A_IDX, "0": H_IDX == A_IDX, "2": H_IDX < A_IDX}
        tot = H_IDX + A_IDX
        for o in market.outcomes:
            fn = fold_text(o.name)
            side = "1" if fn.startswith("1") else ("0" if fn.startswith("0") or fn.startswith("x") else ("2" if fn.startswith("2") else None))
            if side and "alt" in fn:
                probs[o.name] = _prob_2d(p_ht, res_masks[side] & (tot < line))
            elif side and "ust" in fn:
                probs[o.name] = _prob_2d(p_ht, res_masks[side] & (tot > line))
        return (probs if len(probs) == len(market.outcomes) else None), None

    if kind in ("BOTH_HALVES_OVER_15", "BOTH_HALVES_UNDER_15"):
        g1 = H1_I + A1_I
        g2 = H2_I + A2_I
        p_yes = _prob_4d(p4, (g1 > 1.5) & (g2 > 1.5)) if kind == "BOTH_HALVES_OVER_15" else _prob_4d(p4, (g1 < 1.5) & (g2 < 1.5))
        for o in market.outcomes:
            fn = fold_text(o.name)
            if fn in ("evet", "var"):
                probs[o.name] = p_yes
            elif fn in ("hayir", "yok"):
                probs[o.name] = 1.0 - p_yes
        return (probs if len(probs) == len(market.outcomes) else None), None

    if kind == "WIN_MARGIN":
        diff = H_IDX - A_IDX
        for o in market.outcomes:
            fn = fold_text(o.name)
            if fn in ("0", "x", "beraberlik"):
                probs[o.name] = _prob_2d(p_ft, diff == 0)
            elif "ev" in fn and "3" in fn:
                probs[o.name] = _prob_2d(p_ft, diff >= 3)
            elif "ev" in fn and "2" in fn:
                probs[o.name] = _prob_2d(p_ft, diff == 2)
            elif "ev" in fn and "1" in fn:
                probs[o.name] = _prob_2d(p_ft, diff == 1)
            elif "dep" in fn and "3" in fn:
                probs[o.name] = _prob_2d(p_ft, diff <= -3)
            elif "dep" in fn and "2" in fn:
                probs[o.name] = _prob_2d(p_ft, diff == -2)
            elif "dep" in fn and "1" in fn:
                probs[o.name] = _prob_2d(p_ft, diff == -1)
        return (probs if len(probs) == len(market.outcomes) else None), None

    if kind == "HT_FT_EXACT_SCORE":
        covered = 0.0
        other_name: str | None = None
        for o in market.outcomes:
            m_sc = re.match(r"^\s*(\d+)\s*[:\-]\s*(\d+)\s+(\d+)\s*[:\-]\s*(\d+)\s*$", o.name)
            m_ht_plus = re.match(r"^\s*(\d+)\s*[:\-]\s*(\d+)\s+(\d+)\s*\+\s*$", o.name)
            m_both_plus = re.match(r"^\s*(\d+)\s*\+\s+(\d+)\s*\+\s*$", o.name)
            if m_sc:
                h1, a1, fth, fta = (
                    int(m_sc.group(1)),
                    int(m_sc.group(2)),
                    int(m_sc.group(3)),
                    int(m_sc.group(4)),
                )
                h2, a2 = fth - h1, fta - a1
                if 0 <= h1 < N and 0 <= a1 < N and 0 <= h2 < N and 0 <= a2 < N:
                    p = float(p4[h1, a1, h2, a2])
                else:
                    p = 0.0
                probs[o.name] = p
                covered += p
            elif m_ht_plus:
                h1, a1, k_ft = int(m_ht_plus.group(1)), int(m_ht_plus.group(2)), int(m_ht_plus.group(3))
                if 0 <= h1 < N and 0 <= a1 < N:
                    p = _prob_4d(p4, (H1_I == h1) & (A1_I == a1) & ((FT_H + FT_A) >= k_ft))
                else:
                    p = 0.0
                probs[o.name] = p
                covered += p
            elif m_both_plus:
                k_ht, k_ft = int(m_both_plus.group(1)), int(m_both_plus.group(2))
                p = _prob_4d(p4, ((H1_I + A1_I) >= k_ht) & ((FT_H + FT_A) >= k_ft))
                probs[o.name] = p
                covered += p
            elif "diger" in fold_text(o.name):
                other_name = o.name
        if other_name is not None:
            probs[other_name] = max(0.0, 1.0 - covered)
        return (probs if len(probs) == len(market.outcomes) else None), None

    if kind in ("FT_EXACT_SCORE", "HT_EXACT_SCORE"):
        mat = p_ft if kind == "FT_EXACT_SCORE" else p_ht
        covered = 0.0
        other_name: str | None = None
        for o in market.outcomes:
            m_sc = re.match(r"^\s*(\d+)\s*[:\-]\s*(\d+)\s*$", o.name)
            if m_sc:
                hg, ag = int(m_sc.group(1)), int(m_sc.group(2))
                p = float(mat[hg, ag]) if (hg < N and ag < N) else 0.0
                probs[o.name] = p
                covered += p
            elif "diger" in fold_text(o.name):
                other_name = o.name
        if other_name is not None:
            probs[other_name] = max(0.0, 1.0 - covered)
        return (probs if len(probs) == len(market.outcomes) else None), None

    # --- Sub-stat models (market-independent!) ---
    if kind in ("CORNER_TOTAL_OU", "CORNER_HOME_OU", "CORNER_AWAY_OU", "CORNER_HT_OU") and line is not None:
        if kind == "CORNER_HT_OU":
            if substats.corners_ht is None:
                return None, LOCKED_NO_DATA_REASON
            cm = substats.corners_ht
            p_u, p_o = _count_ou(cm, line, "TOTAL")
            note = f"1. Yarı korner ort: Ev {cm.mean_home:.1f} · Dep {cm.mean_away:.1f}"
        else:
            if substats.corners is None:
                return None, LOCKED_NO_DATA_REASON
            cm = substats.corners
            mode = "TOTAL" if kind == "CORNER_TOTAL_OU" else ("HOME" if kind == "CORNER_HOME_OU" else "AWAY")
            p_u, p_o = _count_ou(cm, line, mode)
            note = f"Korner ort: Ev {cm.mean_home:.1f} · Dep {cm.mean_away:.1f}"
        for o in market.outcomes:
            fn = fold_text(o.name)
            if "alt" in fn:
                probs[o.name] = p_u
            elif "ust" in fn:
                probs[o.name] = p_o
        return (probs if len(probs) == len(market.outcomes) else None), note

    if kind == "CORNER_1X2":
        if substats.corners is None:
            return None, LOCKED_NO_DATA_REASON
        cm = substats.corners
        n = cm.p_joint.shape[0]
        hi, ai = np.meshgrid(np.arange(n), np.arange(n), indexing="ij")
        lookup = {
            "1": float(cm.p_joint[hi > ai].sum()),
            "X": float(cm.p_joint[hi == ai].sum()),
            "2": float(cm.p_joint[hi < ai].sum()),
        }
        for o in market.outcomes:
            code = _map_1x2_label(o.name)
            if code:
                probs[o.name] = lookup[code]
        return (probs if len(probs) == len(market.outcomes) else None), f"Korner ort: Ev {cm.mean_home:.1f} · Dep {cm.mean_away:.1f}"

    if kind == "CARDS_TOTAL_OU" and line is not None:
        if substats.cards is None:
            return None, LOCKED_NO_DATA_REASON
        cd = substats.cards
        p_u, p_o = _count_ou(cd, line, "TOTAL")
        for o in market.outcomes:
            fn = fold_text(o.name)
            if "alt" in fn:
                probs[o.name] = p_u
            elif "ust" in fn:
                probs[o.name] = p_o
        return (probs if len(probs) == len(market.outcomes) else None), f"Kart ort: Ev {cd.mean_home:.1f} · Dep {cd.mean_away:.1f}"

    if kind == "CARDS_1X2":
        if substats.cards is None:
            return None, LOCKED_NO_DATA_REASON
        cd = substats.cards
        n = cd.p_joint.shape[0]
        hi, ai = np.meshgrid(np.arange(n), np.arange(n), indexing="ij")
        lookup = {
            "1": float(cd.p_joint[hi > ai].sum()),
            "X": float(cd.p_joint[hi == ai].sum()),
            "2": float(cd.p_joint[hi < ai].sum()),
        }
        for o in market.outcomes:
            code = _map_1x2_label(o.name)
            if code:
                probs[o.name] = lookup[code]
        return (probs if len(probs) == len(market.outcomes) else None), f"Kart ort: Ev {cd.mean_home:.1f} · Dep {cd.mean_away:.1f}"

    if kind == "RED_CARD_YN":
        if substats.red_card_prob is None:
            return None, LOCKED_NO_DATA_REASON
        p_yes = substats.red_card_prob
        for o in market.outcomes:
            fn = fold_text(o.name)
            if fn in ("evet", "var"):
                probs[o.name] = p_yes
            elif fn in ("hayir", "yok"):
                probs[o.name] = 1.0 - p_yes
        return (probs if len(probs) == len(market.outcomes) else None), f"Kırmızı kart olasılığı %{p_yes * 100:.1f}"

    return None, spec.lock_reason or UNMAPPED_REASON


def derive_all_markets(
    *,
    iddaa_markets: list[IddaaMarket],
    joint: JointHalfDistribution,
    substats: SubStatModels,
    data_completeness_ratio: float,
    stability_ratio: float,
    is_partial_sample: bool,
    base_rationale: str,
    fixture_mbc: int = 1,
) -> tuple[list[MarketPrediction], list[dict[str, Any]]]:
    """Derive predictions for all open iddaa markets + collect any unmapped market specs."""
    derived: list[MarketPrediction] = []
    unmapped_log: list[dict[str, Any]] = []

    for mk in iddaa_markets:
        spec = classify_iddaa_market(mk)
        eff_mbc = max(int(fixture_mbc or 1), int(mk.mbc or 1))

        if spec.kind in ("LOCKED", "UNMAPPED"):
            status = "LOCKED_NO_DATA" if spec.kind == "LOCKED" else "UNMAPPED"
            if status == "UNMAPPED":
                unmapped_log.append(
                    {
                        "market_key": mk.market_key,
                        "market_name": mk.name,
                        "line": mk.line,
                        "outcomes": [o.name for o in mk.outcomes],
                    }
                )
            derived.append(
                MarketPrediction(
                    market_key=mk.market_key,
                    market_name=mk.name,
                    line=mk.line,
                    mbc=eff_mbc,
                    group=spec.group,
                    status=status,
                    lock_reason=spec.lock_reason or (LOCKED_NO_DATA_REASON if status == "LOCKED_NO_DATA" else UNMAPPED_REASON),
                    is_core_market=spec.is_core,
                    outcomes=[
                        MarketOutcomePrediction(
                            name=o.name,
                            p_model=None,
                            fair_odds=None,
                            odds_iddaa=o.odds_iddaa,
                            is_tradable=o.is_tradable,
                            ev=None,
                        )
                        for o in mk.outcomes
                    ],
                )
            )
            continue

        prob_map, extra_note = _derive_probabilities(spec, mk, joint, substats)
        if not prob_map:
            is_substat_lock = extra_note == LOCKED_NO_DATA_REASON
            status = "LOCKED_NO_DATA" if is_substat_lock else "UNMAPPED"
            if status == "UNMAPPED":
                unmapped_log.append(
                    {
                        "market_key": mk.market_key,
                        "market_name": mk.name,
                        "line": mk.line,
                        "outcomes": [o.name for o in mk.outcomes],
                    }
                )
            derived.append(
                MarketPrediction(
                    market_key=mk.market_key,
                    market_name=mk.name,
                    line=mk.line,
                    mbc=eff_mbc,
                    group=spec.group,
                    status=status,
                    lock_reason=extra_note or UNMAPPED_REASON,
                    is_core_market=spec.is_core,
                    outcomes=[
                        MarketOutcomePrediction(
                            name=o.name,
                            p_model=None,
                            fair_odds=None,
                            odds_iddaa=o.odds_iddaa,
                            is_tradable=o.is_tradable,
                            ev=None,
                        )
                        for o in mk.outcomes
                    ],
                )
            )
            continue

        outcome_preds: list[MarketOutcomePrediction] = []
        for o in mk.outcomes:
            p = max(1e-6, min(1.0, float(prob_map[o.name])))
            fair = round(1.0 / p, 2)
            ev = round((p * o.odds_iddaa) - 1.0, 4) if (o.is_tradable and o.odds_iddaa is not None) else None
            outcome_preds.append(
                MarketOutcomePrediction(
                    name=o.name,
                    p_model=round(p, 5),
                    fair_odds=fair,
                    odds_iddaa=o.odds_iddaa,
                    is_tradable=o.is_tradable,
                    ev=ev,
                )
            )

        summary = build_market_summary_metrics(
            outcomes=outcome_preds,
            data_completeness_ratio=data_completeness_ratio,
            stability_ratio=stability_ratio,
            is_partial_sample=is_partial_sample,
        )
        rationale = f"{extra_note} · {base_rationale}" if extra_note else base_rationale

        derived.append(
            MarketPrediction(
                market_key=mk.market_key,
                market_name=mk.name,
                line=mk.line,
                mbc=eff_mbc,
                group=spec.group,
                status="PREDICTED",
                lock_reason=None,
                primary_pick=summary["primary_pick"],
                primary_prob=summary["primary_prob"],
                fair_odds=summary["fair_odds"],
                odds_iddaa=summary["odds_iddaa"],
                ev=summary["ev"],
                value_note=summary["value_note"],
                confidence_score=summary["confidence_score"],
                confidence_label=summary["confidence_label"],
                divergence_note=summary["divergence_note"],
                rationale=rationale,
                is_core_market=spec.is_core,
                outcomes=outcome_preds,
            )
        )

    return derived, unmapped_log
