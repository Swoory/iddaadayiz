"""Fail-closed 5-gate verifier and atomic public publisher.

If ANY gate fails, existing data/public/snapshot.json and data/public/accuracy.json
are NEVER touched; only data/public/status.json is updated with status="failed".
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from src.verify.schemas import (
    AccuracySummary,
    MarketPrediction,
    MatchPredictionRecord,
    PublicBankroll,
    PublicSnapshot,
    PublicStatus,
)
from src.verify.status import write_status

PROB_TOL = 0.0015  # strict ±0.001 invariant with tiny float rounding buffer

# Markets whose outcome probabilities MUST form a partition summing to 1.0 ± 0.001
EXHAUSTIVE_MARKET_KEYS = {
    "1_1",     # Maç Sonucu
    "2_89",    # Karşılıklı Gol
    "2_101",   # Alt/Üst
    "2_60",    # 1. Yarı Alt/Üst
    "2_603",   # Ev Sahibi Alt/Üst
    "2_604",   # Deplasman Alt/Üst
    "2_90",    # 1. Yarı / Maç Sonucu (9 combinations)
    "2_87",    # İlk Golü Hangi Takım Atar
    "2_91",    # Tek / Çift
    "2_7",     # Maç Sonucu ve Alt/Üst
    "2_700",   # Alt/Üst ve Karşılıklı Gol
    "2_866",   # 1. Yarı ve 2. Yarıda KG
}


class GateViolationError(RuntimeError):
    """Raised whenever any fail-closed verification gate fails."""


def _check_finite(val: float | None, label: str) -> None:
    if val is None:
        return
    if not math.isfinite(val):
        raise GateViolationError(f"Gate 2: Non-finite number ({val}) at {label}")


def verify_market_prediction(match_id: str, mp: MarketPrediction, sample_is_partial: bool) -> None:
    # Check numeric sanity on all outcomes
    probs: list[float] = []
    for o in mp.outcomes:
        _check_finite(o.p_model, f"{match_id}:{mp.market_key}:{o.name}.p_model")
        _check_finite(o.fair_odds, f"{match_id}:{mp.market_key}:{o.name}.fair_odds")
        _check_finite(o.odds_iddaa, f"{match_id}:{mp.market_key}:{o.name}.odds_iddaa")
        _check_finite(o.ev, f"{match_id}:{mp.market_key}:{o.name}.ev")

        if o.is_tradable and o.odds_iddaa is not None and o.odds_iddaa <= 1.0:
            raise GateViolationError(
                f"Gate 2: Tradable iddaa odd <= 1.0 ({o.odds_iddaa}) in {match_id}:{mp.market_key}:{o.name}"
            )
        if o.p_model is not None:
            if o.p_model < -1e-9 or o.p_model > 1.0 + 1e-9:
                raise GateViolationError(
                    f"Gate 2: Probability out of [0,1] ({o.p_model}) in {match_id}:{mp.market_key}:{o.name}"
                )
            probs.append(o.p_model)

    if mp.status == "PREDICTED":
        if mp.primary_pick is None or mp.primary_prob is None:
            raise GateViolationError(f"Gate 2: Missing primary pick/prob in {match_id}:{mp.market_key}")
        _check_finite(mp.primary_prob, f"{match_id}:{mp.market_key}.primary_prob")
        if mp.primary_prob <= 0.0 or mp.primary_prob > 1.0 + 1e-9:
            raise GateViolationError(
                f"Gate 2: Invalid primary_prob={mp.primary_prob} in {match_id}:{mp.market_key}"
            )
        if mp.confidence_score is None or mp.confidence_label is None:
            raise GateViolationError(f"Gate 3: Missing confidence in {match_id}:{mp.market_key}")
        if not (0 <= mp.confidence_score <= 100):
            raise GateViolationError(
                f"Gate 2: Confidence out of [0,100] ({mp.confidence_score}) in {match_id}:{mp.market_key}"
            )
        if sample_is_partial and mp.confidence_score > 69:
            raise GateViolationError(
                f"Gate 3: Partial sample confidence ceiling (>69) violated ({mp.confidence_score}) in {match_id}:{mp.market_key}"
            )
        # Primary pick must be max p_model
        if probs:
            max_p = max(probs)
            if abs(mp.primary_prob - max_p) > 0.0015:
                raise GateViolationError(
                    f"Gate 2: Primary pick is not max p_model ({mp.primary_prob} vs {max_p}) in {match_id}:{mp.market_key}"
                )
        # Exhaustive partition check (±0.001)
        if mp.market_key in EXHAUSTIVE_MARKET_KEYS and len(probs) == len(mp.outcomes) and len(probs) >= 2:
            total = sum(probs)
            if abs(total - 1.0) > PROB_TOL:
                raise GateViolationError(
                    f"Gate 2: Exhaustive market sum != 1.0 ({total:.6f}) in {match_id}:{mp.market_key} ({mp.market_name})"
                )


def verify_snapshot(snapshot: PublicSnapshot, *, now_utc: datetime | None = None) -> None:
    """Run Gates 1, 2, and 3 over a candidate PublicSnapshot."""
    ref_now = now_utc or datetime.now(timezone.utc)

    # Gate 1: Schema & Provenance
    PublicSnapshot.model_validate(snapshot.model_dump())

    if snapshot.match_count != len(snapshot.matches):
        raise GateViolationError(
            f"Gate 1: match_count ({snapshot.match_count}) != len(matches) ({len(snapshot.matches)})"
        )

    seen_ids: set[str] = set()
    for m in snapshot.matches:
        if m.id in seen_ids:
            raise GateViolationError(f"Gate 1: Duplicate match id {m.id}")
        seen_ids.add(m.id)

        if not m.provenance:
            raise GateViolationError(f"Gate 1: Missing provenance on match {m.id}")
        for prov in m.provenance:
            if prov.fetched_at.tzinfo is None:
                raise GateViolationError(f"Gate 1: Non-UTC naive fetched_at on {m.id}")

        # Gate 3: No new predictions for started/finished matches
        has_predictions = any(mk.status == "PREDICTED" for mk in m.markets)
        if m.kickoff_utc <= ref_now and has_predictions:
            raise GateViolationError(
                f"Gate 3: Prediction produced for already-started match {m.id} (kickoff={m.kickoff_utc.isoformat()})"
            )

        # Gate 3: Sample threshold rules
        if m.status in ("UNMATCHED", "INSUFFICIENT_DATA", "UPCOMING_LATER") and has_predictions:
            raise GateViolationError(
                f"Gate 3: Match {m.id} has status={m.status} but contains PREDICTED markets"
            )

        sample_is_partial = m.status == "PARTIAL"
        if m.status in ("READY", "PARTIAL"):
            if m.home_last5_all is None or m.away_last5_all is None:
                raise GateViolationError(f"Gate 3: Missing Last-5 summaries on {m.id}")
            if m.home_last5_all.match_count < 3 or m.away_last5_all.match_count < 3:
                raise GateViolationError(
                    f"Gate 3: Match {m.id} predicted with <3 matches "
                    f"(home={m.home_last5_all.match_count}, away={m.away_last5_all.match_count})"
                )
            if m.home_last5_all.match_count < 5 or m.away_last5_all.match_count < 5:
                sample_is_partial = True

        # Gate 2 & 3 per market
        ht_over_probs: dict[str, float] = {}
        ft_over_probs: dict[str, float] = {}
        for mk in m.markets:
            verify_market_prediction(m.id, mk, sample_is_partial=sample_is_partial)
            if mk.status == "PREDICTED" and mk.line is not None:
                for o in mk.outcomes:
                    if o.name.lower().startswith("üst") and o.p_model is not None:
                        if mk.market_key == "2_60":
                            ht_over_probs[mk.line] = o.p_model
                        elif mk.market_key == "2_101":
                            ft_over_probs[mk.line] = o.p_model

        # Gate 2: Half-time over probability must never exceed full-time over probability for same line
        for line, p_ht in ht_over_probs.items():
            if line in ft_over_probs and p_ht > ft_over_probs[line] + PROB_TOL:
                raise GateViolationError(
                    f"Gate 2: HT Over {line} ({p_ht:.4f}) > FT Over {line} ({ft_over_probs[line]:.4f}) in {m.id}"
                )


def verify_accuracy(accuracy: AccuracySummary) -> None:
    AccuracySummary.model_validate(accuracy.model_dump())
    for row in accuracy.markets:
        _check_finite(row.hit_rate, f"accuracy:{row.market_key}.hit_rate")
        _check_finite(row.brier_score, f"accuracy:{row.market_key}.brier_score")
        _check_finite(row.log_loss, f"accuracy:{row.market_key}.log_loss")
        _check_finite(row.avg_realized_ev, f"accuracy:{row.market_key}.avg_realized_ev")
        if not (0.0 <= row.hit_rate <= 1.0):
            raise GateViolationError(f"Gate 2: Invalid hit_rate {row.hit_rate}")


def verify_bankroll(bankroll: PublicBankroll) -> None:
    """Fail-closed accounting and coupon validity verification for PublicBankroll."""
    PublicBankroll.model_validate(bankroll.model_dump())

    for fname in (
        "initial_bankroll_tl",
        "available_balance_tl",
        "reserved_in_open_coupons_tl",
        "total_equity_tl",
        "total_staked_tl",
        "total_returned_tl",
        "realized_pnl_tl",
        "roi_pct",
    ):
        _check_finite(getattr(bankroll, fname), f"bankroll.{fname}")

    if bankroll.available_balance_tl < -0.01:
        raise GateViolationError(f"Gate 2: Negative available_balance_tl ({bankroll.available_balance_tl})")
    if bankroll.reserved_in_open_coupons_tl < -0.01:
        raise GateViolationError(f"Gate 2: Negative reserved_in_open_coupons_tl ({bankroll.reserved_in_open_coupons_tl})")

    expected_avail = round(bankroll.initial_bankroll_tl + bankroll.total_returned_tl - bankroll.total_staked_tl, 2)
    if abs(bankroll.available_balance_tl - expected_avail) > 0.05:
        raise GateViolationError(
            f"Gate 2: Bankroll accounting mismatch: available={bankroll.available_balance_tl} != expected={expected_avail}"
        )

    expected_reserved = round(sum(c.stake_tl for c in bankroll.active_coupons if c.status == "PENDING"), 2)
    if abs(bankroll.reserved_in_open_coupons_tl - expected_reserved) > 0.05:
        raise GateViolationError(
            f"Gate 2: Reserved stake mismatch: {bankroll.reserved_in_open_coupons_tl} != {expected_reserved}"
        )

    expected_equity = round(bankroll.available_balance_tl + bankroll.reserved_in_open_coupons_tl, 2)
    if abs(bankroll.total_equity_tl - expected_equity) > 0.05:
        raise GateViolationError(
            f"Gate 2: Total equity mismatch: {bankroll.total_equity_tl} != {expected_equity}"
        )

    for c in [*bankroll.active_coupons, *bankroll.settled_coupons]:
        if c.stake_tl <= 0.0:
            raise GateViolationError(f"Gate 2: Invalid coupon stake {c.stake_tl} on {c.coupon_id}")
        if c.status == "PENDING" and c.stake_tl < 100.0 - 1e-6:
            raise GateViolationError(
                f"Gate 2: Active coupon stake {c.stake_tl} below official 100.00 TL minimum on {c.coupon_id}"
            )
        if not c.legs:
            raise GateViolationError(f"Gate 2: Empty legs on coupon {c.coupon_id}")
        max_mbc = max(l.mbc for l in c.legs)
        if len(c.legs) < max_mbc:
            raise GateViolationError(f"Gate 3: MBS violated on {c.coupon_id} ({len(c.legs)} < {max_mbc})")
        if len({l.match_id for l in c.legs}) != len(c.legs):
            raise GateViolationError(f"Gate 3: Duplicate match inside single coupon {c.coupon_id}")
        for l in c.legs:
            _check_finite(l.p_model, f"{c.coupon_id}:{l.match_id}.p_model")
            _check_finite(l.odds_iddaa, f"{c.coupon_id}:{l.match_id}.odds_iddaa")
            if l.odds_iddaa <= 1.0:
                raise GateViolationError(f"Gate 2: Invalid coupon leg odd <= 1.0 ({l.odds_iddaa}) on {c.coupon_id}")
            if not (0.0 < l.p_model <= 1.0):
                raise GateViolationError(f"Gate 2: Invalid coupon leg prob ({l.p_model}) on {c.coupon_id}")


def atomic_publish_or_fail_closed(
    public_dir: Path,
    *,
    snapshot: PublicSnapshot,
    accuracy: AccuracySummary,
    bankroll: PublicBankroll | None = None,
    now_utc: datetime | None = None,
) -> PublicStatus:
    """Gate 4: Atomically publish snapshot + accuracy + bankroll + ok status, OR preserve existing files & write failed status."""
    ref_now = now_utc or datetime.now(timezone.utc)
    public_dir.mkdir(parents=True, exist_ok=True)
    snap_path = public_dir / "snapshot.json"
    acc_path = public_dir / "accuracy.json"
    bank_path = public_dir / "bankroll.json"
    status_path = public_dir / "status.json"

    try:
        verify_snapshot(snapshot, now_utc=ref_now)
        verify_accuracy(accuracy)
        if bankroll is not None:
            verify_bankroll(bankroll)

        snap_tmp = snap_path.with_suffix(".json.tmp")
        acc_tmp = acc_path.with_suffix(".json.tmp")
        snap_tmp.write_text(snapshot.model_dump_json(exclude_none=True), encoding="utf-8")
        acc_tmp.write_text(accuracy.model_dump_json(indent=2), encoding="utf-8")
        bank_tmp = bank_path.with_suffix(".json.tmp")
        if bankroll is not None:
            bank_tmp.write_text(bankroll.model_dump_json(indent=2), encoding="utf-8")

        snap_tmp.replace(snap_path)
        acc_tmp.replace(acc_path)
        if bankroll is not None:
            bank_tmp.replace(bank_path)

        return write_status(
            status_path,
            ok=True,
            valid_snapshot_at=snapshot.generated_at_utc,
            attempt_at=ref_now,
        )
    except Exception as exc:
        # Fail-closed: snapshot.json, accuracy.json, and bankroll.json are untouched!
        for tmp in (
            snap_path.with_suffix(".json.tmp"),
            acc_path.with_suffix(".json.tmp"),
            bank_path.with_suffix(".json.tmp"),
        ):
            tmp.unlink(missing_ok=True)
        write_status(
            status_path,
            ok=False,
            reason=str(exc),
            attempt_at=ref_now,
        )
        raise
