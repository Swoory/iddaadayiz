"""Phase 3 tests: 4D half-tensor invariants, all market derivations, vig non-blocking, walk-forward backtest, VOID grading."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from src.adapters.bootstrap import load_all_cached_matches
from src.archive.append_predictions import append_pre_kickoff_predictions
from src.archive.grade import grade_archive_and_build_accuracy
from src.archive.metrics import run_walk_forward_backtest
from src.features.derby import DerbyEngine
from src.markets.derive import derive_all_markets
from src.models.corners_cards import SubStatModels
from src.models.dixon_coles import build_dixon_coles_matrix
from src.models.halves import build_joint_half_distribution
from src.verify.gates import verify_snapshot
from src.verify.schemas import (
    CachedMatch,
    IddaaMarket,
    IddaaOutcome,
    LastFiveAggregate,
    MatchPredictionRecord,
    Provenance,
    PublicSnapshot,
)

ROOT = Path(__file__).resolve().parents[2]
DERBIES_PATH = ROOT / "data" / "registry" / "derbies.json"
PUBLIC_DIR = ROOT / "data" / "public"


def test_joint_4d_half_tensor_mathematical_invariants() -> None:
    gm = build_dixon_coles_matrix(1.65, 1.15, rho=-0.08, first_half_share_home=0.45, first_half_share_away=0.44)
    joint = build_joint_half_distribution(gm)

    # 1. Total probability == 1.0
    assert abs(float(joint.p_ft.sum()) - 1.0) < 1e-9
    assert abs(float(joint.p_ht.sum()) - 1.0) < 1e-9
    assert abs(float(joint.p_2h.sum()) - 1.0) < 1e-9
    assert abs(float(joint.p_4d.sum()) - 1.0) < 1e-9

    # 2. Marginal of 4D over h1+h2=h, a1+a2=a equals P_FT exactly
    reconstructed = np.zeros((11, 11))
    for h1 in range(11):
        for a1 in range(11):
            for h2 in range(11 - h1):
                for a2 in range(11 - a1):
                    reconstructed[h1 + h2, a1 + a2] += joint.p_4d[h1, a1, h2, a2]
    assert np.allclose(reconstructed, joint.p_ft, atol=1e-9)

    # 3. HT Over X must NEVER exceed FT Over X
    hi, ai = np.meshgrid(np.arange(11), np.arange(11), indexing="ij")
    for line in (0.5, 1.5, 2.5, 3.5):
        p_ht_over = float(joint.p_ht[(hi + ai) > line].sum())
        p_ft_over = float(joint.p_ft[(hi + ai) > line].sum())
        assert p_ht_over <= p_ft_over + 1e-9


def test_vig_and_extreme_odds_divergence_never_blocks_prediction() -> None:
    gm = build_dixon_coles_matrix(1.9, 0.9)
    joint = build_joint_half_distribution(gm)
    # Deliberately extreme/distorted iddaa odds with huge vig & opposite favorite
    markets = [
        IddaaMarket(
            market_id=1,
            market_type=1,
            market_subtype=1,
            market_key="1_1",
            name="Maç Sonucu",
            outcomes=[
                IddaaOutcome(no=1, name="1", odds_iddaa=4.50, is_tradable=True),
                IddaaOutcome(no=2, name="0", odds_iddaa=3.00, is_tradable=True),
                IddaaOutcome(no=3, name="2", odds_iddaa=1.25, is_tradable=True),
            ],
        ),
        IddaaMarket(
            market_id=2,
            market_type=2,
            market_subtype=999,
            market_key="2_999",
            name="Oyuncu Gol Atar",
            outcomes=[IddaaOutcome(no=1, name="Oyuncu A", odds_iddaa=2.40, is_tradable=True)],
        ),
    ]
    derived, _ = derive_all_markets(
        iddaa_markets=markets,
        joint=joint,
        substats=SubStatModels(),
        data_completeness_ratio=1.0,
        stability_ratio=1.0,
        is_partial_sample=False,
        base_rationale="Test dayanak",
    )
    ms_mkt = derived[0]
    assert ms_mkt.status == "PREDICTED", "High vig/divergence must NEVER block prediction"
    assert ms_mkt.primary_pick == "1"  # max p_model
    assert ms_mkt.divergence_note == "Oranla yüksek sapma"

    player_mkt = derived[1]
    assert player_mkt.status == "LOCKED_NO_DATA"
    assert player_mkt.primary_pick is None


def test_archive_append_and_void_grading(tmp_path: Path) -> None:
    t0 = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
    ko = t0 + timedelta(hours=3)
    gm = build_dixon_coles_matrix(1.5, 1.2)
    joint = build_joint_half_distribution(gm)
    mkts, _ = derive_all_markets(
        iddaa_markets=[
            IddaaMarket(
                market_id=1,
                market_type=1,
                market_subtype=1,
                market_key="1_1",
                name="Maç Sonucu",
                outcomes=[
                    IddaaOutcome(no=1, name="1", odds_iddaa=2.10),
                    IddaaOutcome(no=2, name="0", odds_iddaa=3.30),
                    IddaaOutcome(no=3, name="2", odds_iddaa=3.40),
                ],
            )
        ],
        joint=joint,
        substats=SubStatModels(),
        data_completeness_ratio=1.0,
        stability_ratio=1.0,
        is_partial_sample=False,
        base_rationale="Test",
    )
    rec = MatchPredictionRecord(
        id="iddaa_777",
        iddaa_event_id=777,
        tier=1,
        competition_id=584,
        league_key="tur_super_lig",
        league_name="Türkiye Süper Lig",
        country_code="TR",
        category="SENIOR_MEN",
        kickoff_utc=ko,
        home_team="A",
        away_team="B",
        home_canonical_id="canon_a",
        away_canonical_id="canon_b",
        status="READY",
        home_last5_all=LastFiveAggregate(match_count=5, sample_status="FULL"),
        away_last5_all=LastFiveAggregate(match_count=5, sample_status="FULL"),
        markets=mkts,
        provenance=[Provenance(source="iddaa", source_id="777", fetched_at=t0)],
    )
    assert append_pre_kickoff_predictions(tmp_path, [rec], now_utc=t0) == 1

    # Postponed match must be graded as VOID (0 graded, 1 void)
    postponed_cm = CachedMatch(
        match_id="espn:777",
        season="2026-27",
        league_key="tur_super_lig",
        competition_name="Turkish Super Lig",
        competition_type="league",
        country="TR",
        kickoff_utc=ko,
        home_team_id="espn:1",
        home_team_name="A",
        away_team_id="espn:2",
        away_team_name="B",
        status="POSTPONED",
        provenance=Provenance(source="espn", source_id="777", fetched_at=ko + timedelta(hours=4)),
    )
    acc = grade_archive_and_build_accuracy(
        tmp_path,
        [postponed_cm],
        {"1": "canon_a", "2": "canon_b"},
        now_utc=ko + timedelta(hours=5),
    )
    assert acc.graded_match_count == 0
    assert acc.void_match_count == 1


def test_walk_forward_backtest_real_cache() -> None:
    matches = load_all_cached_matches()
    derby = DerbyEngine(DERBIES_PATH)
    res = run_walk_forward_backtest(
        matches,
        derby,
        league_keys={"tur_super_lig", "eng_premier_league"},
        max_eval_matches=60,
    )
    assert res["evaluated"] >= 20
    assert 0.25 <= res["ms_1x2_brier"] <= 0.85
    assert 0.50 <= res["ms_1x2_logloss"] <= 1.50


def test_live_public_snapshot_passes_all_gates() -> None:
    from src.verify.gates import verify_accuracy, verify_bankroll
    from src.verify.schemas import AccuracySummary, PublicBankroll

    snap_path = PUBLIC_DIR / "snapshot.json"
    assert snap_path.exists(), "Run `python -m src.main full` to generate real live snapshot.json"
    snap = PublicSnapshot.model_validate_json(snap_path.read_text(encoding="utf-8"))
    assert snap.match_count >= 0
    assert snap.ready_count >= 0
    # Verify all Gate 1–3 invariants against snapshot generation timestamp
    verify_snapshot(snap, now_utc=snap.generated_at_utc)
    if (PUBLIC_DIR / "accuracy.json").exists():
        verify_accuracy(AccuracySummary.model_validate_json((PUBLIC_DIR / "accuracy.json").read_text(encoding="utf-8")))
    if (PUBLIC_DIR / "bankroll.json").exists():
        verify_bankroll(PublicBankroll.model_validate_json((PUBLIC_DIR / "bankroll.json").read_text(encoding="utf-8")))
