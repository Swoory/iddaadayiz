"""Personal one-way Telegram notification engine powered strictly by GitHub Secrets.

Reads TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID exclusively from environment variables
(never written to source code, repo, or frontend). Tracks deduplication cursors
(`last_notified_round_opened`, `notified_settled_coupon_ids`) in
`data/archive/bankroll_state.json` so each new 5-coupon round and each settled coupon
batch is delivered to Telegram exactly once with zero spam.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

from src.markets.parser import classify_iddaa_market
from src.resolution.normalizer import fold_text
from src.verify.schemas import CouponLeg, CouponRecord, IddaaMarket

SITE_COUPONS_URL = "https://swoory.github.io/iddaadayiz/#/kuponlar"
TR_TZ = timezone(timedelta(hours=3))
MAX_TG_MESSAGE_LEN = 3800


def _fmt_tl(amount: float, *, signed: bool = False) -> str:
    """Compact TL formatter: whole amounts drop ',00' (5.000 TL), fractions keep 2 decimals (540,80 TL)."""
    val = float(amount)
    abs_val = abs(val)
    if abs(abs_val - round(abs_val)) < 1e-6:
        s = f"{int(round(abs_val)):,}".replace(",", ".")
    else:
        s = f"{abs_val:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
    if val < -1e-9:
        return f"-{s} TL"
    if signed and val > 1e-9:
        return f"+{s} TL"
    return f"{s} TL"


def _fmt_tr_date(dt: datetime) -> str:
    return dt.astimezone(TR_TZ).strftime("%d.%m")


def _fmt_tr_time(dt: datetime) -> str:
    return dt.astimezone(TR_TZ).strftime("%H:%M")


def _fmt_tr_short(dt: datetime) -> str:
    return dt.astimezone(TR_TZ).strftime("%d.%m %H:%M")


def _short_coupon_title(slot: int, title: str) -> str:
    """Shorten coupon title for single-line mobile readability."""
    clean = re.sub(r"^Kupon\s+\d+\s*[·\-:]\s*", "", title.strip())
    clean = clean.replace(" (+EV)", "").replace("(+EV)", "")
    clean = clean.replace("Yüksek Oran Mantıklı Kombine", "Yüksek Oran")
    clean = clean.strip() or title.strip()
    return f"{slot} · {clean}"


def _norm_dc(pick: str) -> str:
    s = pick.strip()
    s = re.sub(r"\s+ve\s+", "-", s, flags=re.IGNORECASE)
    return re.sub(r"\s+", "", s)


def _extract_line_str(leg: CouponLeg) -> str:
    if leg.line and leg.line.strip():
        return leg.line.strip().replace(",", ".")
    m = re.search(r"([+-]?\d+(?:[.,]\d+)?|\d+:\d+)", leg.market_name)
    if m:
        return m.group(1).replace(",", ".")
    return ""


def _short_pick_label(leg: CouponLeg) -> str:
    """Convert verbose İddaa market name + pick into crisp Turkish shorthand (plain text, unescaped)."""
    dummy = IddaaMarket(
        market_id=0,
        market_type=0,
        market_subtype=0,
        market_key=leg.market_key,
        name=leg.market_name,
        line=leg.line,
        outcomes=[],
    )
    spec = classify_iddaa_market(dummy)
    kind = spec.kind
    p = leg.pick.strip()
    ln = _extract_line_str(leg)

    if kind == "FT_1X2":
        return f"MS {p}"
    if kind == "FT_DC":
        return f"ÇŞ {_norm_dc(p)}"
    if kind == "FT_DNB":
        return f"Ber. İade {p}"
    if kind == "FT_BTTS":
        return f"KG {p}"
    if kind == "FT_OU":
        return f"{ln} {p}".strip()
    if kind == "HOME_OU":
        return f"Ev {ln} {p}".strip()
    if kind == "AWAY_OU":
        return f"Dep {ln} {p}".strip()
    if kind == "HT_1X2":
        return f"İY {p}"
    if kind == "HT_DC":
        return f"İY ÇŞ {_norm_dc(p)}"
    if kind == "HT_BTTS":
        return f"İY KG {p}"
    if kind == "HT_OU":
        return f"İY {ln} {p}".strip()
    if kind == "H2_OU":
        return f"2Y {ln} {p}".strip()
    if kind == "H2_1X2":
        return f"2Y {p}"
    if kind == "H2_BTTS":
        return f"2Y KG {p}"
    if kind == "HT_FT":
        return f"İY/MS {p.replace(' ', '')}"
    if kind == "FT_ODD_EVEN":
        return f"Gol {p}"
    if kind == "FT_HANDICAP":
        prefix = "Asya Hnd" if "asya" in fold_text(leg.market_name) else "Hnd"
        return f"{prefix} ({ln}) {p}" if ln else f"{prefix} {p}"

    parts = [x.strip() for x in re.split(r"\s+ve\s+", p, maxsplit=1, flags=re.IGNORECASE)]
    if len(parts) == 2:
        a, b = parts
        if kind == "COMBO_1X2_OU":
            return f"MS {a} & {ln} {b}".strip()
        if kind == "COMBO_1X2_BTTS":
            return f"MS {a} & KG {b}"
        if kind == "COMBO_OU_BTTS":
            return f"{ln} {a} & KG {b}".strip()
        if kind == "COMBO_DC_OU":
            return f"ÇŞ {_norm_dc(a)} & {ln} {b}".strip()
        if kind == "COMBO_DC_BTTS":
            return f"ÇŞ {_norm_dc(a)} & KG {b}"

    return f"{leg.market_name}: {p}"


def _chunk_blocks(header: str, blocks: list[str], footer: str = "") -> list[str]:
    """Assemble HTML message chunks guaranteed to stay well under Telegram's 4096-char cap."""
    messages: list[str] = []
    current = header
    for blk in blocks:
        candidate = f"{current}\n\n{blk}"
        if len(candidate) + (len(footer) + 2 if footer else 0) <= MAX_TG_MESSAGE_LEN:
            current = candidate
        else:
            if current.strip():
                messages.append(current)
            current = blk
    if footer:
        if len(current) + len(footer) + 2 <= MAX_TG_MESSAGE_LEN:
            current = f"{current}\n\n{footer}"
        else:
            if current.strip():
                messages.append(current)
            current = footer
    if current.strip():
        messages.append(current)
    return messages


