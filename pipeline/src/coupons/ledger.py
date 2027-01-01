"""Persistent virtual bankroll ledger (`1.000,00 TL` start) and autonomous round lifecycle."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from src.coupons.builder import build_five_combined_coupons
from src.coupons.settle import settle_coupon
from src.verify.schemas import (
    BankrollTransaction,
    CachedMatch,
    CouponRecord,
    PublicBankroll,
    PublicSnapshot,
    StrategyPerformanceRow,
)

INITIAL_BANKROLL_TL = 5000.0


def _state_path(archive_dir: Path) -> Path:
    return archive_dir / "bankroll_state.json"


def has_due_pending_coupon_legs(archive_dir: Path, now_utc: datetime) -> bool:
    """Return True if any open coupon has a PENDING leg whose kickoff was >= 2h ago."""
    sp = _state_path(archive_dir)
    if not sp.exists():
        return False
    try:
        raw = json.loads(sp.read_text(encoding="utf-8"))
        for c in raw.get("active_coupons", []):
            if c.get("status") != "PENDING":
                continue
            for l in c.get("legs", []):
                if l.get("status") == "PENDING":
                    ko = datetime.fromisoformat(l["kickoff_utc"])
                    if ko + timedelta(hours=2) <= now_utc:
                        return True
    except Exception:
        return False
    return False


def _load_or_init_state(archive_dir: Path, now_utc: datetime) -> dict[str, Any]:
    sp = _state_path(archive_dir)
    if sp.exists():
        return json.loads(sp.read_text(encoding="utf-8"))

    init_tx = BankrollTransaction(
        tx_id=f"TX-INIT-{now_utc.strftime('%Y%m%d%H%M%S')}",
        timestamp_utc=now_utc,
        kind="INIT",
        amount_tl=INITIAL_BANKROLL_TL,
        balance_after_tl=INITIAL_BANKROLL_TL,
        note="Başlangıç sanal kasası tanımlandı (5.000,00 TL)",
    )
    return {
        "initial_bankroll_tl": INITIAL_BANKROLL_TL,
        "available_balance_tl": INITIAL_BANKROLL_TL,
        "total_staked_tl": 0.0,
        "total_returned_tl": 0.0,
        "current_round_id": 0,
        "total_coupons_played": 0,
        "settled_coupons_count": 0,
        "won_coupons_count": 0,
        "lost_coupons_count": 0,
        "void_coupons_count": 0,
        "active_coupons": [],
        "settled_coupons": [],
        "transactions": [init_tx.model_dump(mode="json")],
        "last_notified_round_opened": 0,
        "notified_settled_coupon_ids": [],
        "telegram_meta": {},
    }


def _append_settled_coupons_jsonl(archive_dir: Path, coupons: list[CouponRecord], now_utc: datetime) -> None:
    if not coupons:
        return
    archive_dir.mkdir(parents=True, exist_ok=True)
    path = archive_dir / f"coupons_{now_utc.strftime('%Y-%m')}.jsonl"
    with path.open("a", encoding="utf-8") as fh:
        for c in coupons:
            fh.write(c.model_dump_json() + "\n")


def stage_bankroll_and_coupons(
    archive_dir: Path,
    *,
    snapshot: PublicSnapshot,
    cached_matches: list[CachedMatch],
    espn_id_to_canonical: dict[str, str],
    now_utc: datetime | None = None,
) -> tuple[PublicBankroll, Callable[[], None]]:
    """Compute bankroll settlement & next round in memory, returning a deferred commit callback.

    Does NOT write bankroll_state.json or coupons_YYYY-MM.jsonl until the returned callback runs,
    ensuring fail-closed gate violations never desynchronize archive state from public artifacts.
    """
    ref_now = now_utc or datetime.now(timezone.utc)
    state = _load_or_init_state(archive_dir, ref_now)

    active = [CouponRecord.model_validate(c) for c in state.get("active_coupons", [])]
    settled_hist = [CouponRecord.model_validate(c) for c in state.get("settled_coupons", [])]
    txs = [BankrollTransaction.model_validate(t) for t in state.get("transactions", [])]

    avail = float(state["available_balance_tl"])
    total_staked = float(state["total_staked_tl"])
    total_returned = float(state["total_returned_tl"])
    won_cnt = int(state["won_coupons_count"])
    lost_cnt = int(state["lost_coupons_count"])
    void_cnt = int(state["void_coupons_count"])
    settled_cnt = int(state["settled_coupons_count"])
    played_cnt = int(state["total_coupons_played"])
    round_id = int(state["current_round_id"])

    # 1. Settle any finished legs / coupons
    still_active: list[CouponRecord] = []
    newly_settled: list[CouponRecord] = []
    for coupon in active:
        updated, finalized = settle_coupon(
            coupon, cached_matches, espn_id_to_canonical, now_utc=ref_now
        )
        if not finalized:
            still_active.append(updated)
            continue

        newly_settled.append(updated)
        settled_cnt += 1
        if updated.status == "WON":
            won_cnt += 1
            avail = round(avail + updated.payout_tl, 2)
            total_returned = round(total_returned + updated.payout_tl, 2)
            txs.append(
                BankrollTransaction(
                    tx_id=f"TX-WIN-{updated.coupon_id}",
                    timestamp_utc=ref_now,
                    kind="PAYOUT_WIN",
                    coupon_id=updated.coupon_id,
                    round_id=updated.round_id,
                    amount_tl=updated.payout_tl,
                    balance_after_tl=avail,
                    note=f"{updated.title} kazandı (Oran {updated.effective_total_odds:.2f})",
                )
            )
        elif updated.status == "VOID":
            void_cnt += 1
            avail = round(avail + updated.payout_tl, 2)
            total_returned = round(total_returned + updated.payout_tl, 2)
            txs.append(
                BankrollTransaction(
                    tx_id=f"TX-VOID-{updated.coupon_id}",
                    timestamp_utc=ref_now,
                    kind="REFUND_VOID",
                    coupon_id=updated.coupon_id,
                    round_id=updated.round_id,
                    amount_tl=updated.payout_tl,
                    balance_after_tl=avail,
                    note=f"{updated.title} iade edildi (tüm maçlar VOID)",
                )
            )
        else:
            lost_cnt += 1
            txs.append(
                BankrollTransaction(
                    tx_id=f"TX-LOSS-{updated.coupon_id}",
                    timestamp_utc=ref_now,
                    kind="SETTLE_LOSS",
                    coupon_id=updated.coupon_id,
                    round_id=updated.round_id,
                    amount_tl=0.0,
                    balance_after_tl=avail,
                    note=f"{updated.title} kaybetti (-{updated.stake_tl:.2f} TL)",
                )
            )

    if newly_settled:
        settled_hist = (list(reversed(newly_settled)) + settled_hist)[:60]

    # 2. If all coupons from previous round are settled (0 open), open next round of 5 combined coupons!
    status_note: str | None = None
    if len(still_active) == 0:
        next_round = round_id + 1
        new_coupons, note = build_five_combined_coupons(
            snapshot,
            round_id=next_round,
            available_balance_tl=avail,
            now_utc=ref_now,
        )
        if new_coupons:
            round_id = next_round
            for c in new_coupons:
                avail = round(avail - c.stake_tl, 2)
                total_staked = round(total_staked + c.stake_tl, 2)
                played_cnt += 1
                txs.append(
                    BankrollTransaction(
                        tx_id=f"TX-STK-{c.coupon_id}",
                        timestamp_utc=ref_now,
                        kind="STAKE",
                        coupon_id=c.coupon_id,
                        round_id=round_id,
                        amount_tl=-c.stake_tl,
                        balance_after_tl=avail,
                        note=f"{c.title} oynandı ({len(c.legs)} maç, oran {c.initial_total_odds:.2f})",
                    )
                )
            still_active = new_coupons
            status_note = f"Tur #{round_id} aktif — {len(new_coupons)} kombine kupon oynandı"
        else:
            status_note = note
    else:
        status_note = f"Tur #{round_id} devam ediyor ({len(still_active)} açık kupon sonuç bekleniyor)"

    reserved = round(sum(c.stake_tl for c in still_active if c.status == "PENDING"), 2)
    equity = round(avail + reserved, 2)
    realized_pnl = round(equity - float(state["initial_bankroll_tl"]), 2)
    # ROI over settled stake (or 0.0 when no settled stakes yet)
    settled_staked = round(total_staked - reserved, 2)
    roi_pct = round(((total_returned - settled_staked) / settled_staked) * 100.0, 2) if settled_staked > 0 else 0.0

    # Persist state atomically
    txs_trimmed = txs[-120:]
    new_state = {
        "initial_bankroll_tl": float(state["initial_bankroll_tl"]),
        "available_balance_tl": avail,
        "total_staked_tl": total_staked,
        "total_returned_tl": total_returned,
        "current_round_id": round_id,
        "total_coupons_played": played_cnt,
        "settled_coupons_count": settled_cnt,
        "won_coupons_count": won_cnt,
        "lost_coupons_count": lost_cnt,
        "void_coupons_count": void_cnt,
        "active_coupons": [c.model_dump(mode="json") for c in still_active],
        "settled_coupons": [c.model_dump(mode="json") for c in settled_hist],
        "transactions": [t.model_dump(mode="json") for t in txs_trimmed],
        "last_notified_round_opened": int(state.get("last_notified_round_opened", 0)),
        "notified_settled_coupon_ids": list(state.get("notified_settled_coupon_ids", []))[-120:],
        "telegram_meta": dict(state.get("telegram_meta") or {}),
    }
    def _commit() -> None:
        archive_dir.mkdir(parents=True, exist_ok=True)
        if newly_settled:
            _append_settled_coupons_jsonl(archive_dir, newly_settled, ref_now)
        sp = _state_path(archive_dir)
        tmp = sp.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(new_state, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(sp)

    # Compute all-time per-strategy (slot 1..5) performance across full archive + current state
    all_settled_by_id: dict[str, CouponRecord] = {}
    if archive_dir.exists():
        for cfile in sorted(archive_dir.glob("coupons_*.jsonl")):
            for line in cfile.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    rec_c = CouponRecord.model_validate_json(line)
                    all_settled_by_id[rec_c.coupon_id] = rec_c
                except Exception:
                    continue
    for c in settled_hist:
        all_settled_by_id[c.coupon_id] = c
    for c in newly_settled:
        all_settled_by_id[c.coupon_id] = c

    strategy_stats: list[StrategyPerformanceRow] = []
    for slot in range(1, 6):
        sc = [c for c in all_settled_by_id.values() if c.slot == slot]
        ac = [c for c in still_active if c.slot == slot and c.status == "PENDING"]
        s_won = sum(1 for c in sc if c.status == "WON")
        s_lost = sum(1 for c in sc if c.status == "LOST")
        s_void = sum(1 for c in sc if c.status == "VOID")
        s_staked = round(sum(c.stake_tl for c in sc), 2)
        s_ret = round(sum(c.payout_tl for c in sc), 2)
        s_net = round(s_ret - s_staked, 2)
        s_roi = round((s_net / s_staked) * 100.0, 2) if s_staked > 0 else 0.0
        strategy_stats.append(
            StrategyPerformanceRow(
                slot=slot,
                won_count=s_won,
                lost_count=s_lost,
                void_count=s_void,
                open_count=len(ac),
                staked_tl=s_staked,
                returned_tl=s_ret,
                net_profit_tl=s_net,
                roi_pct=s_roi,
            )
        )

    public_bankroll = PublicBankroll(
        updated_at_utc=ref_now,
        initial_bankroll_tl=float(state["initial_bankroll_tl"]),
        available_balance_tl=avail,
        reserved_in_open_coupons_tl=reserved,
        total_equity_tl=equity,
        total_staked_tl=total_staked,
        total_returned_tl=total_returned,
        realized_pnl_tl=realized_pnl,
        roi_pct=roi_pct,
        current_round_id=round_id,
        total_coupons_played=played_cnt,
        settled_coupons_count=settled_cnt,
        won_coupons_count=won_cnt,
        lost_coupons_count=lost_cnt,
        void_coupons_count=void_cnt,
        open_coupons_count=len(still_active),
        status_note=status_note,
        strategy_stats=strategy_stats,
        active_coupons=still_active,
        settled_coupons=settled_hist,
        transactions=list(reversed(txs_trimmed)),
    )
    return public_bankroll, _commit


def update_bankroll_and_coupons(
    archive_dir: Path,
    *,
    snapshot: PublicSnapshot,
    cached_matches: list[CachedMatch],
    espn_id_to_canonical: dict[str, str],
    now_utc: datetime | None = None,
    persist: bool = True,
) -> PublicBankroll:
    """Autonomous cycle: settle finished coupons -> credit bankroll -> open 5 new coupons when round clears."""
    public_bankroll, commit_fn = stage_bankroll_and_coupons(
        archive_dir,
        snapshot=snapshot,
        cached_matches=cached_matches,
        espn_id_to_canonical=espn_id_to_canonical,
        now_utc=now_utc,
    )
    if persist:
        commit_fn()
    return public_bankroll
