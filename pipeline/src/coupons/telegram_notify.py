"""Personal Telegram notification & assistant engine powered strictly by GitHub Secrets.

Reads TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID exclusively from environment variables
(never written to source code, repo, or frontend). Provides 6 zero-cost features:
1. Live in-place message editing (`editMessageText`) on the active round board as legs settle.
2. Silent auto-pin (`pinChatMessage`) of the active coupon round at the top of the chat.
3. Morning `08:30 TR` (`full` mode) Top 3 `MBS=1` single-bet opportunities card.
4. Pre-match adverse lineup / sharp odds drift (`>= 18%` & `+0.25`, closed pick, or `-8pp` model drop) alert.
5. Monday `08:30 TR` weekly bankroll & 5-strategy ROI scorecard.
6. Built-in `/` command menu (`setMyCommands`) & `getUpdates` responder for `/kasa`, `/kupon`,
   `/gununmaclari`, `/karne` (strictly restricted to `TELEGRAM_CHAT_ID`, coexisting gracefully
   with an optional Cloudflare Worker webhook on HTTP 409).
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

from src.coupons.builder import _match_favorite_profile
from src.markets.parser import classify_iddaa_market
from src.resolution.normalizer import fold_text
from src.verify.schemas import CouponLeg, CouponRecord, IddaaMarket, PublicSnapshot

SITE_COUPONS_URL = "https://swoory.github.io/iddaadayiz/#/kuponlar"
SITE_BULLETIN_URL = "https://swoory.github.io/iddaadayiz/#/"
PUBLIC_BOT_URL = "https://t.me/swoory_iddaadayiz_bot"
TR_TZ = timezone(timedelta(hours=3))
MAX_TG_MESSAGE_LEN = 3800
MAX_COPY_TEXT_LEN = 255

MBS1_SINGLE_KINDS = {
    "FT_1X2",
    "FT_DC",
    "FT_OU",
    "FT_BTTS",
    "HOME_OU",
    "AWAY_OU",
    "COMBO_1X2_OU",
}

SLOT_LABELS: dict[int, str] = {
    1: "Güvenli Çekirdek",
    2: "Dengeli Model",
    3: "Değer Fırsatı",
    4: "Gol ve Tempo",
    5: "Yüksek Güven 10+",
}

BOT_COMMANDS: list[dict[str, str]] = [
    {"command": "kasa", "description": "Güncel kasa, nakit ve ROI özeti"},
    {"command": "kupon", "description": "Aktif kupon turu ve canlı maç durumu"},
    {"command": "bulten", "description": "Canlı bülten filtreleri (Üst Ligler, Güven, Gol)"},
    {"command": "gununmaclari", "description": "Günün en sağlam MBS=1 tekli seçkisi"},
    {"command": "karne", "description": "Strateji bazlı haftalık kâr/zarar karnesi"},
]

FILTER_TITLES: dict[str, str] = {
    "mbs1": "MBS 1 Tekliler",
    "tier1": "Üst Ligler (Tier 1)",
    "conf": "Yüksek Güven",
    "goals": "2.5 Üst & KG Var",
}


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


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _short_coupon_title(slot: int, title: str) -> str:
    """Shorten coupon title for single-line mobile readability."""
    clean = re.sub(r"^Kupon\s+\d+\s*[·\-:]\s*", "", title.strip())
    clean = clean.replace(" (+EV)", "").replace("(+EV)", "")
    clean = clean.replace("Yüksek Oran Mantıklı Kombine", "Yüksek Güven 10+")
    clean = clean.replace("Yüksek Güven 10+ Oran", "Yüksek Güven 10+")
    clean = clean.strip() or title.strip()
    return f"{slot} · {clean}"


def _norm_dc(pick: str) -> str:
    s = pick.strip()
    s = re.sub(r"\s+ve\s+", "-", s, flags=re.IGNORECASE)
    return re.sub(r"\s+", "", s)


def _extract_line_str_raw(market_name: str, line: str | None) -> str:
    if line and line.strip():
        return line.strip().replace(",", ".")
    m = re.search(r"([+-]?\d+(?:[.,]\d+)?|\d+:\d+)", market_name)
    if m:
        return m.group(1).replace(",", ".")
    return ""


def _short_pick_label_raw(market_key: str, market_name: str, line: str | None, pick: str) -> str:
    """Convert verbose İddaa market name + pick into crisp Turkish shorthand (plain text, unescaped)."""
    dummy = IddaaMarket(
        market_id=0,
        market_type=0,
        market_subtype=0,
        market_key=market_key,
        name=market_name,
        line=line,
        outcomes=[],
    )
    spec = classify_iddaa_market(dummy)
    kind = spec.kind
    p = pick.strip()
    ln = _extract_line_str_raw(market_name, line)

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
        prefix = "Asya Hnd" if "asya" in fold_text(market_name) else "Hnd"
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

    return f"{market_name}: {p}"


def _short_pick_label(leg: CouponLeg) -> str:
    return _short_pick_label_raw(leg.market_key, leg.market_name, leg.line, leg.pick)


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
    """Build clean, card-styled HTML Telegram messages for a round (supports live leg updates!)."""
    total_potential = sum(c.potential_payout_tl for c in active_coupons)
    total_stake = sum(c.stake_tl for c in active_coupons)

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

    stake_display = reserved_tl if reserved_tl > 0 else total_stake
    header = (
        f"<b>iddaadayiz · Tur #{round_id}</b>{date_badge}\n"
        f"Kasa <b>{_fmt_tl(total_equity_tl)}</b> · "
        f"Kupon <b>{_fmt_tl(stake_display)}</b> · "
        f"Olası <b>{_fmt_tl(total_potential)}</b>"
    )

    blocks: list[str] = []
    for c in sorted(active_coupons, key=lambda x: x.slot):
        short_title = html.escape(_short_coupon_title(c.slot, c.title))
        if c.status == "WON":
            title_line = f"✅ <b>{short_title}</b>"
            sub_line = (
                f"Oran <b>{c.effective_total_odds:.2f}</b> · "
                f"{_fmt_tl(c.stake_tl)} → <b>{_fmt_tl(c.payout_tl)}</b> "
                f"({_fmt_tl(c.net_profit_tl, signed=True)})"
            )
        elif c.status == "VOID":
            title_line = f"⚪ <b>{short_title}</b>"
            sub_line = f"İade · {_fmt_tl(c.stake_tl)} → <b>{_fmt_tl(c.payout_tl)}</b>"
        elif c.status == "LOST" or any(l.status == "LOST" for l in c.legs):
            title_line = f"❌ <b>{short_title}</b>"
            sub_line = (
                f"Oran <b>{c.effective_total_odds:.2f}</b> · "
                f"{_fmt_tl(c.stake_tl)} → <b>{_fmt_tl(-c.stake_tl, signed=True)}</b>"
            )
        else:
            title_line = f"<b>{short_title}</b>"
            sub_line = (
                f"Oran <b>{c.effective_total_odds:.2f}</b> · "
                f"{_fmt_tl(c.stake_tl)} → <b>{_fmt_tl(c.potential_payout_tl)}</b>"
            )

        top = f"{title_line}\n{sub_line}"
        leg_chunks: list[str] = []
        for leg in c.legs:
            home = html.escape(leg.home_team)
            away = html.escape(leg.away_team)
            short_pick_raw = _short_pick_label(leg)
            short_pick = html.escape(short_pick_raw)

            if leg.status == "PENDING":
                ko = _fmt_tr_time(leg.kickoff_utc) if single_day else _fmt_tr_short(leg.kickoff_utc)
                leg_chunks.append(
                    f"<code>{ko}</code>  {home} – {away}\n"
                    f"<b>{short_pick}</b> · {leg.odds_iddaa:.2f} <i>(%{leg.p_model * 100:.0f})</i>"
                )
            else:
                icon = "✅" if leg.status == "WON" else ("❌" if leg.status == "LOST" else "⚪")
                score_badge = f" <code>{html.escape(leg.ft_score)}</code>" if leg.ft_score else ""
                if leg.ht_score and short_pick_raw.startswith(("İY", "2Y")):
                    score_badge += f" <i>(İY {html.escape(leg.ht_score)})</i>"
                leg_chunks.append(
                    f"{icon} {home} – {away}{score_badge}\n"
                    f"<b>{short_pick}</b> · {leg.odds_iddaa:.2f}"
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


# ── Feature 3: Morning MBS=1 Top 3 Singles ────────────────────────────────────────────────


def select_top_mbs1_singles(
    snapshot: PublicSnapshot,
    *,
    now_utc: datetime,
    max_items: int = 3,
) -> list[dict[str, Any]]:
    """Select up to `max_items` strongest MBS=1 single-bet opportunities in the next 28 hours."""
    min_ko = now_utc + timedelta(minutes=10)
    max_ko = now_utc + timedelta(hours=28)
    best_by_match: dict[str, tuple[float, dict[str, Any]]] = {}

    for m in snapshot.matches:
        if m.status not in ("READY", "PARTIAL"):
            continue
        if not (min_ko < m.kickoff_utc <= max_ko):
            continue

        fav_side, heavy_fav_side, strong_fav, o1, o2, p1, p2 = _match_favorite_profile(m)

        for mk in m.markets:
            if mk.status != "PREDICTED" or mk.confidence_score is None:
                continue
            if mk.mbc != 1 or mk.divergence_note is not None:
                continue

            dummy = IddaaMarket(
                market_id=0,
                market_type=0,
                market_subtype=0,
                market_key=mk.market_key,
                name=mk.market_name,
                line=mk.line,
                outcomes=[],
            )
            spec = classify_iddaa_market(dummy)
            if spec.kind not in MBS1_SINGLE_KINDS:
                continue

            tradable = [
                o
                for o in mk.outcomes
                if o.is_tradable and o.odds_iddaa is not None and o.odds_iddaa > 1.0 and o.p_model is not None
            ]
            if len(tradable) < 2:
                continue
            raw_sum = sum(1.0 / float(o.odds_iddaa) for o in tradable)
            p_sum_tr = sum(float(o.p_model) for o in tradable)
            if raw_sum > 1.195 or raw_sum <= 0 or p_sum_tr <= 0.15:
                continue

            for o in tradable:
                if o.name != mk.primary_pick:
                    continue
                odd = float(o.odds_iddaa)
                p = float(o.p_model)
                if not (1.32 <= odd <= 2.25) or p < 0.57:
                    continue

                ev = (p * odd) - 1.0
                p_mkt = ((1.0 / odd) / raw_sum) * p_sum_tr
                devig_edge = p - p_mkt
                if ev < -0.075 or devig_edge < -0.035:
                    continue

                fn_pick = fold_text(o.name)
                is_under = "alt" in fn_pick
                if spec.kind == "FT_OU" and is_under and spec.line_float is not None and spec.line_float >= 3.5:
                    continue
                if (heavy_fav_side is not None or strong_fav) and is_under:
                    continue
                if spec.kind == "HOME_OU" and (
                    is_under or fav_side == "2" or p1 < p2 - 0.02 or (o1 is not None and o1 > 2.35)
                ):
                    continue
                if spec.kind == "AWAY_OU" and (
                    is_under or fav_side == "1" or p2 < p1 - 0.02 or (o2 is not None and o2 > 2.35)
                ):
                    continue
                if strong_fav and spec.kind == "FT_BTTS" and "var" in fn_pick:
                    continue

                score = (
                    p * 1.20
                    + min(0.10, devig_edge) * 1.50
                    + (int(mk.confidence_score) / 100.0) * 0.40
                    + (0.05 if m.tier == 1 else 0.0)
                )

                # Build short verified stat note from Elo + Last-5 goals
                stat_parts: list[str] = []
                if m.home_power and m.away_power:
                    stat_parts.append(
                        f"Elo {m.home_power.elo_overall:.0f}–{m.away_power.elo_overall:.0f}"
                    )
                if (
                    m.home_last5_all
                    and m.away_last5_all
                    and m.home_last5_all.avg_goals_for is not None
                    and m.away_last5_all.avg_goals_for is not None
                ):
                    stat_parts.append(
                        f"Son 5 gol {m.home_last5_all.avg_goals_for:.1f}–{m.away_last5_all.avg_goals_for:.1f}"
                    )

                item = {
                    "match_id": m.id,
                    "kickoff_utc": m.kickoff_utc,
                    "league_name": m.league_name,
                    "home_team": m.home_team,
                    "away_team": m.away_team,
                    "short_pick": _short_pick_label_raw(mk.market_key, mk.market_name, mk.line, o.name),
                    "odds_iddaa": round(odd, 2),
                    "p_model": round(p, 4),
                    "confidence_score": int(mk.confidence_score),
                    "stat_note": " · ".join(stat_parts),
                }
                prev = best_by_match.get(m.id)
                if prev is None or score > prev[0]:
                    best_by_match[m.id] = (score, item)

    ranked = sorted(best_by_match.values(), key=lambda x: x[0], reverse=True)
    return [item for _, item in ranked[:max_items]]


def format_daily_mbs1_singles_message(picks: list[dict[str, Any]], *, tr_date_str: str) -> str:
    """Format the morning Top 3 MBS=1 singles card."""
    return format_filtered_bulletin_message(picks, filter_key="mbs1", tr_date_str=tr_date_str)


def _truncate_copy_text(text: str) -> str:
    s = text.strip()
    if len(s) <= MAX_COPY_TEXT_LEN:
        return s
    return s[: MAX_COPY_TEXT_LEN - 1].rstrip() + "…"


def _build_coupon_copy_text(c: CouponRecord) -> str:
    """Build a crisp clipboard summary strictly <= 255 chars (progressive compact tiers for 6-8 leg K5)."""
    slot_name = SLOT_LABELS.get(c.slot, f"Kupon {c.slot}")
    stake_s = _fmt_tl(c.stake_tl)

    # Tier 1: Full format (ideal for 2-4 legs)
    lines1 = [f"K{c.slot} {slot_name} (Oran {c.effective_total_odds:.2f} | {stake_s})"]
    for leg in c.legs:
        lines1.append(f"• {_fmt_tr_time(leg.kickoff_utc)} {leg.home_team}-{leg.away_team}: {_short_pick_label(leg)} ({leg.odds_iddaa:.2f})")
    t1 = "\n".join(lines1)
    if len(t1) <= MAX_COPY_TEXT_LEN:
        return t1

    # Tier 2: Medium format (fits 5-6 legs)
    lines2 = [f"K{c.slot} {slot_name} ({c.effective_total_odds:.2f} | {stake_s})"]
    for leg in c.legs:
        h = leg.home_team[:12].strip()
        a = leg.away_team[:12].strip()
        lines2.append(f"{_fmt_tr_time(leg.kickoff_utc)} {h}-{a} {_short_pick_label(leg)} {leg.odds_iddaa:.2f}")
    t2 = "\n".join(lines2)
    if len(t2) <= MAX_COPY_TEXT_LEN:
        return t2

    # Tier 3: Ultra-compact format (fits all 7-8 legs cleanly <= 255 chars without cutting final legs)
    lines3 = [f"K{c.slot} ({c.effective_total_odds:.2f}|{stake_s})"]
    for leg in c.legs:
        h = leg.home_team[:9].strip()
        a = leg.away_team[:9].strip()
        lines3.append(f"{h}-{a} {_short_pick_label(leg)} {leg.odds_iddaa:.2f}")
    return _truncate_copy_text("\n".join(lines3))


def _coupon_reply_markup(coupons: list[CouponRecord], *, for_channel: bool = False) -> dict[str, Any]:
    """Inline keyboard with 1-tap K1..K5 copy_text buttons + live bulletin filter launchers + site link.

    For public channel posts (`for_channel=True`), filter buttons use bot deep-link URLs
    instead of `callback_data` so subscribers open filters in private DM without posting into the channel.
    """
    rows: list[list[dict[str, Any]]] = []
    copy_btns = [
        {
            "text": f"📋 K{c.slot} Kopyala",
            "copy_text": {"text": _build_coupon_copy_text(c)},
        }
        for c in sorted(coupons, key=lambda x: x.slot)
    ]
    for i in range(0, len(copy_btns), 3):
        rows.append(copy_btns[i : i + 3])

    if for_channel:
        rows.append(
            [
                {"text": "🏆 Üst Ligler", "url": f"{PUBLIC_BOT_URL}?start=bf_tier1"},
                {"text": "🔥 Yüksek Güven", "url": f"{PUBLIC_BOT_URL}?start=bf_conf"},
                {"text": "⚽ 2.5 Üst / KG", "url": f"{PUBLIC_BOT_URL}?start=bf_goals"},
            ]
        )
    else:
        rows.append(
            [
                {"text": "🏆 Üst Ligler", "callback_data": "bf_new:tier1"},
                {"text": "🔥 Yüksek Güven", "callback_data": "bf_new:conf"},
                {"text": "⚽ 2.5 Üst / KG", "callback_data": "bf_new:goals"},
            ]
        )
    rows.append([{"text": "Kuponları Sitede Aç", "url": SITE_COUPONS_URL}])
    return {"inline_keyboard": rows}


def select_filtered_bulletin_picks(
    snapshot: PublicSnapshot,
    *,
    filter_key: str,
    now_utc: datetime,
    max_items: int | None = None,
) -> list[dict[str, Any]]:
    """Select top pre-match verified picks for one of 4 live filters: mbs1, tier1, conf (top 10), goals."""
    fk = filter_key if filter_key in FILTER_TITLES else "tier1"
    limit = max_items if max_items is not None else (10 if fk == "conf" else 5)
    if fk == "mbs1":
        picks = select_top_mbs1_singles(snapshot, now_utc=now_utc, max_items=limit)
        if picks:
            return picks
        # Expand window to 48h if no MBS=1 matches in next 28h
        min_ko = now_utc + timedelta(minutes=10)
        max_ko = now_utc + timedelta(hours=48)
    else:
        min_ko = now_utc + timedelta(minutes=10)
        max_ko = now_utc + timedelta(hours=48)

    def _collect(horizon_end: datetime) -> list[dict[str, Any]]:
        best_by_match: dict[str, tuple[float, dict[str, Any]]] = {}
        for m in snapshot.matches:
            if m.status not in ("READY", "PARTIAL"):
                continue
            if not (min_ko < m.kickoff_utc <= horizon_end):
                continue
            if fk == "tier1" and m.tier != 1:
                continue

            fav_side, heavy_fav_side, strong_fav, o1, o2, p1, p2 = _match_favorite_profile(m)

            for mk in m.markets:
                if mk.status != "PREDICTED" or mk.confidence_score is None:
                    continue
                if mk.divergence_note is not None:
                    continue
                if fk == "mbs1" and mk.mbc != 1:
                    continue

                dummy = IddaaMarket(
                    market_id=0,
                    market_type=0,
                    market_subtype=0,
                    market_key=mk.market_key,
                    name=mk.market_name,
                    line=mk.line,
                    outcomes=[],
                )
                spec = classify_iddaa_market(dummy)

                if fk == "mbs1" and spec.kind not in MBS1_SINGLE_KINDS:
                    continue
                if fk == "tier1" and spec.kind not in MBS1_SINGLE_KINDS:
                    continue
                if fk == "conf" and spec.kind not in ("FT_1X2", "FT_DC", "FT_OU", "FT_BTTS"):
                    continue
                if fk == "goals" and spec.kind not in ("FT_OU", "FT_BTTS", "COMBO_OU_BTTS"):
                    continue

                tradable = [
                    o
                    for o in mk.outcomes
                    if o.is_tradable and o.odds_iddaa is not None and o.odds_iddaa > 1.0 and o.p_model is not None
                ]
                if len(tradable) < 2:
                    continue
                raw_sum = sum(1.0 / float(o.odds_iddaa) for o in tradable)
                p_sum_tr = sum(float(o.p_model) for o in tradable)
                if raw_sum <= 0 or p_sum_tr <= 0.15:
                    continue

                for o in tradable:
                    if o.name != mk.primary_pick:
                        continue
                    odd = float(o.odds_iddaa)
                    p = float(o.p_model)
                    ev = (p * odd) - 1.0
                    p_mkt = ((1.0 / odd) / raw_sum) * p_sum_tr
                    devig_edge = p - p_mkt
                    fn_pick = fold_text(o.name)
                    is_under = "alt" in fn_pick

                    if fk == "goals":
                        if is_under or "yok" in fn_pick:
                            continue
                        if spec.kind == "FT_OU" and (spec.line_float is None or abs(spec.line_float - 2.5) > 1e-6):
                            continue
                        if not (1.32 <= odd <= 2.35) or p < 0.54 or ev < -0.095:
                            continue
                    elif fk == "conf":
                        if not (1.18 <= odd <= 2.35) or p < 0.54 or devig_edge < -0.06 or ev < -0.16:
                            continue
                    elif fk == "tier1":
                        if not (1.28 <= odd <= 2.45) or p < 0.50 or ev < -0.105:
                            continue
                    else:  # mbs1 fallback 48h
                        if not (1.30 <= odd <= 2.30) or p < 0.56 or ev < -0.085:
                            continue

                    # Shared anti-trap rules
                    if spec.kind == "FT_OU" and is_under and spec.line_float is not None and spec.line_float >= 3.5:
                        continue
                    if (heavy_fav_side is not None or strong_fav) and is_under:
                        continue
                    if spec.kind == "HOME_OU" and (
                        is_under or fav_side == "2" or p1 < p2 - 0.02 or (o1 is not None and o1 > 2.35)
                    ):
                        continue
                    if spec.kind == "AWAY_OU" and (
                        is_under or fav_side == "1" or p2 < p1 - 0.02 or (o2 is not None and o2 > 2.35)
                    ):
                        continue
                    if strong_fav and spec.kind in ("FT_BTTS", "COMBO_OU_BTTS") and "var" in fn_pick:
                        continue

                    if fk == "conf":
                        score = int(mk.confidence_score) * 2.0 + p * 100.0
                    elif fk == "goals":
                        score = p * 1.25 + min(0.10, devig_edge) * 1.40 + (0.04 if m.tier == 1 else 0.0)
                    else:
                        score = (
                            (int(mk.confidence_score) / 100.0) * 0.60
                            + p * 1.15
                            + min(0.10, devig_edge) * 1.40
                            + (0.04 if m.tier == 1 else 0.0)
                        )

                    stat_parts: list[str] = []
                    if m.home_power and m.away_power:
                        stat_parts.append(f"Elo {m.home_power.elo_overall:.0f}–{m.away_power.elo_overall:.0f}")
                    if (
                        m.home_last5_all
                        and m.away_last5_all
                        and m.home_last5_all.avg_goals_for is not None
                        and m.away_last5_all.avg_goals_for is not None
                    ):
                        stat_parts.append(
                            f"Son 5 gol {m.home_last5_all.avg_goals_for:.1f}–{m.away_last5_all.avg_goals_for:.1f}"
                        )

                    item = {
                        "match_id": m.id,
                        "kickoff_utc": m.kickoff_utc,
                        "league_name": m.league_name,
                        "home_team": m.home_team,
                        "away_team": m.away_team,
                        "short_pick": _short_pick_label_raw(mk.market_key, mk.market_name, mk.line, o.name),
                        "odds_iddaa": round(odd, 2),
                        "p_model": round(p, 4),
                        "confidence_score": int(mk.confidence_score),
                        "stat_note": " · ".join(stat_parts),
                    }
                    prev = best_by_match.get(m.id)
                    if prev is None or score > prev[0]:
                        best_by_match[m.id] = (score, item)

        ranked = sorted(best_by_match.values(), key=lambda x: x[0], reverse=True)
        return [item for _, item in ranked[:limit]]

    res = _collect(max_ko)
    if len(res) < limit:
        res = _collect(now_utc + timedelta(hours=72))
    return res


def _build_bulletin_copy_text(picks: list[dict[str, Any]], *, filter_key: str) -> str:
    title = FILTER_TITLES.get(filter_key, "Bülten")
    lines = [f"iddaadayiz · {title}"]
    for p in picks:
        ko = _fmt_tr_time(p["kickoff_utc"])
        lines.append(f"• {ko} {p['home_team']}-{p['away_team']}: {p['short_pick']} ({p['odds_iddaa']:.2f})")
    return _truncate_copy_text("\n".join(lines))


def _bulletin_reply_markup(
    picks: list[dict[str, Any]],
    *,
    active_filter: str,
    for_channel: bool = False,
) -> dict[str, Any]:
    def _lbl(key: str, text: str) -> str:
        return f"• {text}" if key == active_filter else text

    def _fbtn(key: str, text: str) -> dict[str, Any]:
        if for_channel:
            return {"text": _lbl(key, text), "url": f"{PUBLIC_BOT_URL}?start=bf_{key}"}
        return {"text": _lbl(key, text), "callback_data": f"bf_edit:{key}"}

    rows: list[list[dict[str, Any]]] = [
        [_fbtn("mbs1", "🎯 MBS 1"), _fbtn("tier1", "🏆 Üst Ligler")],
        [_fbtn("conf", "🔥 Yüksek Güven"), _fbtn("goals", "⚽ 2.5 Üst / KG")],
    ]
    bottom_row: list[dict[str, Any]] = []
    if picks:
        bottom_row.append(
            {
                "text": "📋 Listeyi Kopyala",
                "copy_text": {"text": _build_bulletin_copy_text(picks, filter_key=active_filter)},
            }
        )
    bottom_row.append({"text": "Bülteni Sitede Aç", "url": SITE_BULLETIN_URL})
    rows.append(bottom_row)
    return {"inline_keyboard": rows}


def format_filtered_bulletin_message(
    picks: list[dict[str, Any]],
    *,
    filter_key: str,
    tr_date_str: str,
) -> str:
    """Format an interactive live bulletin filter card (mbs1, tier1, conf, goals)."""
    title = FILTER_TITLES.get(filter_key, "Bülten Seçkisi")
    if not picks:
        return (
            f"<b>iddaadayiz · {html.escape(title)}</b> · {html.escape(tr_date_str)}\n\n"
            "<i>Bu filtreye uyan yaklaşan maç bulunmuyor. Diğer filtreleri deneyebilirsin.</i>"
        )

    sub = (
        f"Tek maç oynanabilen en yüksek değerli {len(picks)} seçim"
        if filter_key == "mbs1"
        else f"Filtrelenen en güçlü {len(picks)} maç"
    )
    header = f"<b>iddaadayiz · {html.escape(title)}</b> · {html.escape(tr_date_str)}\n{sub}"
    blocks: list[str] = []
    for idx, p in enumerate(picks, start=1):
        ko = _fmt_tr_short(p["kickoff_utc"])
        home = html.escape(p["home_team"])
        away = html.escape(p["away_team"])
        lg = html.escape(p["league_name"])
        sp = html.escape(p["short_pick"])
        conf_txt = f" · Güven <b>{p['confidence_score']}</b>" if filter_key == "conf" else ""
        lines = [
            f"<b>{idx} · {home} – {away}</b>  <code>{ko}</code>",
            f"<b>{sp}</b> · {p['odds_iddaa']:.2f} · Model <b>%{p['p_model'] * 100:.0f}</b>{conf_txt}",
        ]
        note = p.get("stat_note")
        if note:
            lines.append(f"<i>{lg} · {html.escape(note)}</i>")
        else:
            lines.append(f"<i>{lg}</i>")
        blocks.append("<blockquote>" + "\n".join(lines) + "</blockquote>")
    return header + "\n\n" + "\n\n".join(blocks)


# ── Feature 4: Pre-Match Adverse Lineup / Odds Shift Alert ────────────────────────────────


def detect_adverse_coupon_shifts(
    active_coupons: list[CouponRecord],
    snapshot: PublicSnapshot,
    *,
    now_utc: datetime,
    already_notified_keys: set[str],
) -> list[dict[str, Any]]:
    """Detect sharp pre-match adverse odds drift, closed market, or >=8pp model drop on open legs."""
    by_id = {m.id: m for m in snapshot.matches}
    shifts: list[dict[str, Any]] = []

    for c in active_coupons:
        if c.status != "PENDING":
            continue
        for leg in c.legs:
            if leg.status != "PENDING":
                continue
            m = by_id.get(leg.match_id)
            if m is None or m.kickoff_utc <= now_utc:
                continue

            key = f"{c.coupon_id}:{leg.match_id}:{leg.market_key}:{leg.pick}"
            if key in already_notified_keys:
                continue

            mk = next(
                (x for x in m.markets if x.market_key == leg.market_key and x.line == leg.line),
                None,
            )
            outcome = (
                next((o for o in mk.outcomes if o.name == leg.pick), None)
                if mk is not None
                else None
            )

            reason: str | None = None
            if mk is None or outcome is None or not outcome.is_tradable or outcome.odds_iddaa is None:
                reason = f"Seçim İddaa'da kapatıldı (eski oran {leg.odds_iddaa:.2f})"
            else:
                cur_odd = float(outcome.odds_iddaa)
                if cur_odd >= leg.odds_iddaa * 1.18 and (cur_odd - leg.odds_iddaa) >= 0.25:
                    pct = ((cur_odd / leg.odds_iddaa) - 1.0) * 100.0
                    reason = f"Oran aleyhte sert yükseldi: {leg.odds_iddaa:.2f} → {cur_odd:.2f} (+%{pct:.0f})"
                elif outcome.p_model is not None and (leg.p_model - float(outcome.p_model)) >= 0.08:
                    reason = (
                        f"Kadro/bağlam sonrası model olasılığı düştü: "
                        f"%{leg.p_model * 100:.0f} → %{float(outcome.p_model) * 100:.0f}"
                    )

            if reason:
                shifts.append(
                    {
                        "key": key,
                        "coupon_id": c.coupon_id,
                        "coupon_title": _short_coupon_title(c.slot, c.title),
                        "home_team": leg.home_team,
                        "away_team": leg.away_team,
                        "kickoff_utc": leg.kickoff_utc,
                        "short_pick": _short_pick_label(leg),
                        "reason": reason,
                    }
                )
    return shifts


def format_adverse_shifts_message(shifts: list[dict[str, Any]]) -> str:
    """Format concise pre-match warning for adverse odds/lineup shifts on open coupon legs."""
    header = "⚠️ <b>Maç Önü Kritik Değişim Uyarısı</b>"
    blocks: list[str] = []
    for s in shifts:
        ko = _fmt_tr_time(s["kickoff_utc"])
        blocks.append(
            "<blockquote>"
            f"<b>{html.escape(s['coupon_title'])}</b> · <code>{ko}</code>\n"
            f"{html.escape(s['home_team'])} – {html.escape(s['away_team'])}\n"
            f"<b>{html.escape(s['short_pick'])}</b>\n"
            f"<i>{html.escape(s['reason'])}</i>"
            "</blockquote>"
        )
    return header + "\n\n" + "\n\n".join(blocks)


# ── Feature 5: Weekly Bankroll & 5-Strategy Profit/ROI Scorecard ──────────────────────────


def build_strategy_scorecard(
    archive_dir: Path,
    state: dict[str, Any],
    *,
    now_utc: datetime,
) -> dict[str, Any]:
    """Aggregate all settled coupons across JSONL archive + state into per-strategy ROI stats."""
    by_cid: dict[str, CouponRecord] = {}
    if archive_dir.exists():
        for path in sorted(archive_dir.glob("coupons_*.jsonl")):
            for line in path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    c = CouponRecord.model_validate_json(line)
                    by_cid[c.coupon_id] = c
                except Exception:
                    continue
    for raw in state.get("settled_coupons", []):
        try:
            c = CouponRecord.model_validate(raw)
            by_cid[c.coupon_id] = c
        except Exception:
            continue

    settled_all = list(by_cid.values())
    week_cutoff = now_utc - timedelta(days=7)
    week_coupons = [
        c for c in settled_all if c.settled_at_utc is not None and c.settled_at_utc >= week_cutoff
    ]

    by_slot: dict[int, dict[str, Any]] = {}
    for slot in range(1, 6):
        sc = [c for c in settled_all if c.slot == slot]
        staked = round(sum(c.stake_tl for c in sc), 2)
        returned = round(sum(c.payout_tl for c in sc), 2)
        net = round(returned - staked, 2)
        roi = round((net / staked) * 100.0, 1) if staked > 0 else 0.0
        by_slot[slot] = {
            "slot": slot,
            "name": SLOT_LABELS.get(slot, f"Kupon {slot}"),
            "played": len(sc),
            "won": sum(1 for c in sc if c.status == "WON"),
            "lost": sum(1 for c in sc if c.status == "LOST"),
            "staked_tl": staked,
            "returned_tl": returned,
            "net_tl": net,
            "roi_pct": roi,
        }

    avail = float(state.get("available_balance_tl", 0.0))
    active = [CouponRecord.model_validate(c) for c in state.get("active_coupons", [])]
    reserved = round(sum(c.stake_tl for c in active if c.status == "PENDING"), 2)
    equity = round(avail + reserved, 2)
    initial = float(state.get("initial_bankroll_tl", 5000.0))
    total_staked = float(state.get("total_staked_tl", 0.0))
    total_returned = float(state.get("total_returned_tl", 0.0))
    settled_staked = round(total_staked - reserved, 2)
    overall_roi = round(((total_returned - settled_staked) / settled_staked) * 100.0, 1) if settled_staked > 0 else 0.0

    w_staked = round(sum(c.stake_tl for c in week_coupons), 2)
    w_returned = round(sum(c.payout_tl for c in week_coupons), 2)

    return {
        "initial_tl": initial,
        "equity_tl": equity,
        "available_tl": avail,
        "reserved_tl": reserved,
        "overall_net_tl": round(equity - initial, 2),
        "overall_roi_pct": overall_roi,
        "won_total": int(state.get("won_coupons_count", 0)),
        "lost_total": int(state.get("lost_coupons_count", 0)),
        "void_total": int(state.get("void_coupons_count", 0)),
        "week_played": len(week_coupons),
        "week_won": sum(1 for c in week_coupons if c.status == "WON"),
        "week_net_tl": round(w_returned - w_staked, 2),
        "slots": [by_slot[i] for i in range(1, 6)],
    }


def format_weekly_scorecard_message(scorecard: dict[str, Any], *, title: str = "Haftalık Kasa & Strateji Karnesi") -> str:
    """Format the bankroll & per-strategy ROI scorecard."""
    header = (
        f"<b>iddaadayiz · {html.escape(title)}</b>\n"
        f"Kasa <b>{_fmt_tl(scorecard['initial_tl'])} → {_fmt_tl(scorecard['equity_tl'])}</b>\n"
        f"Genel Net <b>{_fmt_tl(scorecard['overall_net_tl'], signed=True)}</b> "
        f"<i>({scorecard['overall_roi_pct']:+.1f}%)</i> · "
        f"<b>{scorecard['won_total']}G {scorecard['lost_total']}M</b>"
    )
    if scorecard["week_played"] > 0:
        header += (
            f"\nSon 7 Gün: <b>{scorecard['week_won']}/{scorecard['week_played']}</b> kupon · "
            f"<b>{_fmt_tl(scorecard['week_net_tl'], signed=True)}</b>"
        )

    lines = ["<b>Strateji Performansı</b>"]
    played_slots = [s for s in scorecard["slots"] if s["played"] > 0]
    if not played_slots:
        lines.append("<i>Henüz sonuçlanan kupon bulunmuyor.</i>")
    else:
        for s in played_slots:
            badge = "✅" if s["net_tl"] > 0 else ("⚪" if abs(s["net_tl"]) < 1e-6 else "❌")
            lines.append(
                f"{badge} <b>{s['slot']} · {html.escape(s['name'])}</b>\n"
                f"   {s['won']}/{s['played']} tuttu · <b>{_fmt_tl(s['net_tl'], signed=True)}</b> <i>({s['roi_pct']:+.1f}%)</i>"
            )
    return header + "\n\n<blockquote>" + "\n".join(lines) + "</blockquote>"


def format_bankroll_summary_message(state: dict[str, Any]) -> str:
    """Compact `/kasa` response."""
    active = [CouponRecord.model_validate(c) for c in state.get("active_coupons", [])]
    avail = float(state.get("available_balance_tl", 0.0))
    reserved = round(sum(c.stake_tl for c in active if c.status == "PENDING"), 2)
    equity = round(avail + reserved, 2)
    initial = float(state.get("initial_bankroll_tl", 5000.0))
    total_staked = float(state.get("total_staked_tl", 0.0))
    total_returned = float(state.get("total_returned_tl", 0.0))
    settled_staked = round(total_staked - reserved, 2)
    roi_pct = round(((total_returned - settled_staked) / settled_staked) * 100.0, 1) if settled_staked > 0 else 0.0
    net_tl = round(equity - initial, 2)
    won = int(state.get("won_coupons_count", 0))
    lost = int(state.get("lost_coupons_count", 0))
    void = int(state.get("void_coupons_count", 0))
    rec = f"{won}G {lost}M" + (f" {void}İ" if void > 0 else "")
    pot = round(sum(c.potential_payout_tl for c in active if c.status == "PENDING"), 2)

    return (
        f"<b>iddaadayiz · Kasa Özeti</b>\n\n"
        f"<blockquote>Toplam Kasa: <b>{_fmt_tl(equity)}</b>\n"
        f"Nakit: <b>{_fmt_tl(avail)}</b> · Oyunda: <b>{_fmt_tl(reserved)}</b>\n"
        f"Net Kâr/Zarar: <b>{_fmt_tl(net_tl, signed=True)}</b> <i>({roi_pct:+.1f}%)</i>\n"
        f"Skor: <b>{rec}</b> · Aktif Tur: <b>#{int(state.get('current_round_id', 0))}</b> ({len(active)} kupon)\n"
        f"Açık Olası Dönüş: <b>{_fmt_tl(pot)}</b></blockquote>"
    )


# ── Telegram Bot API Transport Helpers ────────────────────────────────────────────────────


def _site_reply_markup() -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [
                {"text": "🏆 Üst Ligler", "callback_data": "bf_new:tier1"},
                {"text": "🔥 Yüksek Güven", "callback_data": "bf_new:conf"},
                {"text": "⚽ 2.5 Üst / KG", "callback_data": "bf_new:goals"},
            ],
            [{"text": "Kuponları Sitede Aç", "url": SITE_COUPONS_URL}],
        ]
    }


def _strip_copy_text_buttons(markup: dict[str, Any]) -> dict[str, Any]:
    new_rows: list[list[dict[str, Any]]] = []
    for row in markup.get("inline_keyboard", []):
        kept = [btn for btn in row if "copy_text" not in btn]
        if kept:
            new_rows.append(kept)
    return {"inline_keyboard": new_rows}


def _send_telegram_html(
    client: httpx.Client,
    *,
    bot_token: str,
    chat_id: str,
    text: str,
    with_site_button: bool = True,
    reply_markup: dict[str, Any] | None = None,
) -> int | None:
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload: dict[str, Any] = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    elif with_site_button:
        payload["reply_markup"] = _site_reply_markup()
    resp = client.post(url, json=payload, timeout=20.0)
    if resp.status_code == 400 and "copy_text" in resp.text.lower() and "reply_markup" in payload:
        payload["reply_markup"] = _strip_copy_text_buttons(payload["reply_markup"])
        resp = client.post(url, json=payload, timeout=20.0)
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:240]}")
    body = resp.json()
    if not body.get("ok"):
        raise RuntimeError(f"Telegram API ok=false: {str(body.get('description') or body)[:240]}")
    res = body.get("result")
    if isinstance(res, dict) and res.get("message_id") is not None:
        return int(res["message_id"])
    return None


def _edit_telegram_html(
    client: httpx.Client,
    *,
    bot_token: str,
    chat_id: str,
    message_id: int,
    text: str,
    with_site_button: bool = True,
    reply_markup: dict[str, Any] | None = None,
) -> bool:
    url = f"https://api.telegram.org/bot{bot_token}/editMessageText"
    payload: dict[str, Any] = {
        "chat_id": chat_id,
        "message_id": message_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    elif with_site_button:
        payload["reply_markup"] = _site_reply_markup()
    resp = client.post(url, json=payload, timeout=20.0)
    if resp.status_code == 400 and "copy_text" in resp.text.lower() and "reply_markup" in payload:
        payload["reply_markup"] = _strip_copy_text_buttons(payload["reply_markup"])
        resp = client.post(url, json=payload, timeout=20.0)
    if resp.status_code == 200:
        body = resp.json()
        return bool(body.get("ok"))
    low = resp.text.lower()
    if resp.status_code == 400 and (
        "message is not modified" in low
        or "message to edit not found" in low
        or "message can't be edited" in low
    ):
        return False
    raise RuntimeError(f"editMessageText HTTP {resp.status_code}: {resp.text[:240]}")


def _pin_telegram_message(
    client: httpx.Client,
    *,
    bot_token: str,
    chat_id: str,
    message_id: int,
) -> bool:
    url = f"https://api.telegram.org/bot{bot_token}/pinChatMessage"
    try:
        resp = client.post(
            url,
            json={"chat_id": chat_id, "message_id": message_id, "disable_notification": True},
            timeout=15.0,
        )
        return resp.status_code == 200 and bool(resp.json().get("ok"))
    except Exception:
        return False


def _register_bot_commands(client: httpx.Client, *, bot_token: str) -> bool:
    url = f"https://api.telegram.org/bot{bot_token}/setMyCommands"
    try:
        resp = client.post(url, json={"commands": BOT_COMMANDS}, timeout=15.0)
        return resp.status_code == 200 and bool(resp.json().get("ok"))
    except Exception:
        return False


def _process_pending_commands(
    client: httpx.Client,
    *,
    bot_token: str,
    chat_id: str,
    last_update_id: int,
    archive_dir: Path,
    state: dict[str, Any],
    snapshot: PublicSnapshot | None,
    now_utc: datetime,
) -> tuple[int, int]:
    """Poll `getUpdates` (skips silently on HTTP 409 if webhook is active) & reply to owner commands."""
    url = f"https://api.telegram.org/bot{bot_token}/getUpdates"
    params: dict[str, Any] = {"timeout": 1, "limit": 20, "allowed_updates": '["message"]'}
    if last_update_id > 0:
        params["offset"] = last_update_id + 1

    try:
        resp = client.get(url, params=params, timeout=15.0)
    except Exception:
        return last_update_id, 0

    # HTTP 409 means a Cloudflare Worker webhook is active — coexist silently!
    if resp.status_code == 409 or resp.status_code != 200:
        return last_update_id, 0

    body = resp.json()
    if not body.get("ok"):
        return last_update_id, 0

    updates = body.get("result") or []
    new_offset = last_update_id
    cmds_by_chat: dict[str, list[str]] = {}

    for upd in updates:
        uid = int(upd.get("update_id", 0))
        if uid > new_offset:
            new_offset = uid
        msg = upd.get("message") or {}
        chat_obj = msg.get("chat") or {}
        from_cid = str(chat_obj.get("id") or "")
        chat_type = str(chat_obj.get("type") or "")
        if not from_cid:
            continue
        # Accept commands from any private chat (public interactive bot) or the owner chat
        if chat_type and chat_type != "private" and from_cid != str(chat_id):
            continue
        text = str(msg.get("text") or "").strip()
        if not text.startswith("/"):
            continue
        parts = text.split()
        cmd = parts[0].split("@")[0].lower()
        if cmd == "/start" and len(parts) >= 2 and parts[1].lower().startswith("bf_"):
            cmd = f"/start:{parts[1].lower()}"
        bucket = cmds_by_chat.setdefault(from_cid, [])
        if cmd not in bucket:
            bucket.append(cmd)

    sent = 0
    for target_cid, cmds_to_run in cmds_by_chat.items():
        for cmd in cmds_to_run:
            if cmd == "/kasa":
                _send_telegram_html(
                    client,
                    bot_token=bot_token,
                    chat_id=target_cid,
                    text=format_bankroll_summary_message(state),
                    with_site_button=True,
                )
                sent += 1
            elif cmd == "/kupon":
                active = [CouponRecord.model_validate(c) for c in state.get("active_coupons", [])]
                if not active:
                    _send_telegram_html(
                        client,
                        bot_token=bot_token,
                        chat_id=target_cid,
                        text="<b>iddaadayiz</b>\nŞu an açık kupon bulunmuyor; yeni bülten bekleniyor.",
                        with_site_button=True,
                    )
                    sent += 1
                else:
                    avail = float(state.get("available_balance_tl", 0.0))
                    res = round(sum(c.stake_tl for c in active if c.status == "PENDING"), 2)
                    msgs = format_new_round_messages(
                        active,
                        round_id=int(state.get("current_round_id", 0)),
                        total_equity_tl=round(avail + res, 2),
                        available_balance_tl=avail,
                        reserved_tl=res,
                    )
                    for i, mtext in enumerate(msgs):
                        _send_telegram_html(
                            client,
                            bot_token=bot_token,
                            chat_id=target_cid,
                            text=mtext,
                            with_site_button=(i == len(msgs) - 1),
                            reply_markup=_coupon_reply_markup(active) if i == len(msgs) - 1 else None,
                        )
                        sent += 1
            elif cmd in ("/gununmaclari", "/bulten") or cmd.startswith("/start:bf_"):
                if cmd.startswith("/start:bf_"):
                    raw_fk = cmd.split("bf_", 1)[1]
                    fk = raw_fk if raw_fk in FILTER_TITLES else "tier1"
                else:
                    fk = "mbs1" if cmd == "/gununmaclari" else "tier1"
                picks = select_filtered_bulletin_picks(snapshot, filter_key=fk, now_utc=now_utc) if snapshot else []
                _send_telegram_html(
                    client,
                    bot_token=bot_token,
                    chat_id=target_cid,
                    text=format_filtered_bulletin_message(picks, filter_key=fk, tr_date_str=_fmt_tr_date(now_utc)),
                    reply_markup=_bulletin_reply_markup(picks, active_filter=fk),
                )
                sent += 1
            elif cmd == "/karne":
                sc = build_strategy_scorecard(archive_dir, state, now_utc=now_utc)
                _send_telegram_html(
                    client,
                    bot_token=bot_token,
                    chat_id=target_cid,
                    text=format_weekly_scorecard_message(sc, title="Strateji & Kasa Karnesi"),
                    with_site_button=True,
                )
                sent += 1
            elif cmd in ("/start", "/yardim", "/help"):
                _send_telegram_html(
                    client,
                    bot_token=bot_token,
                    chat_id=target_cid,
                    text=(
                        "<b>iddaadayiz Bot Komutları</b>\n\n"
                        "<blockquote>/kasa — Güncel kasa, nakit ve ROI\n"
                        "/kupon — Aktif kombine kuponlar ve tek tık kopyalama\n"
                        "/bulten — Canlı bülten filtreleri (Üst Ligler, Güven, Gol)\n"
                        "/gununmaclari — Günün en sağlam MBS=1 teklileri\n"
                        "/karne — Strateji bazlı kâr/zarar karnesi</blockquote>"
                    ),
                    with_site_button=True,
                )
                sent += 1

    return new_offset, sent


# ── Main Synchronization Entry Point ──────────────────────────────────────────────────────


def _load_snapshot_fallback(archive_dir: Path) -> PublicSnapshot | None:
    snap_path = archive_dir.parent / "public" / "snapshot.json"
    if not snap_path.exists():
        return None
    try:
        return PublicSnapshot.model_validate_json(snap_path.read_text(encoding="utf-8"))
    except Exception:
        return None


def sync_telegram_notifications(
    archive_dir: Path,
    *,
    bot_token: str | None = None,
    chat_id: str | None = None,
    channel_id: str | None = None,
    strict: bool = False,
    force_active: bool = False,
    snapshot: PublicSnapshot | None = None,
    mode: str = "refresh",
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Run all 6 Telegram notification & command features atomically across owner DM + optional public channel."""
    tok = (bot_token if bot_token is not None else os.environ.get("TELEGRAM_BOT_TOKEN", "")).strip()
    cid = (chat_id if chat_id is not None else os.environ.get("TELEGRAM_CHAT_ID", "")).strip()
    chan_id = (channel_id if channel_id is not None else os.environ.get("TELEGRAM_CHANNEL_ID", "")).strip()
    if chan_id == cid:
        chan_id = ""

    if not tok or not cid:
        msg = "TELEGRAM_BOT_TOKEN veya TELEGRAM_CHAT_ID ortam değişkeni tanımlı değil"
        if strict:
            raise RuntimeError(msg)
        return {"sent_messages": 0, "skipped": "missing_credentials"}

    state_path = archive_dir / "bankroll_state.json"
    if not state_path.exists():
        return {"sent_messages": 0, "skipped": "no_bankroll_state"}

    ref_now = now_utc or datetime.now(timezone.utc)
    tr_now = ref_now.astimezone(TR_TZ)
    snap = snapshot if snapshot is not None else _load_snapshot_fallback(archive_dir)

    state = json.loads(state_path.read_text(encoding="utf-8"))
    active_coupons = [CouponRecord.model_validate(c) for c in state.get("active_coupons", [])]
    settled_coupons = [CouponRecord.model_validate(c) for c in state.get("settled_coupons", [])]
    tg_meta: dict[str, Any] = dict(state.get("telegram_meta") or {})

    last_opened = int(state.get("last_notified_round_opened", 0))
    chan_last_opened = int(tg_meta.get("channel_last_notified_round_opened", 0))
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
    need_new_round_dm = bool(active_coupons) and (force_active or current_round_id > last_opened)
    need_new_round_chan = bool(chan_id) and bool(active_coupons) and (force_active or current_round_id > chan_last_opened)

    sent_messages = 0
    edited_messages = 0
    command_replies = 0
    notified_settled_now = 0
    notified_round_now: int | None = None
    channel_notified_round_now: int | None = None
    sent_daily_singles = False
    sent_weekly_scorecard = False
    sent_shift_alerts = 0
    pinned_msg_id: int | None = None
    channel_pinned_msg_id: int | None = None
    channel_warnings: list[str] = []
    state_dirty = False

    def _safe_channel_send(
        client: httpx.Client,
        *,
        text: str,
        with_site_button: bool = True,
        reply_markup: dict[str, Any] | None = None,
    ) -> int | None:
        nonlocal sent_messages
        if not chan_id:
            return None
        try:
            mid = _send_telegram_html(
                client,
                bot_token=tok,
                chat_id=chan_id,
                text=text,
                with_site_button=with_site_button,
                reply_markup=reply_markup,
            )
            sent_messages += 1
            return mid
        except Exception as exc:
            channel_warnings.append(str(exc).replace(tok, "***"))
            return None

    def _live_edit_target(
        client: httpx.Client,
        *,
        target_chat_id: str,
        round_key: str,
        ids_key: str,
        hashes_key: str,
        non_fatal: bool = False,
        is_channel: bool = False,
    ) -> None:
        nonlocal edited_messages, state_dirty
        tr_rid = int(tg_meta.get(round_key, 0))
        tr_ids: list[int] = [int(x) for x in (tg_meta.get(ids_key) or [])]
        tr_hashes: list[str] = list(tg_meta.get(hashes_key) or [])
        if tr_rid <= 0 or not tr_ids or not target_chat_id:
            return
        round_coupons_map: dict[str, CouponRecord] = {}
        for c in settled_coupons:
            if c.round_id == tr_rid:
                round_coupons_map[c.coupon_id] = c
        for c in active_coupons:
            if c.round_id == tr_rid:
                round_coupons_map[c.coupon_id] = c
        round_coupons = sorted(round_coupons_map.values(), key=lambda x: x.slot)
        if not round_coupons:
            return
        eff_reserved = reserved if tr_rid == current_round_id else 0.0
        live_msgs = format_new_round_messages(
            round_coupons,
            round_id=tr_rid,
            total_equity_tl=equity,
            available_balance_tl=avail,
            reserved_tl=eff_reserved,
        )
        # If settled text shrank from N chunks to fewer chunks (e.g. 2 -> 1), preserve original message count
        if len(live_msgs) < len(tr_ids) and len(round_coupons) >= len(tr_ids):
            k_slots = len(tr_ids)
            split_msgs: list[str] = []
            head_count = len(round_coupons) - (k_slots - 1)
            head_part = format_new_round_messages(
                round_coupons[:head_count],
                round_id=tr_rid,
                total_equity_tl=equity,
                available_balance_tl=avail,
                reserved_tl=eff_reserved,
            )
            split_msgs.append("\n\n".join(head_part))
            for tail_c in round_coupons[head_count:]:
                tail_full = format_new_round_messages(
                    [tail_c],
                    round_id=tr_rid,
                    total_equity_tl=equity,
                    available_balance_tl=avail,
                    reserved_tl=eff_reserved,
                )[0]
                idx_bq = tail_full.find("<blockquote>")
                split_msgs.append(tail_full[idx_bq:] if idx_bq >= 0 else tail_full)
            if len(split_msgs) == len(tr_ids) and all(len(m) <= MAX_TG_MESSAGE_LEN for m in split_msgs):
                live_msgs = split_msgs
        if len(live_msgs) != len(tr_ids):
            return
        new_hashes = [_sha256_text(m) for m in live_msgs]
        markup = _coupon_reply_markup(round_coupons, for_channel=is_channel)
        for idx, (mid, mtext, nh) in enumerate(zip(tr_ids, live_msgs, new_hashes)):
            old_h = tr_hashes[idx] if idx < len(tr_hashes) else ""
            if nh != old_h:
                try:
                    if _edit_telegram_html(
                        client,
                        bot_token=tok,
                        chat_id=target_chat_id,
                        message_id=mid,
                        text=mtext,
                        with_site_button=(idx == len(live_msgs) - 1),
                        reply_markup=markup if idx == len(live_msgs) - 1 else None,
                    ):
                        edited_messages += 1
                    state_dirty = True
                except Exception as exc:
                    if non_fatal:
                        channel_warnings.append(str(exc).replace(tok, "***"))
                    else:
                        raise
        tg_meta[hashes_key] = new_hashes

    try:
        with httpx.Client(follow_redirects=True) as client:
            # 0. Register Telegram '/' command menu once
            if not tg_meta.get("commands_registered"):
                if _register_bot_commands(client, bot_token=tok):
                    tg_meta["commands_registered"] = True
                    state_dirty = True

            # 1. Layer A: Poll & answer pending commands (skips silently on HTTP 409 when webhook is active)
            prev_uid = int(tg_meta.get("last_update_id", 0))
            new_uid, cmd_cnt = _process_pending_commands(
                client,
                bot_token=tok,
                chat_id=cid,
                last_update_id=prev_uid,
                archive_dir=archive_dir,
                state=state,
                snapshot=snap,
                now_utc=ref_now,
            )
            if new_uid != prev_uid:
                tg_meta["last_update_id"] = new_uid
                state_dirty = True
            command_replies += cmd_cnt
            sent_messages += cmd_cnt

            # 2. Live in-place edit (editMessageText) of tracked round board in BOTH owner DM & public channel
            _live_edit_target(
                client,
                target_chat_id=cid,
                round_key="active_round_id",
                ids_key="active_round_message_ids",
                hashes_key="active_round_last_hashes",
                non_fatal=False,
            )
            if chan_id:
                _live_edit_target(
                    client,
                    target_chat_id=chan_id,
                    round_key="channel_active_round_id",
                    ids_key="channel_active_round_message_ids",
                    hashes_key="channel_active_round_last_hashes",
                    non_fatal=True,
                    is_channel=True,
                )

            # 3. Settled coupons notification -> owner DM + public channel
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
                    _safe_channel_send(client, text=text, with_site_button=(idx == len(msgs) - 1))
                for c in unnotified_settled:
                    if c.coupon_id not in notified_set:
                        notified_settled_ids.append(c.coupon_id)
                        notified_set.add(c.coupon_id)
                state["notified_settled_coupon_ids"] = notified_settled_ids[-120:]
                notified_settled_now = len(unnotified_settled)
                state_dirty = True

            # 4. New round notification + live-edit tracking + silent auto-pin (DM & Channel independently)
            if need_new_round_dm or need_new_round_chan:
                msgs = format_new_round_messages(
                    active_coupons,
                    round_id=current_round_id,
                    total_equity_tl=equity,
                    available_balance_tl=avail,
                    reserved_tl=reserved,
                )
                c_markup_dm = _coupon_reply_markup(active_coupons, for_channel=False)
                c_markup_chan = _coupon_reply_markup(active_coupons, for_channel=True)
                msg_hashes = [_sha256_text(m) for m in msgs]

                if need_new_round_dm:
                    new_ids: list[int] = []
                    for idx, text in enumerate(msgs):
                        mid = _send_telegram_html(
                            client,
                            bot_token=tok,
                            chat_id=cid,
                            text=text,
                            with_site_button=(idx == len(msgs) - 1),
                            reply_markup=c_markup_dm if idx == len(msgs) - 1 else None,
                        )
                        if mid is not None:
                            new_ids.append(mid)
                        sent_messages += 1
                    state["last_notified_round_opened"] = current_round_id
                    notified_round_now = current_round_id
                    tg_meta["active_round_id"] = current_round_id
                    tg_meta["active_round_message_ids"] = new_ids
                    tg_meta["active_round_last_hashes"] = list(msg_hashes)
                    if new_ids:
                        if _pin_telegram_message(client, bot_token=tok, chat_id=cid, message_id=new_ids[0]):
                            tg_meta["pinned_message_id"] = new_ids[0]
                            pinned_msg_id = new_ids[0]
                    state_dirty = True

                if need_new_round_chan:
                    chan_new_ids: list[int] = []
                    for idx, text in enumerate(msgs):
                        mid = _safe_channel_send(
                            client,
                            text=text,
                            with_site_button=(idx == len(msgs) - 1),
                            reply_markup=c_markup_chan if idx == len(msgs) - 1 else None,
                        )
                        if mid is not None:
                            chan_new_ids.append(mid)
                    if chan_new_ids:
                        tg_meta["channel_last_notified_round_opened"] = current_round_id
                        tg_meta["channel_active_round_id"] = current_round_id
                        tg_meta["channel_active_round_message_ids"] = chan_new_ids
                        tg_meta["channel_active_round_last_hashes"] = list(msg_hashes)
                        channel_notified_round_now = current_round_id
                        if _pin_telegram_message(client, bot_token=tok, chat_id=chan_id, message_id=chan_new_ids[0]):
                            tg_meta["channel_pinned_message_id"] = chan_new_ids[0]
                            channel_pinned_msg_id = chan_new_ids[0]
                        state_dirty = True

            # 5. Pre-match adverse lineup / sharp odds drift alert -> DM + Channel
            if snap is not None and active_coupons:
                notified_shifts: list[str] = list(tg_meta.get("notified_shift_leg_keys") or [])
                shifts = detect_adverse_coupon_shifts(
                    active_coupons,
                    snap,
                    now_utc=ref_now,
                    already_notified_keys=set(notified_shifts),
                )
                if shifts:
                    shift_html = format_adverse_shifts_message(shifts)
                    _send_telegram_html(
                        client,
                        bot_token=tok,
                        chat_id=cid,
                        text=shift_html,
                        with_site_button=True,
                    )
                    sent_messages += 1
                    _safe_channel_send(client, text=shift_html, with_site_button=True)
                    sent_shift_alerts = len(shifts)
                    notified_shifts.extend(s["key"] for s in shifts)
                    tg_meta["notified_shift_leg_keys"] = notified_shifts[-120:]
                    state_dirty = True

            # 6. Morning 08:30 TR (`full` mode): Top 3 MBS=1 Singles -> DM + Channel
            if mode == "full" and snap is not None:
                tr_day = tr_now.strftime("%Y-%m-%d")
                if tg_meta.get("last_daily_singles_date") != tr_day:
                    picks = select_top_mbs1_singles(snap, now_utc=ref_now, max_items=3)
                    if picks:
                        singles_html = format_daily_mbs1_singles_message(picks, tr_date_str=tr_now.strftime("%d.%m"))
                        b_markup_dm = _bulletin_reply_markup(picks, active_filter="mbs1", for_channel=False)
                        b_markup_chan = _bulletin_reply_markup(picks, active_filter="mbs1", for_channel=True)
                        _send_telegram_html(
                            client,
                            bot_token=tok,
                            chat_id=cid,
                            text=singles_html,
                            reply_markup=b_markup_dm,
                        )
                        sent_messages += 1
                        _safe_channel_send(client, text=singles_html, reply_markup=b_markup_chan)
                        sent_daily_singles = True
                        tg_meta["last_daily_singles_date"] = tr_day
                        state_dirty = True

            # 7. Monday 08:30 TR (`full` mode): Weekly Bankroll & Strategy Scorecard -> DM + Channel
            if mode == "full" and tr_now.weekday() == 0 and int(state.get("settled_coupons_count", 0)) > 0:
                iso_year, iso_week, _ = tr_now.isocalendar()
                iso_key = f"{iso_year}-W{iso_week:02d}"
                if tg_meta.get("last_weekly_report_iso_week") != iso_key:
                    sc = build_strategy_scorecard(archive_dir, state, now_utc=ref_now)
                    wk_html = format_weekly_scorecard_message(sc)
                    _send_telegram_html(
                        client,
                        bot_token=tok,
                        chat_id=cid,
                        text=wk_html,
                        with_site_button=True,
                    )
                    sent_messages += 1
                    _safe_channel_send(client, text=wk_html, with_site_button=True)
                    sent_weekly_scorecard = True
                    tg_meta["last_weekly_report_iso_week"] = iso_key
                    state_dirty = True

    except Exception as exc:
        safe_err = str(exc).replace(tok, "***")
        if state_dirty:
            state["telegram_meta"] = tg_meta
            tmp = state_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(state_path)
        if strict:
            raise RuntimeError(f"Telegram bildirimi gönderilemedi: {safe_err}") from None
        return {
            "sent_messages": sent_messages,
            "edited_messages": edited_messages,
            "command_replies": command_replies,
            "notified_settled": notified_settled_now,
            "notified_round": notified_round_now,
            "channel_notified_round": channel_notified_round_now,
            "error": safe_err,
        }

    if state_dirty:
        state["telegram_meta"] = tg_meta
        tmp = state_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(state_path)

    if (
        sent_messages == 0
        and edited_messages == 0
        and not state_dirty
    ):
        return {
            "sent_messages": 0,
            "edited_messages": 0,
            "command_replies": 0,
            "notified_settled": 0,
            "notified_round": None,
            "channel_notified_round": None,
            "pinned_message_id": None,
            "channel_pinned_message_id": None,
            "sent_daily_singles": False,
            "sent_weekly_scorecard": False,
            "sent_shift_alerts": 0,
            "skipped": "already_up_to_date",
        }

    out: dict[str, Any] = {
        "sent_messages": sent_messages,
        "edited_messages": edited_messages,
        "command_replies": command_replies,
        "notified_settled": notified_settled_now,
        "notified_round": notified_round_now,
        "channel_notified_round": channel_notified_round_now,
        "pinned_message_id": pinned_msg_id,
        "channel_pinned_message_id": channel_pinned_msg_id,
        "sent_daily_singles": sent_daily_singles,
        "sent_weekly_scorecard": sent_weekly_scorecard,
        "sent_shift_alerts": sent_shift_alerts,
    }
    if channel_warnings:
        out["channel_warnings"] = channel_warnings
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="iddaadayiz Telegram coupon & bankroll notifier")
    parser.add_argument("action", choices=["sync"], default="sync", nargs="?")
    parser.add_argument(
        "--force-active",
        action="store_true",
        help="Re-send the currently active coupon round even if already notified",
    )
    parser.add_argument(
        "--mode",
        choices=["full", "refresh"],
        default="refresh",
        help="Pipeline mode (full enables morning MBS=1 singles & Monday weekly scorecard)",
    )
    args = parser.parse_args()

    archive_dir = Path(__file__).resolve().parents[3] / "data" / "archive"
    try:
        result = sync_telegram_notifications(
            archive_dir,
            strict=True,
            force_active=args.force_active,
            mode=args.mode,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(f"TELEGRAM NOTIFY FAILED: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
