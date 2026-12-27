"""Tests for autonomous 5.000 TL virtual bankroll, min 100 TL compounding stakes, 5 distinct logical combined coupons, 90m FT & VOID settlement, and rollover."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from src.coupons.builder import MIN_COUPON_STAKE_TL, build_five_combined_coupons
from src.coupons.ledger import INITIAL_BANKROLL_TL, update_bankroll_and_coupons
from src.verify.gates import GateViolationError, verify_bankroll
from src.verify.schemas import CachedMatch, Provenance, PublicBankroll, PublicSnapshot

ROOT = Path(__file__).resolve().parents[2]
PUBLIC_DIR = ROOT / "data" / "public"


def test_real_live_snapshot_generates_five_distinct_coupons_from_5000_tl(tmp_path: Path) -> None:
    snap_path = PUBLIC_DIR / "snapshot.json"
    assert snap_path.exists()
    snap = PublicSnapshot.model_validate_json(snap_path.read_text(encoding="utf-8"))

    bank = update_bankroll_and_coupons(
        tmp_path,
        snapshot=snap,
        cached_matches=[],
        espn_id_to_canonical={},
        now_utc=snap.generated_at_utc,
    )

    verify_bankroll(bank)
    assert bank.initial_bankroll_tl == INITIAL_BANKROLL_TL == 5000.0
    assert bank.current_round_id == 1
    assert len(bank.active_coupons) == 5, "Must generate 5 distinct combined coupons"
    assert bank.total_equity_tl == 5000.0
    assert bank.reserved_in_open_coupons_tl >= 500.0
    assert bank.available_balance_tl < 5000.0

    # All 5 coupons must have stake >= 100 TL, distinct leg sets, and zero duplicate matches inside a coupon
    sigs = set()
    for c in bank.active_coupons:
        assert c.stake_tl >= MIN_COUPON_STAKE_TL, f"Stake below 100 TL on {c.coupon_id}: {c.stake_tl}"
        assert len(c.legs) >= 2
        assert len({l.match_id for l in c.legs}) == len(c.legs)
        sig = frozenset((l.match_id, l.market_key, l.line, l.pick) for l in c.legs)
        assert sig not in sigs, f"Duplicate coupon combination in {c.coupon_id}"
        sigs.add(sig)


def test_low_bankroll_respects_100_tl_minimum_and_opens_affordable_count() -> None:
    snap = PublicSnapshot.model_validate_json((PUBLIC_DIR / "snapshot.json").read_text(encoding="utf-8"))
    # With 350 TL available, can fund at most 3 coupons at 100 TL each (never violating 100 TL floor)
    coupons, _ = build_five_combined_coupons(
        snap,
        round_id=7,
        available_balance_tl=350.0,
        now_utc=snap.generated_at_utc,
    )
    assert 1 <= len(coupons) <= 3
    assert sum(c.stake_tl for c in coupons) <= 350.0
    for c in coupons:
        assert c.stake_tl >= MIN_COUPON_STAKE_TL

    # Below 100 TL -> opens 0 coupons with explanatory note
    none_coupons, note = build_five_combined_coupons(
        snap,
        round_id=8,
        available_balance_tl=90.0,
        now_utc=snap.generated_at_utc,
    )
    assert none_coupons == []
    assert note and "100,00 TL" in note


def test_settlement_won_lost_void_and_autonomous_round2_rollover(tmp_path: Path) -> None:
    snap = PublicSnapshot.model_validate_json((PUBLIC_DIR / "snapshot.json").read_text(encoding="utf-8"))
    t0 = snap.generated_at_utc

    # Round 1 opened
    bank1 = update_bankroll_and_coupons(
        tmp_path,
        snapshot=snap,
        cached_matches=[],
        espn_id_to_canonical={},
        now_utc=t0,
    )
    assert bank1.current_round_id == 1
    assert len(bank1.active_coupons) == 5

    # Build synthetic finished results for ALL matches referenced in Round 1 coupons
    # Make Kupon 1 win (or void if postponed), and force all legs to finish at t0 + 5 days
    all_legs = [l for c in bank1.active_coupons for l in c.legs]
    seen_pairs: dict[tuple[str, str], CachedMatch] = {}
    espn_map: dict[str, str] = {}
    idx = 1

    # Give every match a valid 90-min FT result (2-1 home win, HT 1-0) except one match marked POSTPONED -> VOID!
    first_leg = bank1.active_coupons[0].legs[0]
    for leg in all_legs:
        if not leg.home_canonical_id or not leg.away_canonical_id:
            continue
        pair = (leg.home_canonical_id, leg.away_canonical_id)
        if pair in seen_pairs:
            continue
        h_eid = str(10000 + idx)
        a_eid = str(20000 + idx)
        espn_map[h_eid] = leg.home_canonical_id
        espn_map[a_eid] = leg.away_canonical_id
        idx += 1

        is_void_match = (leg.match_id == first_leg.match_id)
        seen_pairs[pair] = CachedMatch(
            match_id=f"espn:{90000 + idx}",
            season="2026-27",
            league_key="eng_premier_league",
            competition_name=leg.league_name,
            competition_type="league",
            country="GB",
            kickoff_utc=leg.kickoff_utc,
            home_team_id=f"espn:{h_eid}",
            home_team_name=leg.home_team,
            away_team_id=f"espn:{a_eid}",
            away_team_name=leg.away_team,
            status="POSTPONED" if is_void_match else "FINISHED",
            ft_home=None if is_void_match else 2,
            ft_away=None if is_void_match else 1,
            ht_home=None if is_void_match else 1,
            ht_away=None if is_void_match else 0,
            provenance=Provenance(source="espn", source_id=str(90000 + idx), fetched_at=leg.kickoff_utc + timedelta(hours=3)),
        )

    settle_time = max(l.kickoff_utc for l in all_legs) + timedelta(hours=4)
    # Shift snapshot matches into the future so Round 2 can open automatically!
    future_snap = snap.model_copy(
        update={
            "generated_at_utc": settle_time,
            "matches": [
                m.model_copy(update={"kickoff_utc": settle_time + timedelta(hours=12)})
                for m in snap.matches
            ],
        }
    )

    bank2 = update_bankroll_and_coupons(
        tmp_path,
        snapshot=future_snap,
        cached_matches=list(seen_pairs.values()),
        espn_id_to_canonical=espn_map,
        now_utc=settle_time,
    )
    verify_bankroll(bank2)
    assert bank2.settled_coupons_count == 5, "All 5 Round 1 coupons must settle automatically"
    assert bank2.current_round_id == 2, "Round 2 must open automatically once Round 1 finishes"
    assert len(bank2.active_coupons) == 5

    # Verify the postponed match leg was graded VOID (multiplier 1.00)
    r1_k1 = next(c for c in bank2.settled_coupons if c.coupon_id == "R001-K1")
    void_legs = [l for l in r1_k1.legs if l.status == "VOID"]
    assert len(void_legs) >= 1
    assert r1_k1.effective_total_odds < r1_k1.initial_total_odds


def test_verify_bankroll_rejects_broken_accounting() -> None:
    snap = PublicSnapshot.model_validate_json((PUBLIC_DIR / "snapshot.json").read_text(encoding="utf-8"))
    bank = PublicBankroll(
        updated_at_utc=snap.generated_at_utc,
        initial_bankroll_tl=1000.0,
        available_balance_tl=9999.0,  # bogus balance!
        reserved_in_open_coupons_tl=0.0,
        total_equity_tl=9999.0,
        total_staked_tl=0.0,
        total_returned_tl=0.0,
        realized_pnl_tl=8999.0,
        roi_pct=0.0,
        current_round_id=0,
        total_coupons_played=0,
        settled_coupons_count=0,
        won_coupons_count=0,
        lost_coupons_count=0,
        void_coupons_count=0,
        open_coupons_count=0,
    )
    with pytest.raises(GateViolationError):
        verify_bankroll(bank)
