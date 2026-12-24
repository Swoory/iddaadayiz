"""Hybrid Derby Engine (plan.md Section 7.4).

Layer 1: Curated registry data/registry/derbies.json (Turkish & major European derbies).
Layer 2: Data-driven H2H signal (elevated cards/fouls in >= 3 verified H2H matches -> "Potansiyel Yerel Rekabet").
Returns empirical multipliers & transparent Turkish explanation.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from src.resolution.normalizer import fold_text
from src.verify.schemas import CachedMatch


@dataclass
class DerbySignal:
    is_derby: bool = False
    is_potential_rivalry: bool = False
    label: str | None = None
    explanation: str | None = None
    card_mult: float = 1.0
    goal_tempo_mult: float = 1.0
    home_adv_scale: float = 1.0


class DerbyEngine:
    def __init__(self, derbies_path: Path) -> None:
        self.pairs: dict[frozenset[str], dict] = {}
        if derbies_path.exists():
            data = json.loads(derbies_path.read_text(encoding="utf-8"))
            for item in data.get("derbies", []):
                t1, t2 = item["teams"]
                self.pairs[frozenset({fold_text(t1), fold_text(t2)})] = item

    def detect(
        self,
        *,
        home_names: list[str],
        away_names: list[str],
        h2h_matches: list[CachedMatch],
        league_avg_cards: float = 4.2,
    ) -> DerbySignal:
        # Layer 1: Registry match across canonical & alias names
        h_folded = {fold_text(x) for x in home_names if x}
        a_folded = {fold_text(x) for x in away_names if x}
        for hn in h_folded:
            for an in a_folded:
                key = frozenset({hn, an})
                if key in self.pairs:
                    d = self.pairs[key]
                    cm = float(d.get("card_mult", 1.20))
                    gm = float(d.get("goal_tempo_mult", 0.97))
                    hs = float(d.get("home_adv_scale", 0.88))
                    expl = (
                        f"{d['name']} (Tier {d.get('tier', 1)} derbi): "
                        f"kart katsayısı ×{cm:.2f}, tempo ×{gm:.2f}, ev avantajı ölçeği ×{hs:.2f}"
                    )
                    return DerbySignal(
                        is_derby=True,
                        label=d["name"],
                        explanation=expl,
                        card_mult=cm,
                        goal_tempo_mult=gm,
                        home_adv_scale=hs,
                    )

        # Layer 2: Data-driven H2H intensity signal (>= 3 verified H2H matches with card stats)
        h2h_cards: list[float] = []
        for m in h2h_matches:
            if m.home_stats and m.away_stats:
                hy = m.home_stats.yellow_cards
                ay = m.away_stats.yellow_cards
                hr = m.home_stats.red_cards or 0
                ar = m.away_stats.red_cards or 0
                if hy is not None and ay is not None:
                    h2h_cards.append(float(hy + ay + 2 * (hr + ar)))

        if len(h2h_cards) >= 3:
            avg_h2h_cards = sum(h2h_cards) / len(h2h_cards)
            if avg_h2h_cards >= league_avg_cards * 1.25:
                cm = min(1.22, round(avg_h2h_cards / max(1.0, league_avg_cards), 2))
                return DerbySignal(
                    is_derby=False,
                    is_potential_rivalry=True,
                    label="Potansiyel Yerel Rekabet",
                    explanation=(
                        f"H2H verisinde yüksek sertlik ({len(h2h_cards)} maç ort. {avg_h2h_cards:.1f} kart puanı) — "
                        f"kart katsayısı ×{cm:.2f}"
                    ),
                    card_mult=cm,
                    goal_tempo_mult=0.98,
                    home_adv_scale=0.94,
                )

        return DerbySignal()
