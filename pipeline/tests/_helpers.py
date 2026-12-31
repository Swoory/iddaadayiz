"""Shared test helpers (holiday-proof snapshot padding for coupon/Telegram unit tests)."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from src.verify.schemas import (
    LastFiveAggregate,
    MarketOutcomePrediction,
    MarketPrediction,
    MatchPredictionRecord,
    Provenance,
    PublicSnapshot,
    TeamPowerSummary,
)


def load_rich_test_snapshot(public_dir: Path, *, min_ready: int = 18) -> PublicSnapshot:
    """Load live `snapshot.json`, padding deterministically if today is a quiet holiday bulletin."""
    snap = PublicSnapshot.model_validate_json((public_dir / "snapshot.json").read_text(encoding="utf-8"))
    ref_now = snap.generated_at_utc
    min_ko = ref_now + timedelta(minutes=15)
    max_ko = ref_now + timedelta(hours=48)

    ready_in_48h = [
        m
        for m in snap.matches
        if m.status in ("READY", "PARTIAL") and (min_ko < m.kickoff_utc <= max_ko)
    ]
    if len(ready_in_48h) >= min_ready:
        return snap

    needed = min_ready - len(ready_in_48h)
    extra: list[MatchPredictionRecord] = []
    for i in range(needed):
        eid = 990001 + i
        ko = ref_now + timedelta(hours=4 + (i % 24))
        is_t1 = (i % 2 == 0)
        # Alternate between clear home favorite, high-tempo balanced, and strong away favorite
        mode = i % 3
        if mode == 0:
            p1, p0, p2 = 0.60, 0.22, 0.18
            o1, o0, o2 = 1.55, 3.60, 4.80
            ou_u, ou_o, oo_u, oo_o = 0.36, 0.64, 2.20, 1.48
            kg_v, kg_y, ok_v, ok_y = 0.54, 0.46, 1.65, 1.85
            prim_1x2 = "1"
        elif mode == 1:
            p1, p0, p2 = 0.44, 0.28, 0.28
            o1, o0, o2 = 2.05, 3.15, 3.05
            ou_u, ou_o, oo_u, oo_o = 0.35, 0.65, 2.25, 1.45
            kg_v, kg_y, ok_v, ok_y = 0.63, 0.37, 1.50, 2.10
            prim_1x2 = "1"
        else:
            p1, p0, p2 = 0.20, 0.24, 0.56
            o1, o0, o2 = 4.20, 3.45, 1.64
            ou_u, ou_o, oo_u, oo_o = 0.58, 0.42, 1.68, 1.88
            kg_v, kg_y, ok_v, ok_y = 0.44, 0.56, 1.95, 1.62
            prim_1x2 = "2"

        mkts = [
            MarketPrediction(
                market_key="1_1",
                market_name="Maç Sonucu",
                mbc=1,
                group="Ana",
                status="PREDICTED",
                is_core_market=True,
                primary_pick=prim_1x2,
                primary_prob=max(p1, p0, p2),
                confidence_score=78,
                confidence_label="Yüksek",
                outcomes=[
                    MarketOutcomePrediction(name="1", p_model=p1, fair_odds=round(1 / p1, 2), odds_iddaa=o1, is_tradable=True),
                    MarketOutcomePrediction(name="0", p_model=p0, fair_odds=round(1 / p0, 2), odds_iddaa=o0, is_tradable=True),
                    MarketOutcomePrediction(name="2", p_model=p2, fair_odds=round(1 / p2, 2), odds_iddaa=o2, is_tradable=True),
                ],
            ),
            MarketPrediction(
                market_key="2_101",
                market_name="Alt/Üst 2.5",
                line="2.5",
                mbc=1,
                group="Gol",
                status="PREDICTED",
                is_core_market=True,
                primary_pick="Üst" if ou_o >= ou_u else "Alt",
                primary_prob=max(ou_u, ou_o),
                confidence_score=76,
                confidence_label="Yüksek",
                outcomes=[
                    MarketOutcomePrediction(name="Alt", p_model=ou_u, fair_odds=round(1 / ou_u, 2), odds_iddaa=oo_u, is_tradable=True),
                    MarketOutcomePrediction(name="Üst", p_model=ou_o, fair_odds=round(1 / ou_o, 2), odds_iddaa=oo_o, is_tradable=True),
                ],
            ),
            MarketPrediction(
                market_key="2_89",
                market_name="Karşılıklı Gol",
                mbc=1,
                group="Ana",
                status="PREDICTED",
                is_core_market=True,
                primary_pick="Var" if kg_v >= kg_y else "Yok",
                primary_prob=max(kg_v, kg_y),
                confidence_score=74,
                confidence_label="Yüksek",
                outcomes=[
                    MarketOutcomePrediction(name="Var", p_model=kg_v, fair_odds=round(1 / kg_v, 2), odds_iddaa=ok_v, is_tradable=True),
                    MarketOutcomePrediction(name="Yok", p_model=kg_y, fair_odds=round(1 / kg_y, 2), odds_iddaa=ok_y, is_tradable=True),
                ],
            ),
        ]
        extra.append(
            MatchPredictionRecord(
                id=f"iddaa_{eid}",
                iddaa_event_id=eid,
                tier=1 if is_t1 else 2,
                competition_id=100 + (i % 4),
                league_key="eng_premier_league" if is_t1 else "eng_championship",
                league_name="İngiltere Premier Lig" if is_t1 else "İngiltere Championship",
                country_code="GB",
                category="SENIOR_MEN",
                kickoff_utc=ko,
                home_team=f"TestHome {i + 1}",
                away_team=f"TestAway {i + 1}",
                home_canonical_id=f"gb_testhome_{i + 1}",
                away_canonical_id=f"gb_testaway_{i + 1}",
                status="READY",
                core_max_confidence=78,
                home_power=TeamPowerSummary(elo_overall=1620.0 + i * 5, attack_rating=110.0, defense_rating=105.0),
                away_power=TeamPowerSummary(elo_overall=1510.0 + i * 3, attack_rating=100.0, defense_rating=98.0),
                home_last5_all=LastFiveAggregate(match_count=5, sample_status="FULL", avg_goals_for=1.8, avg_goals_against=1.0),
                away_last5_all=LastFiveAggregate(match_count=5, sample_status="FULL", avg_goals_for=1.2, avg_goals_against=1.5),
                markets=mkts,
                provenance=[Provenance(source="iddaa", source_id=str(eid), fetched_at=ref_now)],
            )
        )

    all_matches = [*snap.matches, *extra]
    return snap.model_copy(
        update={
            "match_count": len(all_matches),
            "ready_count": sum(1 for m in all_matches if m.status in ("READY", "PARTIAL")),
            "tier1_count": sum(1 for m in all_matches if m.tier == 1),
            "matches": all_matches,
        }
    )
