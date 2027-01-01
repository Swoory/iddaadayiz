"""Unit tests for GitHub-Secrets Telegram coupon, live-edit, pin, singles, shifts, scorecard & commands."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest

from src.coupons.ledger import update_bankroll_and_coupons
from src.coupons.telegram_notify import (
    MAX_TG_MESSAGE_LEN,
    build_strategy_scorecard,
    detect_adverse_coupon_shifts,
    format_adverse_shifts_message,
    format_daily_mbs1_singles_message,
    format_new_round_messages,
    format_settled_coupons_messages,
    format_weekly_scorecard_message,
    select_top_mbs1_singles,
    sync_telegram_notifications,
)
from src.verify.schemas import PublicSnapshot
from tests._helpers import load_rich_test_snapshot

ROOT = Path(__file__).resolve().parents[2]
PUBLIC_DIR = ROOT / "data" / "public"


def _assert_valid_telegram_html(msg: str) -> None:
    """Verify balanced HTML tags and zero unescaped '&' characters."""
    assert re.search(r"&(?!amp;|lt;|gt;|quot;)", msg) is None, f"Unescaped '&' in Telegram HTML:\n{msg}"
    for tag in ("b", "i", "code", "blockquote"):
        assert msg.count(f"<{tag}>") == msg.count(f"</{tag}>"), f"Unbalanced <{tag}> in:\n{msg}"


def test_telegram_formatting_escaping_and_chunking(tmp_path: Path) -> None:
    snap = load_rich_test_snapshot(PUBLIC_DIR)
    bank = update_bankroll_and_coupons(
        tmp_path,
        snapshot=snap,
        cached_matches=[],
        espn_id_to_canonical={},
        now_utc=snap.generated_at_utc,
    )

    coupons = list(bank.active_coupons)
    coupons[0] = coupons[0].model_copy(
        update={
            "legs": [
                coupons[0].legs[0].model_copy(
                    update={
                        "home_team": "Brighton & <Hove>",
                        "market_key": "2_700",
                        "market_name": "Altı/Üstü 2.5 ve Karşılıklı Gol",
                        "line": "2.5",
                        "pick": "Üst ve Var",
                    }
                ),
                *coupons[0].legs[1:],
            ]
        }
    )

    msgs = format_new_round_messages(
        coupons,
        round_id=bank.current_round_id,
        total_equity_tl=bank.total_equity_tl,
        available_balance_tl=bank.available_balance_tl,
        reserved_tl=bank.reserved_in_open_coupons_tl,
    )
    assert len(msgs) >= 1
    for m in msgs:
        assert len(m) <= MAX_TG_MESSAGE_LEN
        _assert_valid_telegram_html(m)

    joined = "\n".join(msgs)
    assert "Brighton &amp; &lt;Hove&gt;" in joined
    assert "2.5 Üst &amp; KG Var" in joined
    assert "Tur #1" in joined
    assert "5.000 TL" in joined
    assert "<blockquote>" in joined

    settled_mock = [
        coupons[0].model_copy(
            update={
                "status": "WON",
                "payout_tl": 540.80,
                "net_profit_tl": 380.80,
                "legs": [
                    coupons[0].legs[0].model_copy(update={"status": "WON", "ft_score": "2-1"}),
                    *[l.model_copy(update={"status": "LOST", "ft_score": "0-0"}) for l in coupons[0].legs[1:]],
                ],
            }
        )
    ]
    s_msgs = format_settled_coupons_messages(
        settled_mock,
        total_equity_tl=5380.80,
        available_balance_tl=4840.80,
        realized_pnl_tl=380.80,
        roi_pct=238.0,
        won_count=1,
        lost_count=0,
        void_count=0,
    )
    assert len(s_msgs) == 1
    _assert_valid_telegram_html(s_msgs[0])
    assert "✅ Brighton &amp; &lt;Hove&gt;" in s_msgs[0]
    assert "❌ " in s_msgs[0]
    assert "<code>2-1</code>" in s_msgs[0]
    assert "+380,80 TL" in s_msgs[0]
    assert "540,80 TL" in s_msgs[0]


def test_telegram_sync_deduplicates_and_ledger_preserves_cursors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snap = load_rich_test_snapshot(PUBLIC_DIR)
    update_bankroll_and_coupons(
        tmp_path,
        snapshot=snap,
        cached_matches=[],
        espn_id_to_canonical={},
        now_utc=snap.generated_at_utc,
    )

    sent_payloads: list[dict[str, Any]] = []

    def fake_post(self: httpx.Client, url: str, json: dict[str, Any] | None = None, **kwargs: Any) -> httpx.Response:
        if url.endswith("/sendMessage"):
            sent_payloads.append({"url": url, "json": json})
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 100 + len(sent_payloads)}})
        return httpx.Response(200, json={"ok": True, "result": True})

    def fake_get(self: httpx.Client, url: str, **kwargs: Any) -> httpx.Response:
        return httpx.Response(200, json={"ok": True, "result": []})

    monkeypatch.setattr(httpx.Client, "post", fake_post)
    monkeypatch.setattr(httpx.Client, "get", fake_get)

    res1 = sync_telegram_notifications(
        tmp_path, bot_token="FAKE_TOKEN_123", chat_id="999999", strict=True, snapshot=snap, now_utc=snap.generated_at_utc
    )
    assert res1["sent_messages"] >= 1
    assert res1["notified_round"] == 1
    assert res1["pinned_message_id"] == 101
    first_count = len(sent_payloads)
    assert "reply_markup" in sent_payloads[-1]["json"]

    # 2nd sync -> zero duplicate messages
    res2 = sync_telegram_notifications(
        tmp_path, bot_token="FAKE_TOKEN_123", chat_id="999999", strict=True, snapshot=snap, now_utc=snap.generated_at_utc
    )
    assert res2["sent_messages"] == 0
    assert res2["edited_messages"] == 0
    assert res2["skipped"] == "already_up_to_date"
    assert len(sent_payloads) == first_count

    # force_active=True -> re-sends active Round #1 on demand
    res3 = sync_telegram_notifications(
        tmp_path,
        bot_token="FAKE_TOKEN_123",
        chat_id="999999",
        strict=True,
        force_active=True,
        snapshot=snap,
        now_utc=snap.generated_at_utc,
    )
    assert res3["sent_messages"] >= 1
    assert res3["notified_round"] == 1
    assert len(sent_payloads) > first_count

    # Subsequent ledger run must preserve BOTH last_notified_round_opened AND telegram_meta!
    update_bankroll_and_coupons(
        tmp_path,
        snapshot=snap,
        cached_matches=[],
        espn_id_to_canonical={},
        now_utc=snap.generated_at_utc,
    )
    state = json.loads((tmp_path / "bankroll_state.json").read_text(encoding="utf-8"))
    assert state["last_notified_round_opened"] == 1
    assert state["telegram_meta"]["active_round_id"] == 1
    assert state["telegram_meta"]["pinned_message_id"] is not None


def test_telegram_error_sanitizes_secret_token(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    snap = load_rich_test_snapshot(PUBLIC_DIR)
    update_bankroll_and_coupons(
        tmp_path,
        snapshot=snap,
        cached_matches=[],
        espn_id_to_canonical={},
        now_utc=snap.generated_at_utc,
    )

    secret = "123456:SUPER_SECRET_BOT_TOKEN_XYZ"

    def fake_post_err(self: httpx.Client, url: str, **kwargs: Any) -> httpx.Response:
        raise httpx.ConnectError(f"Failed calling {url}")

    def fake_get_empty(self: httpx.Client, url: str, **kwargs: Any) -> httpx.Response:
        return httpx.Response(200, json={"ok": True, "result": []})

    monkeypatch.setattr(httpx.Client, "post", fake_post_err)
    monkeypatch.setattr(httpx.Client, "get", fake_get_empty)

    res = sync_telegram_notifications(
        tmp_path, bot_token=secret, chat_id="999999", strict=False, snapshot=snap, now_utc=snap.generated_at_utc
    )
    assert "error" in res
    assert secret not in res["error"]
    assert "***" in res["error"]


def test_live_in_place_edit_and_auto_pin_on_leg_settlement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snap = load_rich_test_snapshot(PUBLIC_DIR)
    update_bankroll_and_coupons(
        tmp_path,
        snapshot=snap,
        cached_matches=[],
        espn_id_to_canonical={},
        now_utc=snap.generated_at_utc,
    )

    calls: list[tuple[str, dict[str, Any]]] = []

    def fake_post(self: httpx.Client, url: str, json: dict[str, Any] | None = None, **kwargs: Any) -> httpx.Response:
        ep = url.rsplit("/", 1)[-1]
        calls.append((ep, json or {}))
        if ep == "sendMessage":
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 500 + len(calls)}})
        return httpx.Response(200, json={"ok": True, "result": True})

    def fake_get(self: httpx.Client, url: str, **kwargs: Any) -> httpx.Response:
        return httpx.Response(200, json={"ok": True, "result": []})

    monkeypatch.setattr(httpx.Client, "post", fake_post)
    monkeypatch.setattr(httpx.Client, "get", fake_get)

    # Initial open -> sendMessage + pinChatMessage
    res1 = sync_telegram_notifications(
        tmp_path, bot_token="TOK", chat_id="123", strict=True, snapshot=snap, now_utc=snap.generated_at_utc
    )
    assert res1["sent_messages"] >= 1
    assert any(ep == "pinChatMessage" for ep, _ in calls)

    # Mark leg 0 of Kupon 1 as WON (2-0) directly in bankroll_state.json
    sp = tmp_path / "bankroll_state.json"
    st = json.loads(sp.read_text(encoding="utf-8"))
    st["active_coupons"][0]["legs"][0]["status"] = "WON"
    st["active_coupons"][0]["legs"][0]["ft_score"] = "2-0"
    sp.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")

    calls.clear()
    res2 = sync_telegram_notifications(
        tmp_path, bot_token="TOK", chat_id="123", strict=True, snapshot=snap, now_utc=snap.generated_at_utc
    )
    assert res2["sent_messages"] == 0, "Must NOT spam a new message when only a leg settled"
    assert res2["edited_messages"] == 1, "Must live-edit the existing round card in place"
    edit_payloads = [p for ep, p in calls if ep == "editMessageText"]
    assert len(edit_payloads) == 1
    assert "✅" in edit_payloads[0]["text"]
    assert "<code>2-0</code>" in edit_payloads[0]["text"]
    _assert_valid_telegram_html(edit_payloads[0]["text"])

    # Next sync with no further changes -> 0 edits, 0 sends
    calls.clear()
    res3 = sync_telegram_notifications(
        tmp_path, bot_token="TOK", chat_id="123", strict=True, snapshot=snap, now_utc=snap.generated_at_utc
    )
    assert res3["edited_messages"] == 0
    assert res3["sent_messages"] == 0


def test_morning_mbs1_singles_and_monday_weekly_scorecard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snap = load_rich_test_snapshot(PUBLIC_DIR)
    update_bankroll_and_coupons(
        tmp_path,
        snapshot=snap,
        cached_matches=[],
        espn_id_to_canonical={},
        now_utc=snap.generated_at_utc,
    )

    # Seed 1 settled coupon so Monday weekly scorecard triggers
    sp = tmp_path / "bankroll_state.json"
    st = json.loads(sp.read_text(encoding="utf-8"))
    settled_c = dict(st["active_coupons"][0])
    settled_c["coupon_id"] = "R000-K1"
    settled_c["round_id"] = 0
    settled_c["status"] = "WON"
    settled_c["payout_tl"] = 320.0
    settled_c["net_profit_tl"] = 220.0
    settled_c["settled_at_utc"] = snap.generated_at_utc.isoformat()
    st["settled_coupons"] = [settled_c]
    st["settled_coupons_count"] = 1
    st["won_coupons_count"] = 1
    st["last_notified_round_opened"] = 1
    st["notified_settled_coupon_ids"] = ["R000-K1"]
    sp.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")

    # Test singles selector + formatter directly
    picks = select_top_mbs1_singles(snap, now_utc=snap.generated_at_utc, max_items=3)
    if picks:
        msg_s = format_daily_mbs1_singles_message(picks, tr_date_str="31.12")
        _assert_valid_telegram_html(msg_s)
        assert "MBS 1" in msg_s

    # Test weekly scorecard formatter directly
    monday_utc = datetime(2026, 12, 28, 5, 30, tzinfo=timezone.utc)  # Monday 08:30 TR!
    sc = build_strategy_scorecard(tmp_path, st, now_utc=monday_utc)
    msg_w = format_weekly_scorecard_message(sc)
    _assert_valid_telegram_html(msg_w)
    assert "Haftalık Kasa" in msg_w
    assert "Güvenli Çekirdek" in msg_w

    sent_texts: list[str] = []

    def fake_post(self: httpx.Client, url: str, json: dict[str, Any] | None = None, **kwargs: Any) -> httpx.Response:
        if url.endswith("/sendMessage"):
            sent_texts.append((json or {}).get("text", ""))
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 700 + len(sent_texts)}})
        return httpx.Response(200, json={"ok": True, "result": True})

    def fake_get(self: httpx.Client, url: str, **kwargs: Any) -> httpx.Response:
        return httpx.Response(200, json={"ok": True, "result": []})

    monkeypatch.setattr(httpx.Client, "post", fake_post)
    monkeypatch.setattr(httpx.Client, "get", fake_get)

    # Full run on Monday -> sends weekly scorecard once (and daily singles if any MBS=1 within 28h)
    res1 = sync_telegram_notifications(
        tmp_path, bot_token="TOK", chat_id="123", strict=True, snapshot=snap, mode="full", now_utc=monday_utc
    )
    assert res1["sent_weekly_scorecard"] is True

    # 2nd full run same Monday -> deduplicated!
    res2 = sync_telegram_notifications(
        tmp_path, bot_token="TOK", chat_id="123", strict=True, snapshot=snap, mode="full", now_utc=monday_utc
    )
    assert res2["sent_weekly_scorecard"] is False
    assert res2["sent_daily_singles"] is False


def test_prematch_adverse_odds_shift_alert_deduplicated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snap = load_rich_test_snapshot(PUBLIC_DIR)
    bank = update_bankroll_and_coupons(
        tmp_path,
        snapshot=snap,
        cached_matches=[],
        espn_id_to_canonical={},
        now_utc=snap.generated_at_utc,
    )

    # Mutate snapshot so leg 0 of Kupon 1 drifts sharply adverse (+35% odd jump!)
    target_leg = bank.active_coupons[0].legs[0]
    mutated_matches = []
    for m in snap.matches:
        if m.id == target_leg.match_id:
            new_mkts = []
            for mk in m.markets:
                if mk.market_key == target_leg.market_key and mk.line == target_leg.line:
                    new_outs = [
                        o.model_copy(update={"odds_iddaa": round(target_leg.odds_iddaa * 1.35 + 0.1, 2)})
                        if o.name == target_leg.pick
                        else o
                        for o in mk.outcomes
                    ]
                    new_mkts.append(mk.model_copy(update={"outcomes": new_outs}))
                else:
                    new_mkts.append(mk)
            mutated_matches.append(m.model_copy(update={"markets": new_mkts}))
        else:
            mutated_matches.append(m)
    drifted_snap = snap.model_copy(update={"matches": mutated_matches})

    shifts = detect_adverse_coupon_shifts(
        bank.active_coupons, drifted_snap, now_utc=snap.generated_at_utc, already_notified_keys=set()
    )
    assert len(shifts) >= 1
    msg = format_adverse_shifts_message(shifts)
    _assert_valid_telegram_html(msg)
    assert "⚠️" in msg

    # Mark round already notified so only shift alert sends
    sp = tmp_path / "bankroll_state.json"
    st = json.loads(sp.read_text(encoding="utf-8"))
    st["last_notified_round_opened"] = 1
    sp.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")

    def fake_post(self: httpx.Client, url: str, json: dict[str, Any] | None = None, **kwargs: Any) -> httpx.Response:
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 801}})

    def fake_get(self: httpx.Client, url: str, **kwargs: Any) -> httpx.Response:
        return httpx.Response(200, json={"ok": True, "result": []})

    monkeypatch.setattr(httpx.Client, "post", fake_post)
    monkeypatch.setattr(httpx.Client, "get", fake_get)

    res1 = sync_telegram_notifications(
        tmp_path, bot_token="TOK", chat_id="123", strict=True, snapshot=drifted_snap, now_utc=snap.generated_at_utc
    )
    assert res1["sent_shift_alerts"] >= 1

    # 2nd sync -> same shift never alerts twice
    res2 = sync_telegram_notifications(
        tmp_path, bot_token="TOK", chat_id="123", strict=True, snapshot=drifted_snap, now_utc=snap.generated_at_utc
    )
    assert res2["sent_shift_alerts"] == 0


def test_telegram_commands_kasa_kupon_gununmaclari_karne_and_webhook_409_safety(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snap = load_rich_test_snapshot(PUBLIC_DIR)
    update_bankroll_and_coupons(
        tmp_path,
        snapshot=snap,
        cached_matches=[],
        espn_id_to_canonical={},
        now_utc=snap.generated_at_utc,
    )
    sp = tmp_path / "bankroll_state.json"
    st = json.loads(sp.read_text(encoding="utf-8"))
    st["last_notified_round_opened"] = 1
    sp.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")

    sent_msgs: list[str] = []

    def fake_post(self: httpx.Client, url: str, json: dict[str, Any] | None = None, **kwargs: Any) -> httpx.Response:
        if url.endswith("/sendMessage"):
            sent_msgs.append((json or {}).get("text", ""))
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 900 + len(sent_msgs)}})
        return httpx.Response(200, json={"ok": True, "result": True})

    def fake_get_cmds(self: httpx.Client, url: str, **kwargs: Any) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "ok": True,
                "result": [
                    {"update_id": 10, "message": {"chat": {"id": 999999, "type": "private"}, "text": "/kasa"}},
                    {"update_id": 11, "message": {"chat": {"id": -100777, "type": "supergroup"}, "text": "/kupon"}},  # group ignored!
                    {"update_id": 12, "message": {"chat": {"id": 999999, "type": "private"}, "text": "/kupon@mybot"}},
                    {"update_id": 13, "message": {"chat": {"id": 999999, "type": "private"}, "text": "/gununmaclari"}},
                    {"update_id": 14, "message": {"chat": {"id": 999999, "type": "private"}, "text": "/karne"}},
                ],
            },
        )

    monkeypatch.setattr(httpx.Client, "post", fake_post)
    monkeypatch.setattr(httpx.Client, "get", fake_get_cmds)

    res = sync_telegram_notifications(
        tmp_path, bot_token="TOK", chat_id="999999", strict=True, snapshot=snap, now_utc=snap.generated_at_utc
    )
    assert res["command_replies"] == 4
    for m in sent_msgs:
        _assert_valid_telegram_html(m)
    assert any("Kasa Özeti" in m for m in sent_msgs)
    assert any("Tur #1" in m for m in sent_msgs)
    assert any("MBS 1 Tekliler" in m for m in sent_msgs)
    assert any("Karne" in m for m in sent_msgs)

    # HTTP 409 (Cloudflare webhook active) must coexist silently without error
    def fake_get_409(self: httpx.Client, url: str, **kwargs: Any) -> httpx.Response:
        return httpx.Response(409, json={"ok": False, "description": "Conflict: webhook active"})

    monkeypatch.setattr(httpx.Client, "get", fake_get_409)
    res_wh = sync_telegram_notifications(
        tmp_path, bot_token="TOK", chat_id="999999", strict=True, snapshot=snap, now_utc=snap.generated_at_utc
    )
    assert res_wh["command_replies"] == 0
    assert "error" not in res_wh


def test_coupon_copy_text_limit_and_live_bulletin_filters(tmp_path: Path) -> None:
    from src.coupons.telegram_notify import (
        MAX_COPY_TEXT_LEN,
        _build_coupon_copy_text,
        _bulletin_reply_markup,
        _coupon_reply_markup,
        format_filtered_bulletin_message,
        select_filtered_bulletin_picks,
    )

    snap = load_rich_test_snapshot(PUBLIC_DIR)
    bank = update_bankroll_and_coupons(
        tmp_path,
        snapshot=snap,
        cached_matches=[],
        espn_id_to_canonical={},
        now_utc=snap.generated_at_utc,
    )

    # Verify 1-tap coupon copy_text buttons are strictly <= 255 chars & no ugly '↗' icon
    c_markup = _coupon_reply_markup(bank.active_coupons)
    all_btns = [btn for row in c_markup["inline_keyboard"] for btn in row]
    copy_btns = [b for b in all_btns if "copy_text" in b]
    assert len(copy_btns) == len(bank.active_coupons)
    for btn in copy_btns:
        txt = btn["copy_text"]["text"]
        assert 10 <= len(txt) <= MAX_COPY_TEXT_LEN
    for btn in all_btns:
        assert "↗" not in btn["text"]
    cb_vals = {b.get("callback_data") for b in all_btns}
    assert {"bf_new:tier1", "bf_new:conf", "bf_new:goals"}.issubset(cb_vals)

    # Verify all 4 live bulletin filters (mbs1, tier1, conf -> top 10, goals)
    for fk in ("mbs1", "tier1", "conf", "goals"):
        picks = select_filtered_bulletin_picks(snap, filter_key=fk, now_utc=snap.generated_at_utc)
        if fk == "conf":
            assert len(picks) == 10, f"Yüksek Güven filter must list top 10 picks on rich bulletin (got {len(picks)})"
        else:
            assert len(picks) <= 5
        html_msg = format_filtered_bulletin_message(picks, filter_key=fk, tr_date_str="31.12")
        _assert_valid_telegram_html(html_msg)
        b_markup = _bulletin_reply_markup(picks, active_filter=fk)
        b_btns = [btn for row in b_markup["inline_keyboard"] for btn in row]
        for btn in b_btns:
            assert "↗" not in btn["text"]
            if "copy_text" in btn:
                assert 1 <= len(btn["copy_text"]["text"]) <= MAX_COPY_TEXT_LEN
        assert {f"bf_edit:{k}" for k in ("mbs1", "tier1", "conf", "goals")}.issubset(
            {b.get("callback_data") for b in b_btns}
        )


def test_dual_destination_dm_and_public_channel_delivery_and_live_edit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snap = load_rich_test_snapshot(PUBLIC_DIR)
    update_bankroll_and_coupons(
        tmp_path,
        snapshot=snap,
        cached_matches=[],
        espn_id_to_canonical={},
        now_utc=snap.generated_at_utc,
    )

    # Simulate Round #1 already sent to owner DM, but brand-new public channel hasn't received it yet!
    sp = tmp_path / "bankroll_state.json"
    st = json.loads(sp.read_text(encoding="utf-8"))
    st["last_notified_round_opened"] = 1
    st["telegram_meta"] = {
        "active_round_id": 1,
        "active_round_message_ids": [101],
        "active_round_last_hashes": ["old_hash"],
    }
    sp.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")

    calls: list[tuple[str, dict[str, Any]]] = []

    def fake_post(self: httpx.Client, url: str, json: dict[str, Any] | None = None, **kwargs: Any) -> httpx.Response:
        ep = url.rsplit("/", 1)[-1]
        calls.append((ep, json or {}))
        if ep == "sendMessage":
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 300 + len(calls)}})
        return httpx.Response(200, json={"ok": True, "result": True})

    def fake_get(self: httpx.Client, url: str, **kwargs: Any) -> httpx.Response:
        return httpx.Response(200, json={"ok": True, "result": []})

    monkeypatch.setattr(httpx.Client, "post", fake_post)
    monkeypatch.setattr(httpx.Client, "get", fake_get)

    # 1st sync: catches up @iddaadayiz_tr (send + pin) WITHOUT duplicating DM sendMessage!
    res1 = sync_telegram_notifications(
        tmp_path,
        bot_token="TOK",
        chat_id="999999",
        channel_id="@iddaadayiz_tr",
        strict=True,
        snapshot=snap,
        now_utc=snap.generated_at_utc,
    )
    assert res1["notified_round"] is None
    assert res1["channel_notified_round"] == 1
    assert res1["channel_pinned_message_id"] is not None
    send_chats = [p["chat_id"] for ep, p in calls if ep == "sendMessage"]
    assert send_chats == ["@iddaadayiz_tr"]

    # Mark leg 0 WON -> BOTH owner DM and @iddaadayiz_tr must receive editMessageText!
    st = json.loads(sp.read_text(encoding="utf-8"))
    st["active_coupons"][0]["legs"][0]["status"] = "WON"
    st["active_coupons"][0]["legs"][0]["ft_score"] = "2-1"
    sp.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")

    calls.clear()
    res2 = sync_telegram_notifications(
        tmp_path,
        bot_token="TOK",
        chat_id="999999",
        channel_id="@iddaadayiz_tr",
        strict=True,
        snapshot=snap,
        now_utc=snap.generated_at_utc,
    )
    edit_chats = {p["chat_id"] for ep, p in calls if ep == "editMessageText"}
    assert edit_chats == {"999999", "@iddaadayiz_tr"}
    assert res2["edited_messages"] == 2

    # Channel markup MUST use deep-link URLs (zero callback_data hijack risk), while DM keeps callback_data
    chan_edits = [p for ep, p in calls if ep == "editMessageText" and p["chat_id"] == "@iddaadayiz_tr"]
    dm_edits = [p for ep, p in calls if ep == "editMessageText" and p["chat_id"] == "999999"]
    chan_btns = [b for row in chan_edits[0]["reply_markup"]["inline_keyboard"] for b in row]
    dm_btns = [b for row in dm_edits[0]["reply_markup"]["inline_keyboard"] for b in row]
    assert all("callback_data" not in b for b in chan_btns), "Public channel must never expose callback_data buttons"
    assert any("?start=bf_tier1" in b.get("url", "") for b in chan_btns)
    assert any(b.get("callback_data") == "bf_new:tier1" for b in dm_btns)

    # Live edit resilience when message chunk count shrinks (2 tracked IDs -> 1 formatted chunk)
    st = json.loads(sp.read_text(encoding="utf-8"))
    st["telegram_meta"]["active_round_message_ids"] = [201, 202]
    st["telegram_meta"]["active_round_last_hashes"] = ["old1", "old2"]
    sp.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
    calls.clear()
    res3 = sync_telegram_notifications(
        tmp_path,
        bot_token="TOK",
        chat_id="999999",
        channel_id="",
        strict=True,
        snapshot=snap,
        now_utc=snap.generated_at_utc,
    )
    edited_ids = [p["message_id"] for ep, p in calls if ep == "editMessageText"]
    assert edited_ids == [201, 202] and res3["edited_messages"] == 2



