"""Regression tests for the 9 audited pipeline, calibration, settlement, and parser fixes."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pytest

from src.adapters.iddaa import format_market_name, parse_iddaa_markets
from src.adapters.provider_espn import EspnStatsProvider, parse_espn_90min_scores
from src.coupons.builder import build_five_combined_coupons
from src.coupons.ledger import stage_bankroll_and_coupons
from src.coupons.settle import grade_leg_on_scores
from src.features.derby import DerbySignal
from src.markets.derive import derive_all_markets
from src.markets.parser import classify_iddaa_market
from src.models.calibrator import apply_temperature, calibrate_goal_matrix_1x2
from src.models.corners_cards import build_substat_models
from src.models.dixon_coles import build_dixon_coles_matrix
from src.models.halves import build_joint_half_distribution
from src.resolution.normalizer import detect_category
from src.verify.gates import GateViolationError, atomic_publish_or_fail_closed
from src.verify.schemas import (
    AccuracySummary,
    CouponLeg,
    IddaaMarket,
    IddaaOutcome,
    LastFiveAggregate,
    LastFiveMatchRow,
    PublicSnapshot,
)

ROOT = Path(__file__).resolve().parents[2]
PUBLIC_DIR = ROOT / "data" / "public"


def test_staged_bankroll_does_not_persist_when_publish_gate_fails(tmp_path: Path) -> None:
    snap = PublicSnapshot.model_validate_json((PUBLIC_DIR / "snapshot.json").read_text(encoding="utf-8"))
    archive_dir = tmp_path / "archive"
    public_dir = tmp_path / "public"

    bankroll, commit_bankroll = stage_bankroll_and_coupons(
        archive_dir,
        snapshot=snap,
        cached_matches=[],
        espn_id_to_canonical={},
        now_utc=snap.generated_at_utc,
    )
    # Staging must NOT touch disk
    assert not (archive_dir / "bankroll_state.json").exists()

    # Force a Gate 1 violation (match_count mismatch)
    broken_snap = snap.model_copy(update={"match_count": snap.match_count + 5})
    acc = AccuracySummary(
        updated_at_utc=snap.generated_at_utc,
        graded_match_count=0,
        void_match_count=0,
    )
    with pytest.raises(GateViolationError):
        atomic_publish_or_fail_closed(
            public_dir,
            snapshot=broken_snap,
            accuracy=acc,
            bankroll=bankroll,
            now_utc=snap.generated_at_utc,
        )

    # Because commit_bankroll() was never called after gate failure, archive remains untouched
    assert not (archive_dir / "bankroll_state.json").exists()

    # Once valid publish succeeds, committing writes bankroll_state.json
    atomic_publish_or_fail_closed(
        public_dir,
        snapshot=snap,
        accuracy=acc,
        bankroll=bankroll,
        now_utc=snap.generated_at_utc,
    )
    commit_bankroll()
    assert (archive_dir / "bankroll_state.json").exists()


def test_espn_extra_time_dict_score_without_linescores_never_leaks_to_90m_ft() -> None:
    # Cup match finished 2-1 AET with dict score payload and NO linescores
    comp_et = {"score": {"value": 2.0, "displayValue": "2"}, "linescores": []}
    status_aet = {"name": "STATUS_FULL_TIME", "detail": "AET", "completed": True}
    ft_90, ht, et, pen = parse_espn_90min_scores(comp_et, status_aet)
    assert ft_90 is None, "120-min AET score without linescores must NEVER be stored as 90-min FT"

    # Regular 90-min match with dict score payload parses cleanly
    status_ft = {"name": "STATUS_FULL_TIME", "detail": "FT", "completed": True}
    ft_90_reg, _, _, _ = parse_espn_90min_scores(comp_et, status_ft)
    assert ft_90_reg == 2

    # Verify _parse_event_list also preserves None on AET dict-score schedule events
    provider = EspnStatsProvider()
    events = [
        {
            "id": "999001",
            "date": "2026-12-20T18:00:00Z",
            "competitions": [
                {
                    "date": "2026-12-20T18:00:00Z",
                    "status": {"type": status_aet},
                    "competitors": [
                        {
                            "homeAway": "home",
                            "team": {"id": "10", "displayName": "Club A"},
                            "score": {"value": 2.0, "displayValue": "2"},
                        },
                        {
                            "homeAway": "away",
                            "team": {"id": "20", "displayName": "Club B"},
                            "score": {"value": 1.0, "displayValue": "1"},
                        },
                    ],
                }
            ],
        }
    ]
    parsed = provider._parse_event_list(
        events,
        league_key="eng_fa_cup",
        league_slug="eng.fa",
        lg_name="FA Cup",
        country="GB",
        competition_type="domestic_cup",
        season="2026-27",
        fetched_at=datetime(2026, 12, 21, tzinfo=timezone.utc),
        sha="abc123",
    )
    assert len(parsed) == 1
    assert parsed[0].ft_home is None and parsed[0].ft_away is None


def test_first_half_corner_model_uses_genuine_1h_distribution() -> None:
    now = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
    rows_h = [
        LastFiveMatchRow(
            kickoff_utc=now - timedelta(days=i + 1),
            opponent=f"Opp{i}",
            is_home=True,
            competition="League",
            ft_score="1-0",
            goals_for=1,
            goals_against=0,
            corners_for=6,
            corners_against=4,
        )
        for i in range(5)
    ]
    rows_a = [
        LastFiveMatchRow(
            kickoff_utc=now - timedelta(days=i + 1),
            opponent=f"OppA{i}",
            is_home=False,
            competition="League",
            ft_score="1-1",
            goals_for=1,
            goals_against=1,
            corners_for=5,
            corners_against=5,
        )
        for i in range(5)
    ]
    sub = build_substat_models(
        home_l5=LastFiveAggregate(match_count=5, sample_status="FULL", matches=rows_h),
        away_l5=LastFiveAggregate(match_count=5, sample_status="FULL", matches=rows_a),
        derby=DerbySignal(is_derby=False),
    )
    assert sub.corners is not None and sub.corners_ht is not None
    assert abs(sub.corners_ht.mean_home - sub.corners.mean_home * 0.47) < 0.05
    assert abs(float(sub.corners_ht.p_joint.sum()) - 1.0) < 1e-9

    gm = build_dixon_coles_matrix(1.5, 1.1)
    joint = build_joint_half_distribution(gm)
    mkts = [
        IddaaMarket(
            market_id=1,
            market_type=2,
            market_subtype=801,
            market_key="2_801",
            name="1. Yarı Korner Alt/Üst 4.5",
            line="4.5",
            outcomes=[
                IddaaOutcome(no=1, name="Alt", odds_iddaa=1.85),
                IddaaOutcome(no=2, name="Üst", odds_iddaa=1.85),
            ],
        ),
        IddaaMarket(
            market_id=2,
            market_type=2,
            market_subtype=802,
            market_key="2_802",
            name="Toplam Korner Alt/Üst 4.5",
            line="4.5",
            outcomes=[
                IddaaOutcome(no=1, name="Alt", odds_iddaa=6.50),
                IddaaOutcome(no=2, name="Üst", odds_iddaa=1.08),
            ],
        ),
    ]
    derived, _ = derive_all_markets(
        iddaa_markets=mkts,
        joint=joint,
        substats=sub,
        data_completeness_ratio=1.0,
        stability_ratio=1.0,
        is_partial_sample=False,
        base_rationale="Test",
    )
    p_ht_over = next(o.p_model for o in derived[0].outcomes if o.name == "Üst")
    p_ft_over = next(o.p_model for o in derived[1].outcomes if o.name == "Üst")
    assert p_ht_over is not None and p_ft_over is not None
    assert 0.35 < p_ht_over < 0.65
    assert p_ht_over < p_ft_over


def test_calibrate_goal_matrix_1x2_preserves_4d_invariants() -> None:
    gm = build_dixon_coles_matrix(1.85, 0.95)
    h_idx, a_idx = np.meshgrid(np.arange(11), np.arange(11), indexing="ij")
    raw_1x2 = np.array(
        [
            float(gm.p_ft[h_idx > a_idx].sum()),
            float(gm.p_ft[h_idx == a_idx].sum()),
            float(gm.p_ft[h_idx < a_idx].sum()),
        ]
    )
    expected_cal = apply_temperature(raw_1x2, 1.35)
    gm.p_ft = calibrate_goal_matrix_1x2(gm.p_ft, 1.35)
    got_1x2 = np.array(
        [
            float(gm.p_ft[h_idx > a_idx].sum()),
            float(gm.p_ft[h_idx == a_idx].sum()),
            float(gm.p_ft[h_idx < a_idx].sum()),
        ]
    )
    assert np.allclose(got_1x2, expected_cal, atol=1e-6)
    joint = build_joint_half_distribution(gm)
    assert abs(float(joint.p_4d.sum()) - 1.0) < 1e-9
    for line in (0.5, 1.5, 2.5):
        assert float(joint.p_ht[(h_idx + a_idx) > line].sum()) <= float(joint.p_ft[(h_idx + a_idx) > line].sum()) + 1e-9


def test_market_name_h_placeholder_uzt_lock_and_ht_ft_exact_score() -> None:
    assert format_market_name("Handikaplı Maç Sonucu {h}", "-1") == "Handikaplı Maç Sonucu -1"
    assert format_market_name("Korner Handikap {h}", "0.5") == "Korner Handikap 0.5"
    assert format_market_name("Handikaplı Maç Sonucu {h}", None) == "Handikaplı Maç Sonucu"

    # Event-level MBS propagates into parsed market
    parsed = parse_iddaa_markets(
        [{"i": 1, "t": 1, "st": 1, "mbc": 1, "o": [{"no": 1, "n": "1", "odd": 1.80}, {"no": 2, "n": "0", "odd": 3.40}, {"no": 3, "n": "2", "odd": 4.20}]}],
        {"1_1": {"n": "Maç Sonucu"}},
        event_mbc=3,
    )
    assert parsed[0].mbc == 3

    # Uzt. Dahil goalkeeper saves must be LOCKED, not UNMAPPED
    gk_spec = classify_iddaa_market(
        IddaaMarket(
            market_id=10,
            market_type=2,
            market_subtype=890,
            market_key="2_890",
            name="Kaleci Kurtarışı (Uzt. Dahil)",
            outcomes=[IddaaOutcome(no=1, name="Bernd Leno 3+", odds_iddaa=1.90)],
        )
    )
    assert gk_spec.kind == "LOCKED"

    # 2_718 HT/FT Exact Scores derives coherently from P_4D
    gm = build_dixon_coles_matrix(1.4, 1.1)
    joint = build_joint_half_distribution(gm)
    ht_ft_mkt = IddaaMarket(
        market_id=11,
        market_type=2,
        market_subtype=718,
        market_key="2_718",
        name="1. Yarı/Maç Sonucu Skorları",
        outcomes=[
            IddaaOutcome(no=1, name="0-0 0-0", odds_iddaa=8.50),
            IddaaOutcome(no=2, name="1-0 2-0", odds_iddaa=12.00),
            IddaaOutcome(no=3, name="Diğer", odds_iddaa=1.18),
        ],
    )
    derived, unmapped = derive_all_markets(
        iddaa_markets=[ht_ft_mkt],
        joint=joint,
        substats=build_substat_models(
            home_l5=LastFiveAggregate(match_count=5, sample_status="FULL"),
            away_l5=LastFiveAggregate(match_count=5, sample_status="FULL"),
            derby=DerbySignal(is_derby=False),
        ),
        data_completeness_ratio=1.0,
        stability_ratio=1.0,
        is_partial_sample=False,
        base_rationale="Test",
    )
    assert not unmapped
    assert derived[0].status == "PREDICTED"
    assert abs(sum(o.p_model or 0.0 for o in derived[0].outcomes) - 1.0) < 0.0015


def test_coupon_builder_respects_mbc_and_asian_handicap_void() -> None:
    snap = PublicSnapshot.model_validate_json((PUBLIC_DIR / "snapshot.json").read_text(encoding="utf-8"))
    # Set MBS=4 on every market of the first READY match -> must NOT appear in any 2- or 3-leg coupon
    target_id = next(m.id for m in snap.matches if m.status in ("READY", "PARTIAL"))
    patched_matches = []
    for m in snap.matches:
        if m.id == target_id:
            patched_matches.append(
                m.model_copy(update={"markets": [mk.model_copy(update={"mbc": 4}) for mk in m.markets]})
            )
        else:
            patched_matches.append(m)
    patched_snap = snap.model_copy(update={"matches": patched_matches})
    coupons, _ = build_five_combined_coupons(
        patched_snap,
        round_id=99,
        available_balance_tl=1000.0,
        now_utc=snap.generated_at_utc,
    )
    for c in coupons:
        assert len(c.legs) >= max(l.mbc for l in c.legs)
        if len(c.legs) < 4:
            assert all(l.match_id != target_id for l in c.legs)

    # 2-way whole-line Asian handicap tie -> VOID
    asian_leg = CouponLeg(
        match_id="iddaa_1",
        iddaa_event_id=1,
        kickoff_utc=snap.generated_at_utc,
        league_name="Test",
        home_team="A",
        away_team="B",
        market_key="2_999",
        market_name="Asya Handikap -1",
        line="-1",
        pick="1",
        mbc=1,
        p_model=0.55,
        fair_odds=1.82,
        odds_iddaa=1.90,
        ev=0.045,
        confidence_score=70,
    )
    st, note = grade_leg_on_scores(asian_leg, ft_home=1, ft_away=0)
    assert st == "VOID"
    assert note and "iade" in note.lower()

    # 3-way European handicap tie -> LOST for pick "1", WON for pick "0"
    euro_leg = asian_leg.model_copy(update={"market_key": "2_100", "market_name": "Handikaplı Maç Sonucu -1"})
    st_euro, _ = grade_leg_on_scores(euro_leg, ft_home=1, ft_away=0)
    assert st_euro == "LOST"


def test_detect_category_single_token_acronym_vs_reserve_b() -> None:
    assert detect_category("AB", "Denmark 2nd Division") == "SENIOR_MEN"
    assert detect_category("Real Sociedad B", "Segunda Division") == "RESERVE_B"
    assert detect_category("Sturm Graz II", "2. Liga") == "RESERVE_B"


def test_founding_year_normalization_and_dynamic_league_lookup() -> None:
    from src.resolution.entity_matcher import EntityMatcher
    from src.resolution.normalizer import normalize_team_name

    assert normalize_team_name("US Catanzaro 1929") == "catanzaro"
    assert normalize_team_name("Mantova 1911") == "mantova"
    assert normalize_team_name("Carrarese Calcio 1908") == "carrarese"
    assert normalize_team_name("SS Arezzo") == "arezzo"

    matcher = EntityMatcher(
        ROOT / "data" / "registry" / "team_aliases.json",
        ROOT / "data" / "registry" / "tier1_leagues.json",
    )
    # Dynamic name-pattern lookup works for seasonal/cup competitions without hardcoded IDs
    fa_cup = matcher.lookup_league(999999, "GB", "İngiltere FA Kupası")
    assert fa_cup is not None and fa_cup["league_key"] == "eng_fa_cup"
    gre = matcher.lookup_league(999998, "GR", "Yunanistan Süper Lig")
    assert gre is not None and gre["league_key"] == "gre_super_league"
    # Special outright pseudo-competitions must NEVER match as league fixtures
    assert matcher.lookup_league(72872, "GB", "İngiltere Premier Lig Günlük Bahisler") is None

    # Previously UNMATCHED Serie B, Belgian, Portuguese, and National League teams now resolve cleanly
    for raw, cc, lg in (
        ("US Palermo", "IT", "ita_serie_b"),
        ("US Catanzaro 1929", "IT", "ita_serie_b"),
        ("Union Saint Gilloise", "BE", "bel_pro_league"),
        ("KRC Genk", "BE", "bel_pro_league"),
        ("Mechelen", "BE", "bel_pro_league"),
        ("N. Madeira", "PT", "por_primeira_liga"),
        ("Southend", "GB", "eng_national_league"),
    ):
        entry, err = matcher.resolve_team(raw, country_code=cc, league_key=lg)
        assert entry is not None, f"Failed to resolve {raw}: {err}"


def test_market_prior_blend_prevents_heavy_favorite_over_shrinkage() -> None:
    from src.features.context import ContextAdjustment
    from src.features.h2h import H2HSummary
    from src.features.rest import RestSummary
    from src.models.dixon_coles import compute_expected_goals
    from src.ratings.elo import RatingEngine, TeamRatingState

    engine = RatingEngine()
    hr = TeamRatingState("h", "eng_league_one", elo_overall=1470.0, attack_rating=106.0, defense_rating=102.0)
    ar = TeamRatingState("a", "eng_league_one", elo_overall=1340.0, attack_rating=92.0, defense_rating=94.0)
    l5_h = LastFiveAggregate(match_count=5, sample_status="FULL", avg_goals_for=1.6, avg_goals_against=1.0)
    l5_a = LastFiveAggregate(match_count=5, sample_status="FULL", avg_goals_for=1.0, avg_goals_against=1.5)
    common = dict(
        home_rating=hr,
        away_rating=ar,
        league_key="eng_league_one",
        rating_engine=engine,
        is_neutral_venue=False,
        home_last5_all=l5_h,
        away_last5_all=l5_a,
        home_last5_venue=None,
        away_last5_venue=None,
        derby=DerbySignal(is_derby=False),
        h2h=H2HSummary(),
        home_rest=RestSummary(rest_days=6.0, matches_last_14d=2, fatigue_factor=1.0),
        away_rest=RestSummary(rest_days=6.0, matches_last_14d=2, fatigue_factor=1.0),
        context=ContextAdjustment(),
    )
    lam_h_stat, lam_a_stat, _, _ = compute_expected_goals(**common)
    heavy_markets = [
        IddaaMarket(
            market_id=1,
            market_type=1,
            market_subtype=1,
            market_key="1_1",
            name="Maç Sonucu",
            outcomes=[
                IddaaOutcome(no=1, name="1", odds_iddaa=1.12),
                IddaaOutcome(no=2, name="0", odds_iddaa=6.50),
                IddaaOutcome(no=3, name="2", odds_iddaa=12.00),
            ],
        ),
        IddaaMarket(
            market_id=2,
            market_type=2,
            market_subtype=101,
            market_key="2_101",
            name="Alt/Üst 2.5",
            line="2.5",
            outcomes=[
                IddaaOutcome(no=1, name="Alt", odds_iddaa=2.35),
                IddaaOutcome(no=2, name="Üst", odds_iddaa=1.45),
            ],
        ),
    ]
    lam_h_blend, lam_a_blend, _, _ = compute_expected_goals(**common, iddaa_markets=heavy_markets)
    assert lam_h_blend > lam_h_stat + 0.20, "Heavy favorite market anchor must lift suppressed home lambda"
    assert lam_a_blend < lam_a_stat

