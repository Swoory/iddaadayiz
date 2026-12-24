"""Phase 2 tests: zero-leakage chronological ratings, Last-5, neutral venue, 90m/awarded, derby."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.adapters.bootstrap import load_all_cached_matches
from src.features.derby import DerbyEngine
from src.features.h2h import compute_h2h
from src.features.last5 import build_last5_aggregate
from src.features.neutral import detect_neutral_venue
from src.features.rest import compute_rest
from src.ratings.elo import RatingEngine
from src.verify.schemas import BoxScoreStats, CachedMatch, Provenance

ROOT = Path(__file__).resolve().parents[2]
DERBIES_PATH = ROOT / "data" / "registry" / "derbies.json"


def test_chronological_zero_leakage_on_real_cache() -> None:
    """Adding future matches after T must NEVER change ratings or Last-5 computed as_of T."""
    all_matches = load_all_cached_matches()
    tur_finished = [
        m for m in all_matches if m.league_key == "tur_super_lig" and m.status == "FINISHED"
    ]
    assert len(tur_finished) >= 40
    tur_finished.sort(key=lambda m: m.kickoff_utc)

    cutoff = tur_finished[len(tur_finished) // 2].kickoff_utc
    past_only = [m for m in all_matches if m.kickoff_utc < cutoff]

    eng_full = RatingEngine()
    eng_full.fit_chronological(all_matches, as_of_utc=cutoff)

    eng_past = RatingEngine()
    eng_past.fit_chronological(past_only, as_of_utc=cutoff)

    sample_tid = tur_finished[0].home_team_id
    r1 = eng_full.get_team_rating(sample_tid)
    r2 = eng_past.get_team_rating(sample_tid)
    assert abs(r1.elo_overall - r2.elo_overall) < 1e-9
    assert abs(r1.attack_rating - r2.attack_rating) < 1e-9
    assert abs(r1.defense_rating - r2.defense_rating) < 1e-9

    l5_full = build_last5_aggregate(sample_tid, all_matches, as_of_utc=cutoff, rating_engine=eng_full)
    l5_past = build_last5_aggregate(sample_tid, past_only, as_of_utc=cutoff, rating_engine=eng_past)
    assert l5_full.match_count == l5_past.match_count
    assert l5_full.avg_goals_for == l5_past.avg_goals_for


def test_awarded_and_abandoned_excluded_from_elo_and_last5() -> None:
    t0 = datetime(2026, 10, 1, 15, 0, tzinfo=timezone.utc)
    prov = Provenance(source="espn", source_id="1", fetched_at=t0)

    def _mk(mid: str, day: int, gh: int, ga: int, awarded: bool = False, abandoned: bool = False) -> CachedMatch:
        return CachedMatch(
            match_id=mid,
            season="2026-27",
            league_key="tur_super_lig",
            competition_name="Turkish Super Lig",
            competition_type="league",
            country="TR",
            kickoff_utc=t0 + timedelta(days=day),
            home_team_id="team_a",
            home_team_name="Team A",
            away_team_id="team_b",
            away_team_name="Team B",
            status="AWARDED" if awarded else ("ABANDONED" if abandoned else "FINISHED"),
            is_awarded=awarded,
            is_abandoned=abandoned,
            ft_home=gh,
            ft_away=ga,
            provenance=prov,
        )

    matches = [
        _mk("m1", 1, 1, 0),
        _mk("m2", 8, 2, 1),
        _mk("m3", 15, 3, 0, awarded=True),     # must be excluded!
        _mk("m4", 22, 0, 4, abandoned=True),   # must be excluded!
    ]
    as_of = t0 + timedelta(days=30)
    eng = RatingEngine()
    eng.fit_chronological(matches, as_of_utc=as_of)
    assert eng.get_team_rating("team_a").matches_played == 2

    l5 = build_last5_aggregate("team_a", matches, as_of_utc=as_of, rating_engine=eng)
    assert l5.match_count == 2
    assert l5.sample_status == "INSUFFICIENT"  # < 3 official non-awarded matches


def test_partial_sample_3_to_4_and_neutral_venue_zero_home_adv() -> None:
    t0 = datetime(2026, 10, 1, 15, 0, tzinfo=timezone.utc)
    prov = Provenance(source="espn", source_id="1", fetched_at=t0)
    matches = [
        CachedMatch(
            match_id=f"m{i}",
            season="2026-27",
            league_key="tur_super_lig",
            competition_name="Turkish Super Lig",
            competition_type="league",
            country="TR",
            kickoff_utc=t0 + timedelta(days=i * 7),
            home_team_id="team_a",
            home_team_name="Team A",
            away_team_id="team_b",
            away_team_name="Team B",
            status="FINISHED",
            ft_home=1,
            ft_away=1,
            provenance=prov,
        )
        for i in range(4)
    ]
    as_of = t0 + timedelta(days=40)
    eng = RatingEngine()
    eng.fit_chronological(matches, as_of_utc=as_of)
    l5 = build_last5_aggregate("team_a", matches, as_of_utc=as_of, rating_engine=eng)
    assert l5.match_count == 4
    assert l5.sample_status == "PARTIAL"

    is_neutral, note = detect_neutral_venue(
        competition_name="Türkiye Süper Kupa Finali", competition_type="domestic_cup"
    )
    assert is_neutral is True
    assert note is not None and "Tarafsız saha" in note
    assert eng.get_home_advantage_elo("tur_super_lig", is_neutral_venue=True) == 0.0
    assert eng.get_home_advantage_elo("tur_super_lig", is_neutral_venue=False) > 0.0


def test_derby_engine_layer1_and_layer2() -> None:
    engine = DerbyEngine(DERBIES_PATH)
    # Layer 1: Kıtalararası Derbi
    sig1 = engine.detect(
        home_names=["Galatasaray", "G.Saray"],
        away_names=["Fenerbahçe", "F.Bahçe"],
        h2h_matches=[],
    )
    assert sig1.is_derby is True
    assert sig1.label == "Kıtalararası Derbi"
    assert sig1.card_mult > 1.1

    # Layer 2: Unlisted pair with 3 verified high-card H2H matches
    t0 = datetime(2026, 9, 1, 15, 0, tzinfo=timezone.utc)
    prov = Provenance(source="espn", source_id="x", fetched_at=t0)
    tough_h2h = [
        CachedMatch(
            match_id=f"h{i}",
            season="2026-27",
            league_key="tur_super_lig",
            competition_name="Turkish Super Lig",
            competition_type="league",
            country="TR",
            kickoff_utc=t0 + timedelta(days=i * 30),
            home_team_id="x1",
            home_team_name="Club Alpha",
            away_team_id="x2",
            away_team_name="Club Beta",
            status="FINISHED",
            ft_home=1,
            ft_away=1,
            home_stats=BoxScoreStats(yellow_cards=4, red_cards=0),
            away_stats=BoxScoreStats(yellow_cards=4, red_cards=1),
            provenance=prov,
        )
        for i in range(3)
    ]
    sig2 = engine.detect(home_names=["Club Alpha"], away_names=["Club Beta"], h2h_matches=tough_h2h)
    assert sig2.is_derby is False
    assert sig2.is_potential_rivalry is True
    assert sig2.label == "Potansiyel Yerel Rekabet"


def test_rest_and_h2h_computation() -> None:
    t0 = datetime(2026, 12, 10, 18, 0, tzinfo=timezone.utc)
    prov = Provenance(source="espn", source_id="r1", fetched_at=t0)
    m1 = CachedMatch(
        match_id="r1",
        season="2026-27",
        league_key="eng_premier_league",
        competition_name="EPL",
        competition_type="league",
        country="GB",
        kickoff_utc=t0,
        home_team_id="t1",
        home_team_name="T1",
        away_team_id="t2",
        away_team_name="T2",
        status="FINISHED",
        ft_home=2,
        ft_away=0,
        provenance=prov,
    )
    as_of = t0 + timedelta(days=2, hours=12)
    rest = compute_rest("t1", [m1], as_of_utc=as_of)
    assert rest.rest_days == 2.5
    assert rest.matches_last_14d == 1
    assert rest.fatigue_factor < 1.0

    h2h = compute_h2h("t1", "t2", [m1], as_of_utc=as_of)
    assert h2h.match_count == 1
    assert h2h.home_wins == 1
    assert 0.0 < h2h.goal_diff_signal <= 0.08
