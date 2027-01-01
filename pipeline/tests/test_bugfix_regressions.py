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
from tests._helpers import load_rich_test_snapshot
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
    snap = load_rich_test_snapshot(PUBLIC_DIR)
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
    snap = load_rich_test_snapshot(PUBLIC_DIR)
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


def test_espn_ht_score_derived_from_goal_details_when_linescores_empty() -> None:
    from src.adapters.provider_espn import derive_ht_scores_from_goal_events

    # Real Porto 3-1 Nacional scoringPlay details (12', 20', 33', 49') -> verified HT 2-1
    details = [
        {"scoringPlay": True, "shootout": False, "team": {"id": "437"}, "clock": {"displayValue": "12'"}},
        {"scoringPlay": True, "shootout": False, "team": {"id": "3472"}, "clock": {"displayValue": "20'"}},
        {"scoringPlay": True, "shootout": False, "team": {"id": "437"}, "clock": {"displayValue": "33'"}},
        {"scoringPlay": True, "shootout": False, "team": {"id": "437"}, "clock": {"displayValue": "49'"}},
        {"scoringPlay": False, "yellowCard": True, "team": {"id": "3472"}, "clock": {"displayValue": "70'"}},
    ]
    assert derive_ht_scores_from_goal_events(
        details, home_team_id="437", away_team_id="3472", ft_home=3, ft_away=1
    ) == (2, 1)

    # 0-0 FT mathematically guarantees 0-0 HT even with empty details
    assert derive_ht_scores_from_goal_events(
        [], home_team_id="437", away_team_id="3472", ft_home=0, ft_away=0
    ) == (0, 0)

    # Fail-closed: if goal counts don't match (ft_home, ft_away), return (None, None)
    assert derive_ht_scores_from_goal_events(
        details[:2], home_team_id="437", away_team_id="3472", ft_home=3, ft_away=1
    ) == (None, None)