def format_new_round_messages(
    active_coupons: list[CouponRecord],
    *,
    round_id: int,
    total_equity_tl: float,
    available_balance_tl: float,
    reserved_tl: float,
) -> list[str]:
    """Build clean, card-styled HTML Telegram messages for a newly opened 5-coupon round."""
    total_potential = sum(c.potential_payout_tl for c in active_coupons)

    all_kickoffs = sorted(leg.kickoff_utc for c in active_coupons for leg in c.legs)
    unique_dates: list[str] = []
    for dt in all_kickoffs:
        d = _fmt_tr_date(dt)
        if d not in unique_dates:
            unique_dates.append(d)

    single_day = len(unique_dates) == 1
    if single_day:
        date_badge = f" · {unique_dates[0]}"
    elif len(unique_dates) > 1:
        date_badge = f" · {unique_dates[0]}–{unique_dates[-1]}"
    else:
        date_badge = ""

    header = (
        f"<b>iddaadayiz · Tur #{round_id}</b>{date_badge}\n"
        f"Kasa <b>{_fmt_tl(total_equity_tl)}</b> · "
        f"Kupon <b>{_fmt_tl(reserved_tl)}</b> · "
        f"Olası <b>{_fmt_tl(total_potential)}</b>"
    )

    blocks: list[str] = []
    for c in active_coupons:
        short_title = html.escape(_short_coupon_title(c.slot, c.title))
        top = (
            f"<b>{short_title}</b>\n"
            f"Oran <b>{c.effective_total_odds:.2f}</b> · "
            f"{_fmt_tl(c.stake_tl)} → <b>{_fmt_tl(c.potential_payout_tl)}</b>"
        )
        leg_chunks: list[str] = []
        for leg in c.legs:
            ko = _fmt_tr_time(leg.kickoff_utc) if single_day else _fmt_tr_short(leg.kickoff_utc)
            home = html.escape(leg.home_team)
            away = html.escape(leg.away_team)
            short_pick = html.escape(_short_pick_label(leg))
            leg_chunks.append(
                f"<code>{ko}</code>  {home} – {away}\n"
                f"<b>{short_pick}</b> · {leg.odds_iddaa:.2f} <i>(%{leg.p_model * 100:.0f})</i>"
            )
        inner = top + "\n\n" + "\n\n".join(leg_chunks) if leg_chunks else top
        blocks.append(f"<blockquote>{inner}</blockquote>")

    return _chunk_blocks(header, blocks)


