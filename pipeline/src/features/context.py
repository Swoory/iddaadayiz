"""Optional verified context factors (lineups, manager, injuries).

If unverified/absent, effect is strictly 0.0 and a neutral Turkish note is returned.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class ContextAdjustment:
    home_attack_mult: float = 1.0
    away_attack_mult: float = 1.0
    notes: list[str] = None  # type: ignore[assignment]
    has_official_lineup: bool = False
    new_coach_uncertainty: bool = False

    def __post_init__(self) -> None:
        if self.notes is None:
            self.notes = []


def build_context_adjustment(betradar_ctx: dict[str, Any] | None) -> ContextAdjustment:
    if not betradar_ctx:
        return ContextAdjustment(
            notes=["Kadro/sakatlık verisi doğrulanmadı (etki = 0)"]
        )

    notes: list[str] = []
    official_xi = bool(betradar_ctx.get("official_lineup_ready", False))
    hm = betradar_ctx.get("home_manager")
    am = betradar_ctx.get("away_manager")
    hf = betradar_ctx.get("home_formation")
    af = betradar_ctx.get("away_formation")

    if official_xi:
        notes.append("Resmi ilk 11 doğrulandı")
    else:
        notes.append("Resmi ilk 11 henüz açıklanmadı (etki = 0)")

    if hm or am:
        parts = []
        if hm:
            parts.append(f"Ev TD: {hm}" + (f" ({hf})" if hf else ""))
        if am:
            parts.append(f"Dep TD: {am}" + (f" ({af})" if af else ""))
        notes.append(" · ".join(parts))

    return ContextAdjustment(
        home_attack_mult=1.0,
        away_attack_mult=1.0,
        notes=notes,
        has_official_lineup=official_xi,
        new_coach_uncertainty=False,
    )
