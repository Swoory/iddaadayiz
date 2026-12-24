"""Exact 4D Half-Consistent Joint Goal Distribution `P(H1, A1, H2, A2)`.

Because every (h1, a1, h2, a2) probability is constructed by splitting each P_FT[h, a]
fiber into (h1 <= h, a1 <= a) with h2 = h - h1, a2 = a - a1 and renormalizing per fiber:
  1. Sum over (h2, a2) yields P_HT(h1, a1)
  2. Sum over (h1, a1) yields P_2H(h2, a2)
  3. Sum over h1+h2=h, a1+a2=a yields EXACTLY P_FT(h, a)
  4. P(HT goals > FT goals) == 0.0 by mathematical construction.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.stats import binom

from src.models.dixon_coles import GoalModelResult, MAX_GOALS


@dataclass
class JointHalfDistribution:
    p_ft: np.ndarray   # (11, 11)
    p_ht: np.ndarray   # (11, 11)
    p_2h: np.ndarray   # (11, 11)
    # List of (h1, a1, h2, a2, prob) tuples or 4D array for fast exact queries
    p_4d: np.ndarray   # shape (11, 11, 11, 11) -> 14,641 floats (~117 KB)
    lambda_home: float
    lambda_away: float


def build_joint_half_distribution(goal_model: GoalModelResult) -> JointHalfDistribution:
    n = MAX_GOALS + 1
    p_4d = np.zeros((n, n, n, n), dtype=np.float64)
    r_h = goal_model.first_half_share_home
    r_a = goal_model.first_half_share_away

    # Precompute binomial conditional pmf tables: binom_h[h][h1] = P(H1=h1 | H=h)
    binom_h = [binom.pmf(np.arange(h + 1), h, r_h) for h in range(n)]
    binom_a = [binom.pmf(np.arange(a + 1), a, r_a) for a in range(n)]

    for h in range(n):
        bh = binom_h[h]
        for a in range(n):
            p_cell = float(goal_model.p_ft[h, a])
            if p_cell <= 0.0:
                continue
            ba = binom_a[a]
            # Joint conditional P(h1, a1 | h, a)
            cond = np.outer(bh, ba)
            # Mild 1st-half 0-0 tactical caution bump on low-scoring matches, renormalized per fiber
            if h >= 0 and a >= 0:
                cond[0, 0] *= 1.03
            cond /= cond.sum()
            for h1 in range(h + 1):
                h2 = h - h1
                for a1 in range(a + 1):
                    a2 = a - a1
                    p_4d[h1, a1, h2, a2] += p_cell * cond[h1, a1]

    # Final exact normalization
    p_4d /= p_4d.sum()
    p_ht = p_4d.sum(axis=(2, 3))
    p_2h = p_4d.sum(axis=(0, 1))

    return JointHalfDistribution(
        p_ft=goal_model.p_ft,
        p_ht=p_ht,
        p_2h=p_2h,
        p_4d=p_4d,
        lambda_home=goal_model.lambda_home,
        lambda_away=goal_model.lambda_away,
    )