def format_settled_coupons_messages(
    settled_coupons: list[CouponRecord],
    *,
    total_equity_tl: float,
    available_balance_tl: float,
    realized_pnl_tl: float,
    roi_pct: float,
    won_count: int,
    lost_count: int,
    void_count: int,
) -> list[str]:
    """Build clean, card-styled HTML Telegram messages for newly settled coupons & updated bankroll."""
    record_str = f"{won_count}G {lost_count}M"
    if void_count > 0:
        record_str += f" {void_count}İ"

    header = (
        f"<b>iddaadayiz · Kupon Sonucu</b>\n"
        f"Kasa <b>{_fmt_tl(total_equity_tl)}</b> · "
        f"Net <b>{_fmt_tl(realized_pnl_tl, signed=True)}</b> <i>({roi_pct:+.1f}%)</i> · "
        f"<b>{record_str}</b>"
    )

    blocks: list[str] = []
    for c in settled_coupons:
        short_title = html.escape(_short_coupon_title(c.slot, c.title))
        if c.status == "WON":
            top = (
                f"✅ <b>{short_title}</b>\n"
                f"Oran <b>{c.effective_total_odds:.2f}</b> · "
                f"{_fmt_tl(c.stake_tl)} → <b>{_fmt_tl(c.payout_tl)}</b> "
                f"({_fmt_tl(c.net_profit_tl, signed=True)})"
            )
        elif c.status == "VOID":
            top = (
                f"⚪ <b>{short_title}</b>\n"
                f"İade · {_fmt_tl(c.stake_tl)} → <b>{_fmt_tl(c.payout_tl)}</b>"
            )
        else:
            top = (
                f"❌ <b>{short_title}</b>\n"
                f"Oran <b>{c.effective_total_odds:.2f}</b> · "
                f"<b>{_fmt_tl(c.net_profit_tl, signed=True)}</b>"
            )

        leg_chunks: list[str] = []
        for leg in c.legs:
            icon = "✅" if leg.status == "WON" else ("❌" if leg.status == "LOST" else "⚪")
            score_badge = f" <code>{html.escape(leg.ft_score)}</code>" if leg.ft_score else ""
            short_pick_raw = _short_pick_label(leg)
            if leg.ht_score and short_pick_raw.startswith(("İY", "2Y")):
                score_badge += f" <i>(İY {html.escape(leg.ht_score)})</i>"
            short_pick = html.escape(short_pick_raw)
            leg_chunks.append(
                f"{icon} {html.escape(leg.home_team)} – {html.escape(leg.away_team)}{score_badge}\n"
                f"<b>{short_pick}</b> · {leg.odds_iddaa:.2f}"
            )
        inner = top + "\n\n" + "\n\n".join(leg_chunks) if leg_chunks else top
        blocks.append(f"<blockquote>{inner}</blockquote>")

    return _chunk_blocks(header, blocks)


def _send_telegram_html(
    client: httpx.Client,
    *,
    bot_token: str,
    chat_id: str,
    text: str,
    with_site_button: bool = True,
) -> None:
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload: dict[str, Any] = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if with_site_button:
        payload["reply_markup"] = {
            "inline_keyboard": [
                [{"text": "Kuponları Sitede Aç ↗", "url": SITE_COUPONS_URL}]
            ]
        }
    resp = client.post(url, json=payload, timeout=20.0)
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:240]}")
    body = resp.json()
    if not body.get("ok"):
        raise RuntimeError(f"Telegram API ok=false: {str(body.get('description') or body)[:240]}")


