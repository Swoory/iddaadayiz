"""Walk-forward gated probability calibrator (plan.md Section 8.1).

Activates ONLY when sufficient graded archive records exist (>= 120) AND
temperature/logistic calibration improves BOTH out-of-sample Brier score AND log-loss.
Otherwise remains strictly pass-through (`enabled = False`).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy.optimize import minimize_scalar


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


def _brier_and_logloss(probs: np.ndarray, targets: np.ndarray) -> tuple[float, float]:
    eps = 1e-6
    p = np.clip(probs, eps, 1.0 - eps)
    # Multi-class Brier score: mean over samples of sum_k (p_k - y_k)^2
    brier = float(np.mean(np.sum((p - targets) ** 2, axis=1)))
    logloss = float(-np.mean(np.sum(targets * np.log(p), axis=1)))
    return brier, logloss


def apply_temperature(probs: np.ndarray, temperature: float) -> np.ndarray:
    eps = 1e-9
    logits = np.log(np.clip(probs, eps, 1.0)) / max(0.3, min(3.0, temperature))
    logits -= logits.max(axis=-1, keepdims=True)
    exps = np.exp(logits)
    return exps / exps.sum(axis=-1, keepdims=True)


def calibrate_goal_matrix_1x2(p_ft: np.ndarray, temperature: float) -> np.ndarray:
    """Apply walk-forward 1X2 temperature scaling coherently onto the FT goal matrix.

    Reweights the three disjoint outcome regions (H>A, H==A, H<A) so that the
    resulting 1X2 probabilities match `apply_temperature([p1, px, p2], T)` exactly
    while preserving a single normalized FT score matrix for downstream 4D derivation.
    """
    if abs(temperature - 1.0) < 1e-6:
        return p_ft

    n_h, n_a = p_ft.shape
    h_idx, a_idx = np.meshgrid(np.arange(n_h), np.arange(n_a), indexing="ij")
    m1 = h_idx > a_idx
    mx = h_idx == a_idx
    m2 = h_idx < a_idx

    p1 = float(p_ft[m1].sum())
    px = float(p_ft[mx].sum())
    p2 = float(p_ft[m2].sum())
    raw = np.array([p1, px, p2], dtype=np.float64)
    if float(raw.sum()) <= 0.0:
        return p_ft

    cal = apply_temperature(raw, temperature)
    out = p_ft.astype(np.float64, copy=True)
    if p1 > 0.0:
        out[m1] *= float(cal[0]) / p1
    if px > 0.0:
        out[mx] *= float(cal[1]) / px
    if p2 > 0.0:
        out[m2] *= float(cal[2]) / p2
    s = float(out.sum())
    return (out / s) if s > 0.0 else p_ft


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

    def _loss(temp: float) -> float:
        cal = apply_temperature(p_tr, temp)
        _, ll = _brier_and_logloss(cal, y_tr)
        return ll + 0.01 * (temp - 1.0) ** 2  # L2 regularization toward T=1.0

    opt = minimize_scalar(_loss, bounds=(0.6, 1.8), method="bounded")
    best_t = float(opt.x)

    raw_b, raw_ll = _brier_and_logloss(p_te, y_te)
    cal_b, cal_ll = _brier_and_logloss(apply_temperature(p_te, best_t), y_te)

    # Strict gate: MUST improve BOTH Brier and Log-Loss meaningfully
    improved = (cal_b < raw_b - 0.001) and (cal_ll < raw_ll - 0.002)
    if improved:
        return CalibrationReport(
            enabled=True,
            temperature=round(best_t, 4),
            sample_count=n,
            raw_brier=round(raw_b, 4),
            raw_logloss=round(raw_ll, 4),
            cal_brier=round(cal_b, 4),
            cal_logloss=round(cal_ll, 4),
            note=f"Walk-forward kalibrasyon aktif (T={best_t:.3f}, Brier {raw_b:.4f}->{cal_b:.4f})",
        )

    return CalibrationReport(
        enabled=False,
        temperature=1.0,
        sample_count=n,
        raw_brier=round(raw_b, 4),
        raw_logloss=round(raw_ll, 4),
        cal_brier=round(cal_b, 4),
        cal_logloss=round(cal_ll, 4),
        note="Ham model walk-forward testte daha iyi (kalibratör pasif)",
    )
