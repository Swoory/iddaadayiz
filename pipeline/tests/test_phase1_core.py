"""Phase 1 golden & fail-closed unit tests:
- Tier 1 100% team_aliases.json seeding & uniqueness
- Category hard-blocks (SENIOR_MEN vs WOMEN / U19 / RESERVE_B)
- Strict ±15 minute UTC kickoff tolerance
- 90-minute FT vs 120-minute ET linescore parsing
- Fail-closed Gate 1–4 atomic publish protection (snapshot.json byte-identical on error, status.json="failed")
- 30-day audit log pruning
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from src.adapters.iddaa import parse_iddaa_markets
from src.adapters.provider_espn import parse_espn_90min_scores
from src.resolution.entity_matcher import EntityMatcher
from src.resolution.normalizer import detect_category
from src.verify.audit import prune_old_audit_logs
from src.verify.gates import GateViolationError, atomic_publish_or_fail_closed
from src.verify.schemas import (
    AccuracySummary,
    CachedMatch,
    IddaaFixture,
    LastFiveAggregate,
    MarketOutcomePrediction,
    MarketPrediction,
    MatchPredictionRecord,
    Provenance,
    PublicSnapshot,
)

ROOT = Path(__file__).resolve().parents[2]
ALIASES_PATH = ROOT / "data" / "registry" / "team_aliases.json"
LEAGUES_PATH = ROOT / "data" / "registry" / "tier1_leagues.json"
CACHE_DIR = ROOT / "data" / "cache" / "matches"


def test_tier1_aliases_seeded_and_resolvable() -> None:
    assert ALIASES_PATH.exists(), "team_aliases.json must be seeded by bootstrap"
    data = json.loads(ALIASES_PATH.read_text(encoding="utf-8"))
    assert data["team_count"] >= 150
    matcher = EntityMatcher(ALIASES_PATH, LEAGUES_PATH)

    # Verify iconic Turkish & European iddaa abbreviations resolve deterministically
    checks = [
        ("G.Saray", "TR", "Türkiye Süper Lig", "tur_super_lig"),
        ("F.Bahçe", "TR", "Türkiye Süper Lig", "tur_super_lig"),
        ("Beşiktaş", "TR", "Türkiye Süper Lig", "tur_super_lig"),
        ("B.Şehir", "TR", "Türkiye Süper Lig", "tur_super_lig"),
        ("Man. Utd", "GB", "İngiltere Premier Lig", "eng_premier_league"),
        ("Nottm Forest", "GB", "İngiltere Premier Lig", "eng_premier_league"),
        ("A.Madrid", "ES", "İspanya La Liga", "esp_la_liga"),
        ("PSG", "FR", "Fransa Ligue 1", "fra_ligue_1"),
        ("Sp. Lizbon", "PT", "Portekiz Premier Lig", "por_primeira_liga"),
    ]
    for raw_name, country, comp, lg_key in checks:
        entry, err = matcher.resolve_team(raw_name, country_code=country, competition_name=comp, league_key=lg_key)
        assert entry is not None, f"Failed to resolve Tier 1 alias {raw_name}: {err}"
        assert entry.category == "SENIOR_MEN"


def test_category_hard_blocks() -> None:
    assert detect_category("Galatasaray", "Türkiye Süper Lig") == "SENIOR_MEN"
    assert detect_category("Galatasaray (K)", "Türkiye Kadınlar Süper Lig") == "WOMEN"
    assert detect_category("Galatasaray U19", "U19 Süper Lig") == "U19"
    assert detect_category("Jong Ajax", "Hollanda 1. Lig") == "RESERVE_B"
    assert detect_category("Real Madrid B", "İspanya") == "RESERVE_B"

    matcher = EntityMatcher(ALIASES_PATH, LEAGUES_PATH)
    # Women / U19 / Reserve must NEVER match Senior Men club
    for bad_name in ("Galatasaray (K)", "Galatasaray U19", "Ajax Women", "Jong Ajax"):
        entry, err = matcher.resolve_team(bad_name, country_code="TR" if "Galatasaray" in bad_name else "NL")
        assert entry is None, f"Category isolation violated for {bad_name} -> {entry}"
        assert err is not None


def test_kickoff_tolerance_15min_strict() -> None:
    matcher = EntityMatcher(ALIASES_PATH, LEAGUES_PATH)
    now = datetime(2026, 12, 26, 15, 0, tzinfo=timezone.utc)
    gs, _ = matcher.resolve_team("Galatasaray", country_code="TR", league_key="tur_super_lig")
    fb, _ = matcher.resolve_team("Fenerbahçe", country_code="TR", league_key="tur_super_lig")
    assert gs and fb and gs.espn_id and fb.espn_id

    fixture = IddaaFixture(
        event_id=999001,
        version=1,
        competition_id=584,
        competition_name="Türkiye Süper Lig",
        country_code="TR",
        home_name="G.Saray",
        away_name="F.Bahçe",
        kickoff_utc=now,
        provenance=Provenance(source="iddaa", source_id="999001", fetched_at=now),
    )

    def _make_espn(offset_minutes: int) -> CachedMatch:
        return CachedMatch(
            match_id="espn:12345",
            season="2026-27",
            league_key="tur_super_lig",
            competition_name="Turkish Super Lig",
            competition_type="league",
            country="TR",
            category="SENIOR_MEN",
            kickoff_utc=now + timedelta(minutes=offset_minutes),
            home_team_id=f"espn:{gs.espn_id}",
            home_team_name=gs.display_name,
            away_team_id=f"espn:{fb.espn_id}",
            away_team_name=fb.display_name,
            status="SCHEDULED",
            provenance=Provenance(source="espn", source_id="12345", fetched_at=now),
        )

    # Within ±15 min -> matched
    ok_res = matcher.resolve_fixture(fixture, [_make_espn(10)])
    assert ok_res.matched is True
    assert ok_res.home_canonical_id == gs.canonical_id
    assert ok_res.away_canonical_id == fb.canonical_id

    # Outside ±15 min (e.g. 20 min) -> fail-closed UNMATCHED
    bad_res = matcher.resolve_fixture(fixture, [_make_espn(20)])
    assert bad_res.matched is False
    assert "tolerans" in (bad_res.reason or "")


def test_espn_90min_ft_separates_extra_time_and_penalties() -> None:
    comp_et = {
        "score": "3",
        "shootoutScore": "5",
        "linescores": [{"value": 1.0}, {"value": 1.0}, {"value": 1.0}],
    }
    status_et = {"name": "STATUS_FINAL_PEN", "detail": "FT-Pens"}
    ft_90, ht, et, pen = parse_espn_90min_scores(comp_et, status_et)
    assert ft_90 == 2, "90-min FT must exclude extra-time goal"
    assert ht == 1
    assert et == 1
    assert pen == 5


def test_iddaa_closed_side_odd_parsing() -> None:
    raw = [
        {
            "i": 1,
            "t": 2,
            "st": 101,
            "sov": "0.5",
            "s": 1,
            "mbc": 1,
            "o": [
                {"no": 1, "odd": 12.5, "n": "Alt"},
                {"no": 2, "odd": 1.0, "n": "Üst"},
            ],
        }
    ]
    cfg = {"2_101": {"n": "Alt/Üst {0}"}}
    parsed = parse_iddaa_markets(raw, cfg)
    assert len(parsed) == 1
    alt, ust = parsed[0].outcomes
    assert alt.is_tradable is True and alt.odds_iddaa == 12.5
    assert ust.is_tradable is False and ust.odds_iddaa is None


def test_fail_closed_atomic_publish_preserves_snapshot_on_corruption(tmp_path: Path) -> None:
    now = datetime(2026, 12, 24, 15, 0, tzinfo=timezone.utc)
    future = now + timedelta(hours=4)

    valid_snap = PublicSnapshot(
        generated_at_utc=now,
        active_season="2026-27",
        mode="full",
        match_count=1,
        ready_count=1,
        tier1_count=1,
        matches=[
            MatchPredictionRecord(
                id="iddaa_100",
                iddaa_event_id=100,
                tier=1,
                competition_id=584,
                league_key="tur_super_lig",
                league_name="Türkiye Süper Lig",
                country_code="TR",
                category="SENIOR_MEN",
                kickoff_utc=future,
                home_team="Galatasaray",
                away_team="Fenerbahçe",
                status="READY",
                home_last5_all=LastFiveAggregate(match_count=5, sample_status="FULL"),
                away_last5_all=LastFiveAggregate(match_count=5, sample_status="FULL"),
                markets=[
                    MarketPrediction(
                        market_key="1_1",
                        market_name="Maç Sonucu",
                        group="Ana",
                        status="PREDICTED",
                        primary_pick="1",
                        primary_prob=0.5,
                        fair_odds=2.0,
                        odds_iddaa=2.1,
                        ev=0.05,
                        confidence_score=72,
                        confidence_label="Yüksek",
                        is_core_market=True,
                        outcomes=[
                            MarketOutcomePrediction(name="1", p_model=0.5, fair_odds=2.0, odds_iddaa=2.1, ev=0.05),
                            MarketOutcomePrediction(name="0", p_model=0.25, fair_odds=4.0, odds_iddaa=3.4, ev=-0.15),
                            MarketOutcomePrediction(name="2", p_model=0.25, fair_odds=4.0, odds_iddaa=3.6, ev=-0.10),
                        ],
                    )
                ],
                provenance=[Provenance(source="iddaa", source_id="100", fetched_at=now)],
            )
        ],
    )
    acc = AccuracySummary(updated_at_utc=now, graded_match_count=0, void_match_count=0)

    # 1. Valid publish succeeds
    st_ok = atomic_publish_or_fail_closed(tmp_path, snapshot=valid_snap, accuracy=acc, now_utc=now)
    assert st_ok.status == "ok"
    snap_bytes_before = (tmp_path / "snapshot.json").read_bytes()
    sha_before = hashlib.sha256(snap_bytes_before).hexdigest()

    # 2. Corrupt snapshot (MS probabilities sum to 1.20) MUST fail and leave snapshot.json untouched!
    corrupt = valid_snap.model_copy(deep=True)
    corrupt.matches[0].markets[0].outcomes[0].p_model = 0.70
    corrupt.matches[0].markets[0].primary_prob = 0.70

    with pytest.raises(GateViolationError):
        atomic_publish_or_fail_closed(tmp_path, snapshot=corrupt, accuracy=acc, now_utc=now + timedelta(minutes=5))

    snap_bytes_after = (tmp_path / "snapshot.json").read_bytes()
    assert hashlib.sha256(snap_bytes_after).hexdigest() == sha_before, "snapshot.json must be untouched!"
    status_after = json.loads((tmp_path / "status.json").read_text(encoding="utf-8"))
    assert status_after["status"] == "failed"
    assert status_after["last_valid_snapshot_at"] is not None
    assert "Gate 2" in status_after["reason"]


def test_audit_30_day_pruning(tmp_path: Path) -> None:
    now = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
    old_file = tmp_path / "run_20261110_080000Z.json"
    recent_file = tmp_path / "run_20261220_080000Z.json"
    old_file.write_text("{}", encoding="utf-8")
    recent_file.write_text("{}", encoding="utf-8")

    removed = prune_old_audit_logs(tmp_path, retention_days=30, now_utc=now)
    assert removed == ["run_20261110_080000Z.json"]
    assert not old_file.exists()
    assert recent_file.exists()


def test_active_season_cache_populated_with_real_data() -> None:
    files = list(CACHE_DIR.glob("*_2026_27.jsonl"))
    assert len(files) >= 8, "Active season Tier 1 cache files must be bootstrapped"
    tur_file = CACHE_DIR / "tur_super_lig_2026_27.jsonl"
    assert tur_file.exists()
    lines = [l for l in tur_file.read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(lines) >= 50, "tur_super_lig active season cache should have >=50 matches"
    first = CachedMatch.model_validate_json(lines[0])
    assert first.provenance.source == "espn"