def test_coupon_builder_devig_favorites_closed_heavy_fav_and_hard_reuse_cap() -> None:
    from collections import Counter
    from src.coupons.builder import _extract_candidates, _match_favorite_profile
    from src.verify.schemas import MarketOutcomePrediction, MarketPrediction, MatchPredictionRecord

    now = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
    ko = now + timedelta(hours=6)

    # 1. Closed MS 1 heavy favorite (Porto vs Nacional: 1=None, 0=9.55, 2=17.60) must block ALL Under picks
    m_porto = MatchPredictionRecord(
        id="iddaa_90001",
        iddaa_event_id=90001,
        tier=1,
        competition_id=10,
        league_key="por_primeira_liga",
        league_name="Portekiz Premier Lig",
        country_code="PT",
        category="SENIOR_MEN",
        kickoff_utc=ko,
        home_team="Porto",
        away_team="N. Madeira",
        home_canonical_id="pt_porto",
        away_canonical_id="pt_nacional",
        status="READY",
        markets=[
            MarketPrediction(
                market_key="1_1",
                market_name="Maç Sonucu",
                group="Ana",
                status="PREDICTED",
                is_core_market=True,
                primary_pick="1",
                confidence_score=80,
                outcomes=[
                    MarketOutcomePrediction(name="1", p_model=0.65, fair_odds=1.54, odds_iddaa=None, is_tradable=False),
                    MarketOutcomePrediction(name="0", p_model=0.20, fair_odds=5.0, odds_iddaa=9.55, is_tradable=True),
                    MarketOutcomePrediction(name="2", p_model=0.15, fair_odds=6.67, odds_iddaa=17.6, is_tradable=True),
                ],
            ),
            MarketPrediction(
                market_key="2_101",
                market_name="Alt/Üst 2.5",
                line="2.5",
                group="Gol",
                status="PREDICTED",
                is_core_market=True,
                primary_pick="Alt",
                confidence_score=75,
                outcomes=[
                    MarketOutcomePrediction(name="Alt", p_model=0.60, fair_odds=1.67, odds_iddaa=1.70, is_tradable=True),
                    MarketOutcomePrediction(name="Üst", p_model=0.40, fair_odds=2.50, odds_iddaa=1.80, is_tradable=True),
                ],
            ),
            MarketPrediction(
                market_key="2_60",
                market_name="1. Yarı Alt/Üst 1.5",
                line="1.5",
                group="İY / Yarılar",
                status="PREDICTED",
                primary_pick="Alt",
                confidence_score=75,
                outcomes=[
                    MarketOutcomePrediction(name="Alt", p_model=0.60, fair_odds=1.67, odds_iddaa=1.70, is_tradable=True),
                    MarketOutcomePrediction(name="Üst", p_model=0.40, fair_odds=2.50, odds_iddaa=1.80, is_tradable=True),
                ],
            ),
        ],
    )
    fav, heavy, strong, _, _, _, _ = _match_favorite_profile(m_porto)
    assert fav == "1" and heavy == "1" and strong is True

    # 2. Strong away favorite (Maritimo vs Braga: 1=4.76, 0=3.70, 2=1.45 -> ~17% vig)
    # Must ALLOW Braga MS 2 via de-vigged edge, and BLOCK underdog Ev 0.5 Üst & KG Var!
    m_braga = MatchPredictionRecord(
        id="iddaa_90002",
        iddaa_event_id=90002,
        tier=1,
        competition_id=10,
        league_key="por_primeira_liga",
        league_name="Portekiz Premier Lig",
        country_code="PT",
        category="SENIOR_MEN",
        kickoff_utc=ko + timedelta(hours=1),
        home_team="Maritimo",
        away_team="Braga",
        home_canonical_id="pt_maritimo",
        away_canonical_id="pt_braga",
        status="READY",
        markets=[
            MarketPrediction(
                market_key="1_1",
                market_name="Maç Sonucu",
                group="Ana",
                status="PREDICTED",
                is_core_market=True,
                primary_pick="2",
                confidence_score=76,
                outcomes=[
                    MarketOutcomePrediction(name="1", p_model=0.18, fair_odds=5.56, odds_iddaa=4.76, is_tradable=True),
                    MarketOutcomePrediction(name="0", p_model=0.22, fair_odds=4.55, odds_iddaa=3.70, is_tradable=True),
                    MarketOutcomePrediction(name="2", p_model=0.60, fair_odds=1.67, odds_iddaa=1.45, is_tradable=True),
                ],
            ),
            MarketPrediction(
                market_key="2_603",
                market_name="Ev Sahibi Alt/Üst 0.5",
                line="0.5",
                group="Gol",
                status="PREDICTED",
                primary_pick="Üst",
                confidence_score=74,
                outcomes=[
                    MarketOutcomePrediction(name="Alt", p_model=0.28, fair_odds=3.57, odds_iddaa=2.35, is_tradable=True),
                    MarketOutcomePrediction(name="Üst", p_model=0.72, fair_odds=1.39, odds_iddaa=1.43, is_tradable=True),
                ],
            ),
            MarketPrediction(
                market_key="2_89",
                market_name="Karşılıklı Gol",
                group="Ana",
                status="PREDICTED",
                is_core_market=True,
                primary_pick="Var",
                confidence_score=74,
                outcomes=[
                    MarketOutcomePrediction(name="Var", p_model=0.61, fair_odds=1.64, odds_iddaa=1.66, is_tradable=True),
                    MarketOutcomePrediction(name="Yok", p_model=0.39, fair_odds=2.56, odds_iddaa=1.80, is_tradable=True),
                ],
            ),
        ],
    )

    m_third = m_braga.model_copy(
        update={
            "id": "iddaa_90003",
            "iddaa_event_id": 90003,
            "home_team": "Wrexham",
            "away_team": "Blackburn",
            "markets": [
                MarketPrediction(
                    market_key="1_1",
                    market_name="Maç Sonucu",
                    group="Ana",
                    status="PREDICTED",
                    is_core_market=True,
                    primary_pick="1",
                    confidence_score=75,
                    outcomes=[
                        MarketOutcomePrediction(name="1", p_model=0.58, fair_odds=1.72, odds_iddaa=1.60, is_tradable=True),
                        MarketOutcomePrediction(name="0", p_model=0.24, fair_odds=4.17, odds_iddaa=3.27, is_tradable=True),
                        MarketOutcomePrediction(name="2", p_model=0.18, fair_odds=5.56, odds_iddaa=4.15, is_tradable=True),
                    ],
                ),
                MarketPrediction(
                    market_key="2_101",
                    market_name="Alt/Üst 2.5",
                    line="2.5",
                    group="Gol",
                    status="PREDICTED",
                    is_core_market=True,
                    primary_pick="Üst",
                    confidence_score=72,
                    outcomes=[
                        MarketOutcomePrediction(name="Alt", p_model=0.45, fair_odds=2.22, odds_iddaa=1.75, is_tradable=True),
                        MarketOutcomePrediction(name="Üst", p_model=0.55, fair_odds=1.82, odds_iddaa=1.78, is_tradable=True),
                    ],
                ),
            ],
        }
    )

    mini_snap = PublicSnapshot(
        generated_at_utc=now,
        mode="refresh",
        active_season="2026-27",
        match_count=3,
        ready_count=3,
        tier1_count=3,
        matches=[m_porto, m_braga, m_third],
    )
    cands = _extract_candidates(mini_snap, now_utc=now, horizon_hours=48)
    assert not any(c.match.id == "iddaa_90001" and c.is_under for c in cands), "Closed-odd heavy fav must block Under"
    assert any(c.match.id == "iddaa_90002" and c.market_key == "1_1" and c.pick == "2" for c in cands), "De-vigged Braga MS 2 must be allowed"
    assert not any(c.match.id == "iddaa_90002" and c.market_key in ("2_603", "2_89") for c in cands), "Underdog Ev 0.5 Üst & KG Var must be blocked"

    # 3. Hard portfolio exposure cap: on a small 3-match bulletin, NO match may ever appear in > 2 coupons!
    coupons, _ = build_five_combined_coupons(mini_snap, round_id=9, available_balance_tl=5000.0, now_utc=now)
    reuse = Counter(l.match_id for c in coupons for l in c.legs)
    assert all(cnt <= 2 for cnt in reuse.values()), f"Match reuse exceeded hard cap 2: {reuse}"


