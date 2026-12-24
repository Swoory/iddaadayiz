"""Neutral venue detection (`is_neutral_venue`) per plan.md Section 7.1."""

from __future__ import annotations

from typing import Any

from src.resolution.normalizer import fold_text

NEUTRAL_KEYWORDS = (
    "super kupa",
    "super cup",
    "supercopa",
    "supercoppa",
    "community shield",
    "finalissima",
    "dunya kupasi",
    "world cup",
    "avrupa sampiyonasi",
    "euro 20",
    "finali",
)


def detect_neutral_venue(
    *,
    competition_name: str,
    espn_neutral_site: bool = False,
    betradar_inv: bool = False,
    competition_type: str = "league",
) -> tuple[bool, str | None]:
    """Return (is_neutral_venue, turkish_note_or_none)."""
    folded = fold_text(competition_name)
    by_kw = any(kw in folded for kw in NEUTRAL_KEYWORDS) and competition_type != "league"
    is_neutral = bool(espn_neutral_site or betradar_inv or by_kw)
    if is_neutral:
        return True, "Tarafsız saha — ev avantajı devre dışı"
    return False, None
