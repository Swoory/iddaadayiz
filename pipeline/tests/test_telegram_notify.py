"""Unit tests for GitHub-Secrets Telegram coupon & bankroll notification engine."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import httpx
import pytest

from src.coupons.ledger import update_bankroll_and_coupons
from src.coupons.telegram_notify import (
    MAX_TG_MESSAGE_LEN,
    format_new_round_messages,
    format_settled_coupons_messages,
    sync_telegram_notifications,
)
from src.verify.schemas import PublicSnapshot

ROOT = Path(__file__).resolve().parents[2]
PUBLIC_DIR = ROOT / "data" / "public"


def _assert_valid_telegram_html(msg: str) -> None:
    """Verify balanced HTML tags and zero unescaped '&' characters."""
    assert re.search(r"&(?!amp;|lt;|gt;|quot;)", msg) is None, f"Unescaped '&' in Telegram HTML:\n{msg}"
    for tag in ("b", "i", "code", "blockquote"):
        assert msg.count(f"<{tag}>") == msg.count(f"</{tag}>"), f"Unbalanced <{tag}> in:\n{msg}"


def test_telegram_formatting_escaping_and_chunking(tmp_path: Path) -> None:
    snap = PublicSnapshot.model_validate_json((PUBLIC_DIR / "snapshot.json").read_text(encoding="utf-8"))
    bank = update_bankroll_and_coupons(
        tmp_path,
        snapshot=snap,
        cached_matches=[],
        espn_id_to_canonical={},
        now_utc=snap.generated_at_utc,
    )

    # Inject HTML special characters + combo market (&) to verify shorthand & HTML escaping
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
    snap = PublicSnapshot.model_validate_json((PUBLIC_DIR / "snapshot.json").read_text(encoding="utf-8"))
    update_bankroll_and_coupons(
        tmp_path,
        snapshot=snap,
        cached_matches=[],
        espn_id_to_canonical={},
        now_utc=snap.generated_at_utc,
    )

    sent_payloads: list[dict[str, Any]] = []

    def fake_post(self: httpx.Client, url: str, json: dict[str, Any] | None = None, **kwargs: Any) -> httpx.Response:
        sent_payloads.append({"url": url, "json": json})
        return httpx.Response(200, json={"ok": True, "result": {"message_id": len(sent_payloads)}})

    monkeypatch.setattr(httpx.Client, "post", fake_post)

    # 1st sync -> sends active Round #1 coupons once
    res1 = sync_telegram_notifications(tmp_path, bot_token="FAKE_TOKEN_123", chat_id="999999", strict=True)
    assert res1["sent_messages"] >= 1
    assert res1["notified_round"] == 1
    first_count = len(sent_payloads)
    assert "reply_markup" in sent_payloads[-1]["json"]

    # 2nd sync -> zero duplicate messages
    res2 = sync_telegram_notifications(tmp_path, bot_token="FAKE_TOKEN_123", chat_id="999999", strict=True)
    assert res2["sent_messages"] == 0
    assert res2["skipped"] == "already_up_to_date"
    assert len(sent_payloads) == first_count

    # force_active=True -> re-sends active Round #1 on demand
    res3 = sync_telegram_notifications(
        tmp_path, bot_token="FAKE_TOKEN_123", chat_id="999999", strict=True, force_active=True
    )
    assert res3["sent_messages"] >= 1
    assert res3["notified_round"] == 1
    assert len(sent_payloads) > first_count

    # Subsequent ledger run must preserve last_notified_round_opened cursor!
    update_bankroll_and_coupons(
        tmp_path,
        snapshot=snap,
        cached_matches=[],
        espn_id_to_canonical={},
        now_utc=snap.generated_at_utc,
    )
    state = json.loads((tmp_path / "bankroll_state.json").read_text(encoding="utf-8"))
    assert state["last_notified_round_opened"] == 1


def test_telegram_error_sanitizes_secret_token(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    snap = PublicSnapshot.model_validate_json((PUBLIC_DIR / "snapshot.json").read_text(encoding="utf-8"))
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

    monkeypatch.setattr(httpx.Client, "post", fake_post_err)

    res = sync_telegram_notifications(tmp_path, bot_token=secret, chat_id="999999", strict=False)
    assert "error" in res
    assert secret not in res["error"]
    assert "***" in res["error"]