def test_audit_23_unmatched_aliases_cross_border_and_official_pro_b_teams() -> None:
    from src.resolution.entity_matcher import EntityMatcher
    from src.verify.schemas import CachedMatch, IddaaFixture, Provenance

    matcher = EntityMatcher(
        ROOT / "data" / "registry" / "team_aliases.json",
        ROOT / "data" / "registry" / "tier1_leagues.json",
    )

    # All newly curated aliases must resolve cleanly in their leagues
    for raw, cc, lg in (
        ("Inter", "IT", "ita_serie_a"),
        ("Marsilya", "FR", "fra_ligue_1"),
        ("Vitoria Guimaraes", "PT", "por_primeira_liga"),
        ("A. de Viseu", "PT", "por_primeira_liga"),
        ("Santander", "ES", "esp_la_liga"),
        ("S.Gijon", "ES", "esp_la_liga_2"),
        ("Deportivo La Coruna", "ES", "esp_la_liga"),
        ("CE Sabadell FC", "ES", "esp_la_liga_2"),
        ("Club Deportivo Eldense", "ES", "esp_la_liga_2"),
        ("AD Ceuta", "ES", "esp_la_liga_2"),
        ("Oxford", "GB", "eng_league_one"),
        ("Fleetwood", "GB", "eng_league_two"),
        ("Wellington P", "AU", "aus_a_league"),
        ("Newcastle United Jets", "AU", "aus_a_league"),
        ("Ahli Saudi", "SA", "ksa_pro_league"),
        ("AL Draih", "SA", "ksa_pro_league"),
        ("AL Shabab FC (KSA)", "SA", "ksa_pro_league"),
        ("AL Qadisiyah FC", "SA", "ksa_pro_league"),
        ("AL Khaleej Saihat FC", "SA", "ksa_pro_league"),
        ("P. Thistle", "GB", "sco_championship"),
        ("G. Morton", "GB", "sco_championship"),
        ("Inverness", "GB", "sco_championship"),
        ("Clermont", "FR", "fra_ligue_2"),
        ("Rodez AF", "FR", "fra_ligue_2"),
        ("Dijon", "FR", "fra_ligue_2"),
    ):
        entry, err = matcher.resolve_team(raw, country_code=cc, league_key=lg)
        assert entry is not None, f"Failed to resolve {raw} ({cc}, {lg}): {err}"

    # Cross-border country compatibility: Wellington Phoenix (NZ/AU), AS Monaco (MC/FR), FC Andorra (AD/ES)
    e_wp, _ = matcher.resolve_team("Wellington P", country_code="NZ", league_key="aus_a_league")
    assert e_wp is not None and e_wp.espn_id == "8352"

    # Official La Liga 2 B-team vs A-team fixture resolves ONLY when ESPN confirms exact B-team ID
    ko = datetime(2027, 1, 2, 13, 0, tzinfo=timezone.utc)
    fx_rsb = IddaaFixture(
        event_id=3425739,
        version=1,
        competition_id=1951,
        competition_name="İspanya La Liga 2",
        country_code="ES",
        home_name="Eibar",
        away_name="Real Sociedad B",
        kickoff_utc=ko,
        provenance=Provenance(source="iddaa", source_id="3425739", fetched_at=ko),
    )
    espn_rsb = CachedMatch(
        match_id="espn:777001",
        season="2026-27",
        league_key="esp_la_liga_2",
        competition_name="Spanish LALIGA 2",
        competition_type="league",
        country="ES",
        category="RESERVE_B",
        kickoff_utc=ko,
        home_team_id="espn:3752",
        home_team_name="Eibar",
        away_team_id="espn:20983",
        away_team_name="Real Sociedad II",
        status="SCHEDULED",
        provenance=Provenance(source="espn", source_id="777001", fetched_at=ko),
    )
    res = matcher.resolve_fixture(fx_rsb, [espn_rsb])
    assert res.matched is True, f"Official La Liga 2 B-team fixture failed: {res.reason}"
    assert res.away_canonical_id and "20983" in res.away_canonical_id

    # Parent A-team cross-matching MUST still be hard-blocked (Real Madrid B != Real Madrid)
    bad_b, _ = matcher.resolve_team(
        "Real Madrid B", country_code="ES", league_key="esp_la_liga_2", allow_pro_b_team=True
    )
    assert bad_b is None


