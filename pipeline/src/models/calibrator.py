"""Walk-forward gated per-market probability calibrator (plan.md Section 8.1).

Evaluates 1X2 (`1_1`), Over/Under 2.5 (`2_101`), and BTTS (`2_89`) independently on a
strict chronological 60/40 walk-forward split (comparing temperature-only vs Platt/Dirichlet
temperature + class-bias scaling). Activates each market ONLY when sufficient graded
records exist (>= 120) AND out-of-sample calibration improves BOTH Brier score AND log-loss.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy.optimize import minimize, minimize_scalar

MARKET_LABELS_TR: dict[str, str] = {
    "1_1": "MS 1X2",
    "2_101": "2.5 Alt/Üst",
    "2_89": "KG Var/Yok",
}


@dataclass
class CalibrationReport:
    enabled: bool
    temperature: float
    sample_count: int
    raw_brier: float | None
    raw_logloss: float | None
    cal_brier: float | None
    cal_logloss: float | None
    note: str
    class_bias: tuple[float, ...] = ()
    market_reports: dict[str, Any] | None = None


def _brier_and_logloss(probs: np.ndarray, targets: np.ndarray) -> tuple[float, float]:
    eps = 1e-6
    p = np.clip(probs, eps, 1.0 - eps)
    # Multi-class Brier score: mean over samples of sum_k (p_k - y_k)^2
    brier = float(np.mean(np.sum((p - targets) ** 2, axis=1)))
    logloss = float(-np.mean(np.sum(targets * np.log(p), axis=1)))
    return brier, logloss


def apply_platt_dirichlet(
    probs: np.ndarray,
    temperature: float,
    class_bias: tuple[float, ...] | list[float] | np.ndarray | None = None,
) -> np.ndarray:
    eps = 1e-9
    arr = np.asarray(probs, dtype=np.float64)
    logits = np.log(np.clip(arr, eps, 1.0)) / max(0.3, min(3.0, float(temperature)))
    if class_bias is not None and len(class_bias) > 0:
        k = arr.shape[-1]
        b = np.zeros(k, dtype=np.float64)
        n_b = min(len(class_bias), k)
        b[:n_b] = np.asarray(class_bias[:n_b], dtype=np.float64)
        logits = logits + b
    logits = logits - logits.max(axis=-1, keepdims=True)
    exps = np.exp(logits)
    return exps / exps.sum(axis=-1, keepdims=True)


def apply_temperature(probs: np.ndarray, temperature: float) -> np.ndarray:
    return apply_platt_dirichlet(probs, temperature, None)


def _reweight_regions(p_ft: np.ndarray, masks: list[np.ndarray], temperature: float, class_bias: tuple[float, ...] | list[float] | None) -> np.ndarray:
    if abs(temperature - 1.0) < 1e-6 and (not class_bias or all(abs(x) < 1e-6 for x in class_bias)):
        return p_ft
    raw = np.array([float(p_ft[m].sum()) for m in masks], dtype=np.float64)
    if float(raw.sum()) <= 0.0:
        return p_ft
    cal = apply_platt_dirichlet(raw, temperature, class_bias)
    out = p_ft.astype(np.float64, copy=True)
    for idx, m in enumerate(masks):
        if raw[idx] > 0.0:
            out[m] *= float(cal[idx]) / float(raw[idx])
    s = float(out.sum())
    return (out / s) if s > 0.0 else p_ft


def calibrate_goal_matrix_1x2(
    p_ft: np.ndarray,
    temperature: float,
    class_bias: tuple[float, ...] | list[float] | None = None,
) -> np.ndarray:
    """Apply walk-forward 1X2 calibration coherently onto the FT goal matrix."""
    n_h, n_a = p_ft.shape
    h_idx, a_idx = np.meshgrid(np.arange(n_h), np.arange(n_a), indexing="ij")
    return _reweight_regions(p_ft, [h_idx > a_idx, h_idx == a_idx, h_idx < a_idx], temperature, class_bias)


def calibrate_goal_matrix_suite(p_ft: np.ndarray, suite: dict[str, CalibrationReport] | None) -> np.ndarray:
    """Coherently apply all walk-forward enabled per-market calibrations onto a single FT matrix.

    When >= 2 non-orthogonal markets are simultaneously enabled, runs Iterative Proportional
    Fitting (IPF / raking) toward each market's calibrated target marginals so all active
    marginals converge simultaneously without distorting earlier markets.
    """
    if not suite:
        return p_ft
    out = p_ft.astype(np.float64, copy=True)
    n_h, n_a = out.shape
    h_idx, a_idx = np.meshgrid(np.arange(n_h), np.arange(n_a), indexing="ij")

    active_constraints: list[tuple[list[np.ndarray], np.ndarray]] = []

    r_1x2 = suite.get("1_1")
    if r_1x2 is not None and r_1x2.enabled:
        m_1x2 = [h_idx > a_idx, h_idx == a_idx, h_idx < a_idx]
        raw_1x2 = np.array([float(p_ft[m].sum()) for m in m_1x2], dtype=np.float64)
        if float(raw_1x2.sum()) > 0.0:
            active_constraints.append((m_1x2, apply_platt_dirichlet(raw_1x2, r_1x2.temperature, r_1x2.class_bias)))

    r_ou = suite.get("2_101")
    if r_ou is not None and r_ou.enabled:
        tot = h_idx + a_idx
        m_ou = [tot < 2.5, tot > 2.5]
        raw_ou = np.array([float(p_ft[m].sum()) for m in m_ou], dtype=np.float64)
        if float(raw_ou.sum()) > 0.0:
            active_constraints.append((m_ou, apply_platt_dirichlet(raw_ou, r_ou.temperature, r_ou.class_bias)))

    r_btts = suite.get("2_89")
    if r_btts is not None and r_btts.enabled:
        btts_yes = (h_idx >= 1) & (a_idx >= 1)
        m_btts = [btts_yes, ~btts_yes]
        raw_btts = np.array([float(p_ft[m].sum()) for m in m_btts], dtype=np.float64)
        if float(raw_btts.sum()) > 0.0:
            active_constraints.append((m_btts, apply_platt_dirichlet(raw_btts, r_btts.temperature, r_btts.class_bias)))

    if not active_constraints:
        return p_ft

    n_iters = 1 if len(active_constraints) == 1 else 12
    for _ in range(n_iters):
        for masks, target in active_constraints:
            for idx, m in enumerate(masks):
                cur = float(out[m].sum())
                if cur > 1e-12:
                    out[m] *= float(target[idx]) / cur
            s_step = float(out.sum())
            if s_step > 0.0:
                out /= s_step

    s = float(out.sum())
    return (out / s) if s > 0.0 else p_ft


def _fit_temp(p_arr: np.ndarray, y_arr: np.ndarray) -> float:
    def _loss(temp: float) -> float:
        cal = apply_temperature(p_arr, temp)
        _, ll = _brier_and_logloss(cal, y_arr)
        return ll + 0.01 * (temp - 1.0) ** 2

    opt = minimize_scalar(_loss, bounds=(0.5, 2.2), method="bounded")
    return float(opt.x)


def _fit_platt_dirichlet(p_arr: np.ndarray, y_arr: np.ndarray, k: int) -> tuple[float, tuple[float, ...]]:
    def _loss(params: np.ndarray) -> float:
        t = float(params[0])
        b = params[1:]
        cal = apply_platt_dirichlet(p_arr, t, b)
        _, ll = _brier_and_logloss(cal, y_arr)
        return ll + 0.02 * (t - 1.0) ** 2 + 0.06 * float(np.sum(b**2))

    x0 = np.array([1.0] + [0.0] * (k - 1), dtype=np.float64)
    bounds = [(0.5, 2.2)] + [(-0.5, 0.5)] * (k - 1)
    opt = minimize(_loss, x0, bounds=bounds, method="L-BFGS-B")
    t_best = float(opt.x[0])
    b_best = tuple(round(float(v), 4) for v in opt.x[1:])
    return t_best, b_best


def evaluate_walk_forward_calibration(
    probs_list: list[list[float]],
    outcomes_idx: list[int],
    *,
    min_samples: int = 120,
) -> CalibrationReport:
    """Strict chronological split (first 60% fit -> last 40% out-of-sample test)."""
    n = len(probs_list)
    if n < min_samples:
        return CalibrationReport(
            enabled=False,
            temperature=1.0,
            sample_count=n,
            raw_brier=None,
            raw_logloss=None,
            cal_brier=None,
            cal_logloss=None,
            note=f"Kalibrasyon beklemede ({n}/{min_samples} sonuçlanmış maç)",
        )

    probs = np.array(probs_list, dtype=np.float64)
    k = probs.shape[1]
    targets = np.zeros((n, k), dtype=np.float64)
    for i, idx in enumerate(outcomes_idx):
        targets[i, idx] = 1.0

    split = int(n * 0.6)
    p_tr, y_tr = probs[:split], targets[:split]
    p_te, y_te = probs[split:], targets[split:]

    raw_b, raw_ll = _brier_and_logloss(p_te, y_te)

    # Candidate 1: Temperature scaling
    t_only = _fit_temp(p_tr, y_tr)
    tb_b, tb_ll = _brier_and_logloss(apply_temperature(p_te, t_only), y_te)

    # Candidate 2: Platt/Dirichlet temperature + class bias
    pd_t, pd_b = _fit_platt_dirichlet(p_tr, y_tr, k)
    pdb_b, pdb_ll = _brier_and_logloss(apply_platt_dirichlet(p_te, pd_t, pd_b), y_te)

    candidates: list[tuple[str, float, float, float, tuple[float, ...]]] = []
    if (tb_b < raw_b - 0.001) and (tb_ll < raw_ll - 0.002):
        candidates.append(("temp", tb_b, tb_ll, t_only, ()))
    if (pdb_b < raw_b - 0.001) and (pdb_ll < raw_ll - 0.002):
        candidates.append(("platt", pdb_b, pdb_ll, pd_t, pd_b))

    if candidates:
        candidates.sort(key=lambda item: item[2])  # lowest out-of-sample log-loss
        kind, best_b, best_ll, _, _ = candidates[0]
        # Refit winning parameterization on 100% of graded samples with identical regularizer
        if kind == "temp":
            final_t = _fit_temp(probs, targets)
            final_bias: tuple[float, ...] = ()
        else:
            final_t, final_bias = _fit_platt_dirichlet(probs, targets, k)
        return CalibrationReport(
            enabled=True,
            temperature=round(final_t, 4),
            class_bias=final_bias,
            sample_count=n,
            raw_brier=round(raw_b, 4),
            raw_logloss=round(raw_ll, 4),
            cal_brier=round(best_b, 4),
            cal_logloss=round(best_ll, 4),
            note=f"Walk-forward kalibrasyon aktif (T={final_t:.3f}, Brier {raw_b:.4f}->{best_b:.4f})",
        )

    best_b, best_ll = (pdb_b, pdb_ll) if pdb_ll < tb_ll else (tb_b, tb_ll)
    return CalibrationReport(
        enabled=False,
        temperature=1.0,
        sample_count=n,
        raw_brier=round(raw_b, 4),
        raw_logloss=round(raw_ll, 4),
        cal_brier=round(best_b, 4),
        cal_logloss=round(best_ll, 4),
        note="Ham model walk-forward testte daha iyi (kalibratör pasif)",
    )


def evaluate_multi_market_calibration(
    market_samples: dict[str, tuple[list[list[float]], list[int]]],
    *,
    min_samples: int = 120,
) -> tuple[CalibrationReport, dict[str, CalibrationReport]]:
    """Evaluate 1X2, 2.5 O/U, and BTTS independently and return combined summary + per-market suite."""
    suite: dict[str, CalibrationReport] = {}
    for mkey in ("1_1", "2_101", "2_89"):
        ps, ys = market_samples.get(mkey, ([], []))
        suite[mkey] = evaluate_walk_forward_calibration(ps, ys, min_samples=min_samples)

    active_parts: list[str] = []
    passive_labels: list[str] = []
    for mkey in ("1_1", "2_101", "2_89"):
        rep = suite[mkey]
        label = MARKET_LABELS_TR.get(mkey, mkey)
        if rep.enabled:
            active_parts.append(
                f"{label} (T={rep.temperature:.2f}, Brier {rep.raw_brier:.4f}→{rep.cal_brier:.4f})"
            )
        else:
            passive_labels.append(label)

    primary = suite["1_1"]
    if active_parts:
        note = "Walk-forward kalibrasyon aktif: " + ", ".join(active_parts)
        if passive_labels:
            note += f" · {', '.join(passive_labels)} ham model korundu"
        summary = CalibrationReport(
            enabled=True,
            temperature=primary.temperature if primary.enabled else 1.0,
            class_bias=primary.class_bias if primary.enabled else (),
            sample_count=max(r.sample_count for r in suite.values()),
            raw_brier=primary.raw_brier,
            raw_logloss=primary.raw_logloss,
            cal_brier=primary.cal_brier,
            cal_logloss=primary.cal_logloss,
            note=note,
            market_reports=suite,
        )
        return summary, suite

    return CalibrationReport(
        enabled=False,
        temperature=1.0,
        sample_count=primary.sample_count,
        raw_brier=primary.raw_brier,
        raw_logloss=primary.raw_logloss,
        cal_brier=primary.cal_brier,
        cal_logloss=primary.cal_logloss,
        note=primary.note,
        market_reports=suite,
    ), suite