def sync_telegram_notifications(
    archive_dir: Path,
    *,
    bot_token: str | None = None,
    chat_id: str | None = None,
    strict: bool = False,
    force_active: bool = False,
) -> dict[str, Any]:
    """Send unnotified settled-coupon and new-round alerts, then persist cursors atomically."""
    tok = (bot_token if bot_token is not None else os.environ.get("TELEGRAM_BOT_TOKEN", "")).strip()
    cid = (chat_id if chat_id is not None else os.environ.get("TELEGRAM_CHAT_ID", "")).strip()

    if not tok or not cid:
        msg = "TELEGRAM_BOT_TOKEN veya TELEGRAM_CHAT_ID ortam değişkeni tanımlı değil"
        if strict:
            raise RuntimeError(msg)
        return {"sent_messages": 0, "skipped": "missing_credentials"}

    state_path = archive_dir / "bankroll_state.json"
    if not state_path.exists():
        return {"sent_messages": 0, "skipped": "no_bankroll_state"}

    state = json.loads(state_path.read_text(encoding="utf-8"))
    active_coupons = [CouponRecord.model_validate(c) for c in state.get("active_coupons", [])]
    settled_coupons = [CouponRecord.model_validate(c) for c in state.get("settled_coupons", [])]

    last_opened = int(state.get("last_notified_round_opened", 0))
    notified_settled_ids: list[str] = list(state.get("notified_settled_coupon_ids", []))
    notified_set = set(notified_settled_ids)

    avail = float(state.get("available_balance_tl", 0.0))
    reserved = round(sum(c.stake_tl for c in active_coupons if c.status == "PENDING"), 2)
    equity = round(avail + reserved, 2)
    initial = float(state.get("initial_bankroll_tl", 5000.0))
    total_staked = float(state.get("total_staked_tl", 0.0))
    total_returned = float(state.get("total_returned_tl", 0.0))
    settled_staked = round(total_staked - reserved, 2)
    roi_pct = round(((total_returned - settled_staked) / settled_staked) * 100.0, 2) if settled_staked > 0 else 0.0
    realized_pnl = round(equity - initial, 2)
    current_round_id = int(state.get("current_round_id", 0))

    unnotified_settled = [c for c in reversed(settled_coupons) if c.coupon_id not in notified_set]
    need_new_round = bool(active_coupons) and (force_active or current_round_id > last_opened)

    if not unnotified_settled and not need_new_round:
        return {
            "sent_messages": 0,
            "notified_settled": 0,
            "notified_round": None,
            "skipped": "already_up_to_date",
        }

    sent_messages = 0
    notified_settled_now = 0
    notified_round_now: int | None = None
    state_dirty = False

    try:
        with httpx.Client(follow_redirects=True) as client:
            if unnotified_settled:
                msgs = format_settled_coupons_messages(
                    unnotified_settled,
                    total_equity_tl=equity,
                    available_balance_tl=avail,
                    realized_pnl_tl=realized_pnl,
                    roi_pct=roi_pct,
                    won_count=int(state.get("won_coupons_count", 0)),
                    lost_count=int(state.get("lost_coupons_count", 0)),
                    void_count=int(state.get("void_coupons_count", 0)),
                )
                for idx, text in enumerate(msgs):
                    _send_telegram_html(
                        client,
                        bot_token=tok,
                        chat_id=cid,
                        text=text,
                        with_site_button=(idx == len(msgs) - 1),
                    )
                    sent_messages += 1
                for c in unnotified_settled:
                    if c.coupon_id not in notified_set:
                        notified_settled_ids.append(c.coupon_id)
                        notified_set.add(c.coupon_id)
                state["notified_settled_coupon_ids"] = notified_settled_ids[-120:]
                notified_settled_now = len(unnotified_settled)
                state_dirty = True

            if need_new_round:
                msgs = format_new_round_messages(
                    active_coupons,
                    round_id=current_round_id,
                    total_equity_tl=equity,
                    available_balance_tl=avail,
                    reserved_tl=reserved,
                )
                for idx, text in enumerate(msgs):
                    _send_telegram_html(
                        client,
                        bot_token=tok,
                        chat_id=cid,
                        text=text,
                        with_site_button=(idx == len(msgs) - 1),
                    )
                    sent_messages += 1
                state["last_notified_round_opened"] = current_round_id
                notified_round_now = current_round_id
                state_dirty = True
    except Exception as exc:
        safe_err = str(exc).replace(tok, "***")
        if state_dirty:
            tmp = state_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(state_path)
        if strict:
            raise RuntimeError(f"Telegram bildirimi gönderilemedi: {safe_err}") from None
        return {
            "sent_messages": sent_messages,
            "notified_settled": notified_settled_now,
            "notified_round": notified_round_now,
            "error": safe_err,
        }

    if state_dirty:
        tmp = state_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(state_path)

    return {
        "sent_messages": sent_messages,
        "notified_settled": notified_settled_now,
        "notified_round": notified_round_now,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="iddaadayiz Telegram coupon & bankroll notifier")
    parser.add_argument("action", choices=["sync"], default="sync", nargs="?")
    parser.add_argument(
        "--force-active",
        action="store_true",
        help="Re-send the currently active coupon round even if already notified",
    )
    args = parser.parse_args()

    archive_dir = Path(__file__).resolve().parents[3] / "data" / "archive"
    try:
        result = sync_telegram_notifications(
            archive_dir,
            strict=True,
            force_active=args.force_active,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(f"TELEGRAM NOTIFY FAILED: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