def test_ht_ft_exact_score_4plus_buckets_and_throwin_goalkick_locked() -> None:
    gm = build_dixon_coles_matrix(1.5, 1.1)
    joint = build_joint_half_distribution(gm)
    mkt_718 = IddaaMarket(
        market_id=20,
        market_type=2,
        market_subtype=718,
        market_key="2_718",
        name="1. Yarı/Maç Sonucu Skorları",
        outcomes=[
            IddaaOutcome(no=1, name="0-0 0-0", odds_iddaa=8.5),
            IddaaOutcome(no=2, name="0:0 4+", odds_iddaa=22.0),
            IddaaOutcome(no=3, name="1-0 4+", odds_iddaa=14.0),
            IddaaOutcome(no=4, name="4+ 4+", odds_iddaa=18.0),
        ],
    )
    mkt_917 = IddaaMarket(
        market_id=21,
        market_type=2,
        market_subtype=917,
        market_key="2_917",
        name="Ev Sahibi Taç Atışı Alt/Üst 18.5",
        line="18.5",
        outcomes=[
            IddaaOutcome(no=1, name="Alt", odds_iddaa=1.80),
            IddaaOutcome(no=2, name="Üst", odds_iddaa=1.80),
        ],
    )
    mkt_918 = IddaaMarket(
        market_id=22,
        market_type=2,
        market_subtype=918,
        market_key="2_918",
        name="Takım Kale Vuruşu Alt/Üst 8.5",
        line="8.5",
        outcomes=[
            IddaaOutcome(no=1, name="Alt", odds_iddaa=1.80),
            IddaaOutcome(no=2, name="Üst", odds_iddaa=1.80),
        ],
    )
    derived, unmapped = derive_all_markets(
        iddaa_markets=[mkt_718, mkt_917, mkt_918],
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
    assert all(o.p_model is not None and o.p_model > 0 for o in derived[0].outcomes)
    assert derived[1].status == "LOCKED_NO_DATA"
    assert derived[2].status == "LOCKED_NO_DATA"


def test_sharp_two_leg_coupon_builder_and_per_market_calibrator() -> None:
    from src.coupons.telegram_notify import MAX_COPY_TEXT_LEN, _build_coupon_copy_text

    snap = load_rich_test_snapshot(PUBLIC_DIR)
    coupons, _ = build_five_combined_coupons(
        snap,
        round_id=50,
        available_balance_tl=5000.0,
        now_utc=snap.generated_at_utc,
    )
    assert len(coupons) == 5
    for c in coupons:
        if c.slot <= 4:
            assert len(c.legs) <= 3  # 2-leg sharp core (3 only on MBS=3 fallback)
        else:
            # Kupon 5 · Yüksek Güven 10+ Oran (Seçenek B)
            assert c.stake_tl == 100.0, f"Kupon 5 must stay at minimum 100 TL stake, got {c.stake_tl}"
            assert c.initial_total_odds >= 10.0, f"Kupon 5 on rich bulletin must reach 10+ odds, got {c.initial_total_odds}"
            assert 4 <= len(c.legs) <= 8
            for leg in c.legs:
                assert leg.confidence_score >= 72
                assert leg.p_model >= 0.56
            copy_txt = _build_coupon_copy_text(c)
            assert len(copy_txt) <= MAX_COPY_TEXT_LEN
            assert len(copy_txt.splitlines()) == len(c.legs) + 1
            assert "…" not in copy_txt

    # Per-market Platt/Dirichlet walk-forward calibrator preserves P_FT normalization
    from src.models.calibrator import CalibrationReport, calibrate_goal_matrix_suite

    gm = build_dixon_coles_matrix(1.6, 1.1)
    suite = {
        "1_1": CalibrationReport(
            enabled=True,
            temperature=0.82,
            class_bias=(-0.15, -0.02),
            sample_count=140,
            raw_brier=0.61,
            raw_logloss=1.02,
            cal_brier=0.60,
            cal_logloss=1.01,
            note="Test",
        ),
        "2_101": CalibrationReport(
            enabled=False, temperature=1.0, sample_count=140, raw_brier=0.49, raw_logloss=0.68, cal_brier=0.49, cal_logloss=0.68, note="Raw"
        ),
        "2_89": CalibrationReport(
            enabled=False, temperature=1.0, sample_count=140, raw_brier=0.50, raw_logloss=0.69, cal_brier=0.50, cal_logloss=0.69, note="Raw"
        ),
    }
    cal_ft = calibrate_goal_matrix_suite(gm.p_ft, suite)
    assert abs(float(cal_ft.sum()) - 1.0) < 1e-9
    assert float(cal_ft.min()) >= 0.0


def test_1h_cards_shot_ou_half_handicap_locked_and_combo_dc_ou_no_digit_collision(tmp_path: Path) -> None:
    from src.archive.append_predictions import append_pre_kickoff_predictions
    from src.coupons.ledger import update_bankroll_and_coupons
    from src.verify.schemas import MatchPredictionRecord, Provenance

    # 1. 1st-half cards (2_865), shot O/U, and 1st-half handicap MUST lock as LOCKED_NO_DATA
    for m_key, m_name, m_line in (
        ("2_865", "1. Yarı Toplam Kart Altı/Üstü 1.5", "1.5"),
        ("2_910", "Ev Sahibi Şut Alt/Üst 12.5", "12.5"),
        ("2_911", "1. Yarı Handikaplı Maç Sonucu 0:1", "0:1"),
    ):
        spec = classify_iddaa_market(
            IddaaMarket(
                market_id=1,
                market_type=2,
                market_subtype=865,
                market_key=m_key,
                name=m_name,
                line=m_line,
                outcomes=[IddaaOutcome(no=1, name="Alt", odds_iddaa=1.80), IddaaOutcome(no=2, name="Üst", odds_iddaa=1.80)],
            )
        )
        assert spec.kind == "LOCKED", f"Expected LOCKED for {m_name}, got {spec.kind}"

    # 2. COMBO_DC_OU digit collision: "1-0 ve 2.5 Üst" MUST derive & settle as 1X (H>=A), NEVER 12 (H!=A)!
    gm = build_dixon_coles_matrix(1.7, 1.0)
    joint = build_joint_half_distribution(gm)
    h_i, a_i = np.meshgrid(np.arange(11), np.arange(11), indexing="ij")
    exp_1x_o25 = float(joint.p_ft[(h_i >= a_i) & ((h_i + a_i) > 2.5)].sum())
    exp_x2_o15 = float(joint.p_ft[(h_i <= a_i) & ((h_i + a_i) > 1.5)].sum())

    combo_mkt_25 = IddaaMarket(
        market_id=30,
        market_type=2,
        market_subtype=777,
        market_key="2_777",
        name="Çifte Şans ve Alt/Üst 2.5",
        line="2.5",
        outcomes=[
            IddaaOutcome(no=1, name="1-0 ve 2.5 Üst", odds_iddaa=2.10),
            IddaaOutcome(no=2, name="1-2 ve 2.5 Üst", odds_iddaa=2.40),
            IddaaOutcome(no=3, name="0-2 ve 2.5 Üst", odds_iddaa=3.80),
        ],
    )
    combo_mkt_15 = IddaaMarket(
        market_id=31,
        market_type=2,
        market_subtype=778,
        market_key="2_778",
        name="Çifte Şans ve Alt/Üst 1.5",
        line="1.5",
        outcomes=[
            IddaaOutcome(no=1, name="0-2 ve 1.5 Üst", odds_iddaa=2.50),
        ],
    )
    derived, _ = derive_all_markets(
        iddaa_markets=[combo_mkt_25, combo_mkt_15],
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
    p_1x_o25 = next(o.p_model for o in derived[0].outcomes if o.name == "1-0 ve 2.5 Üst")
    p_x2_o15 = next(o.p_model for o in derived[1].outcomes if o.name == "0-2 ve 1.5 Üst")
    assert p_1x_o25 is not None and abs(p_1x_o25 - exp_1x_o25) < 1e-4
    assert p_x2_o15 is not None and abs(p_x2_o15 - exp_x2_o15) < 1e-4

    # Settle "1-0 ve 2.5 Üst" on 1-2 (away win!) -> MUST BE LOST (previously collided with 1-2 -> WON!)
    now = datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)
    dc_ou_leg = CouponLeg(
        match_id="iddaa_500",
        iddaa_event_id=500,
        kickoff_utc=now,
        league_name="Test",
        home_team="A",
        away_team="B",
        market_key="2_777",
        market_name="Çifte Şans ve Alt/Üst 2.5",
        line="2.5",
        pick="1-0 ve 2.5 Üst",
        mbc=1,
        p_model=0.45,
        fair_odds=2.22,
        odds_iddaa=2.10,
        ev=-0.05,
        confidence_score=70,
    )
    st_away_win, _ = grade_leg_on_scores(dc_ou_leg, ft_home=1, ft_away=2)
    assert st_away_win == "LOST"
    st_draw_high, _ = grade_leg_on_scores(dc_ou_leg, ft_home=2, ft_away=2)
    assert st_draw_high == "WON"

    # 3. Whole-line O/U push (2.0 on 1-1) -> VOID
    whole_ou_leg = dc_ou_leg.model_copy(
        update={"market_key": "2_101", "market_name": "Alt/Üst 2.0", "line": "2.0", "pick": "Üst"}
    )
    st_push, _ = grade_leg_on_scores(whole_ou_leg, ft_home=1, ft_away=1)
    assert st_push == "VOID"

    # 4. Cross-month prediction archive deduplication (Dec 31 -> Jan 1 must NOT duplicate same match id)
    snap = load_rich_test_snapshot(PUBLIC_DIR)
    ready_m = next(m for m in snap.matches if m.status == "READY").model_copy(
        update={"kickoff_utc": datetime(2027, 1, 3, 15, 0, tzinfo=timezone.utc)}
    )
    n_dec = append_pre_kickoff_predictions(tmp_path, [ready_m], now_utc=datetime(2026, 12, 31, 20, 0, tzinfo=timezone.utc))
    n_jan = append_pre_kickoff_predictions(tmp_path, [ready_m], now_utc=datetime(2027, 1, 1, 10, 0, tzinfo=timezone.utc))
    assert n_dec == 1 and n_jan == 0

    # 5. PublicBankroll.strategy_stats populated for all 5 slots
    bank = update_bankroll_and_coupons(
        tmp_path / "bank", snapshot=snap, cached_matches=[], espn_id_to_canonical={}, now_utc=snap.generated_at_utc
    )
    assert len(bank.strategy_stats) == 5
    assert all(r.open_count == 1 for r in bank.strategy_stats)




