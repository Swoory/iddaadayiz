"""Iddaa market classifier (`parser.py`).

Classifies official iddaa.com market definitions (`{t}_{st}` + Turkish name + `sov` line)
into exact derivation types, locked player/minute/tie markets, or unmapped markets.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from src.resolution.normalizer import fold_text
from src.verify.schemas import IddaaMarket, MarketGroup


@dataclass
class ParsedMarketSpec:
    kind: str
    group: MarketGroup
    is_core: bool = False
    line_float: float | None = None
    handicap_home_adj: float | None = None
    lock_reason: str | None = None


LOCKED_NO_DATA_REASON = "Bu market için doğrulanmış veri yok — tahmin üretilmedi"
UNMAPPED_REASON = "Henüz modellenmeyen market"


def _parse_float(val: str | None) -> float | None:
    if not val:
        return None
    s = val.strip().replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def _parse_handicap_home_adj(line: str | None) -> float | None:
    """Parse iddaa handicap sov like '0:1' (away +1 -> home -1), '1:0' (home +1), '-1.5', '+1'."""
    if not line:
        return None
    s = line.strip().replace(",", ".")
    m = re.match(r"^(\d+)\s*:\s*(\d+)$", s)
    if m:
        return float(int(m.group(1)) - int(m.group(2)))
    try:
        return float(s)
    except ValueError:
        return None


def classify_iddaa_market(market: IddaaMarket) -> ParsedMarketSpec:
    mk = market.market_key
    fn = fold_text(market.name)
    line_f = _parse_float(market.line)

    # 1. Explicit Player / Minute-Range / Tie-Advancement / Penalty-Shootout locked markets
    if any(
        kw in fn
        for kw in (
            "oyuncu",
            "gol atar",  # player scorer (excluding team "her iki yarida gol atar" handled below)
            "asist",
            "dakika",
            "dk ",
            "araligi",
            "turu kim gecer",
            "kupayi kim kazanir",
            "uzatma",
            "uzt",
            "penalti atislari",
            "kaleci",
            "kurtaris",
            "karsilasma ozel",
            "karsilasma kombo",
            "ozel bahis",
            "kombo bahis",
            "var karari",
            "kendi kalesine",
            "hat trick",
            "direkten",
            "sut",
            "faul",
            "ofsayt",
            "penalti",
            "tac",
            "kale vurusu",
            "serbest vurus",
            "topa sahip",
        )
    ):
        # Exclude team-level "her iki yarida da gol atar" & "ilk golu hangi takim atar"
        if not any(ok in fn for ok in ("her iki yarida", "hangi takim", "gol araligi", "toplam gol araligi")):
            return ParsedMarketSpec(kind="LOCKED", group="Özel / Kilitli", lock_reason=LOCKED_NO_DATA_REASON)

    # 2. Core Markets (also drive "Yüksek Güven" match list sorting)
    if mk == "1_1" or fn == "mac sonucu":
        return ParsedMarketSpec(kind="FT_1X2", group="Ana", is_core=True)
    if mk == "2_92" or fn == "cifte sans":
        return ParsedMarketSpec(kind="FT_DC", group="Ana", is_core=True)
    if mk == "2_89" or fn == "karsilikli gol":
        return ParsedMarketSpec(kind="FT_BTTS", group="Ana", is_core=True)
    if (mk == "2_101" or fn.startswith("alt ust ") or fn.startswith("toplam gol alt ust")) and line_f is not None:
        is_core = abs(line_f - 2.5) < 1e-6
        return ParsedMarketSpec(kind="FT_OU", group="Gol", is_core=is_core, line_float=line_f)
    if "beraberlikte iade" in fn and "1 yari" not in fn and "2 yari" not in fn:
        return ParsedMarketSpec(kind="FT_DNB", group="Ana")

    # 3. Team Goals Over/Under
    if (mk == "2_603" or ("ev sahibi" in fn and ("alt ust" in fn or "alti ustu" in fn) and "korner" not in fn and "kart" not in fn and "yari" not in fn)) and line_f is not None:
        return ParsedMarketSpec(kind="HOME_OU", group="Gol", line_float=line_f)
    if (mk == "2_604" or ("deplasman" in fn and ("alt ust" in fn or "alti ustu" in fn) and "korner" not in fn and "kart" not in fn and "yari" not in fn)) and line_f is not None:
        return ParsedMarketSpec(kind="AWAY_OU", group="Gol", line_float=line_f)

    # 4. First Half & Second Half Markets
    if "1 yari sonucu ve ilk yari karsilikli gol" in fn or mk == "2_699":
        return ParsedMarketSpec(kind="HT_1X2_BTTS", group="İY / Yarılar")
    if ("1 yari sonucu ve alt" in fn or mk == "2_724") and line_f is not None:
        return ParsedMarketSpec(kind="HT_1X2_OU", group="İY / Yarılar", line_float=line_f)
    if "her iki yarida da ust 1 5" in fn or mk == "2_730":
        return ParsedMarketSpec(kind="BOTH_HALVES_OVER_15", group="İY / Yarılar")
    if "her iki yarida da alt 1 5" in fn or mk == "2_729":
        return ParsedMarketSpec(kind="BOTH_HALVES_UNDER_15", group="İY / Yarılar")
    if "kac farkla kazanir" in fn or mk == "2_11":
        return ParsedMarketSpec(kind="WIN_MARGIN", group="Handikap & Kombine")
    if mk == "2_718" or "1 yari mac sonucu skorlari" in fn:
        return ParsedMarketSpec(kind="HT_FT_EXACT_SCORE", group="İY / Yarılar")
    if mk == "2_90" or "1 yari mac sonucu" in fn:
        return ParsedMarketSpec(kind="HT_FT", group="İY / Yarılar")
    if "1 yari sonucu" in fn:
        return ParsedMarketSpec(kind="HT_1X2", group="İY / Yarılar")
    if "1 yari cifte sans" in fn:
        return ParsedMarketSpec(kind="HT_DC", group="İY / Yarılar")
    if "1 yari karsilikli gol" in fn and "2 yari" not in fn:
        return ParsedMarketSpec(kind="HT_BTTS", group="İY / Yarılar")
    if "2 yari karsilikli gol" in fn and "1 yari" not in fn:
        return ParsedMarketSpec(kind="H2_BTTS", group="İY / Yarılar")
    if mk == "2_866" or ("1 yari ve 2 yarida karsilikli gol" in fn):
        return ParsedMarketSpec(kind="BOTH_HALVES_BTTS", group="İY / Yarılar")
    if (mk == "2_60" or ("1 yari" in fn and ("alt ust" in fn or "alti ustu" in fn) and "korner" not in fn and "kart" not in fn and "ev sahibi" not in fn and "deplasman" not in fn)) and line_f is not None:
        return ParsedMarketSpec(kind="HT_OU", group="İY / Yarılar", line_float=line_f)
    if "2 yari" in fn and ("alt ust" in fn or "alti ustu" in fn) and "korner" not in fn and "kart" not in fn and "ev sahibi" not in fn and "deplasman" not in fn and line_f is not None:
        return ParsedMarketSpec(kind="H2_OU", group="İY / Yarılar", line_float=line_f)
    if "2 yari sonucu" in fn:
        return ParsedMarketSpec(kind="H2_1X2", group="İY / Yarılar")
    if "1 yari" in fn and "ev sahibi" in fn and ("alt ust" in fn or "alti ustu" in fn) and line_f is not None:
        return ParsedMarketSpec(kind="HT_HOME_OU", group="İY / Yarılar", line_float=line_f)
    if "1 yari" in fn and "deplasman" in fn and ("alt ust" in fn or "alti ustu" in fn) and line_f is not None:
        return ParsedMarketSpec(kind="HT_AWAY_OU", group="İY / Yarılar", line_float=line_f)
    if "ev sahibi her iki yarida da gol atar" in fn:
        return ParsedMarketSpec(kind="HOME_SCORE_BOTH_HALVES", group="İY / Yarılar")
    if "deplasman her iki yarida da gol atar" in fn:
        return ParsedMarketSpec(kind="AWAY_SCORE_BOTH_HALVES", group="İY / Yarılar")
    if "ev sahibi her iki yariyi kazanir" in fn:
        return ParsedMarketSpec(kind="HOME_WIN_BOTH_HALVES", group="İY / Yarılar")
    if "deplasman her iki yariyi kazanir" in fn:
        return ParsedMarketSpec(kind="AWAY_WIN_BOTH_HALVES", group="İY / Yarılar")
    if "ev sahibi yari kazanir" in fn:
        return ParsedMarketSpec(kind="HOME_WIN_EITHER_HALF", group="İY / Yarılar")
    if "deplasman yari kazanir" in fn:
        return ParsedMarketSpec(kind="AWAY_WIN_EITHER_HALF", group="İY / Yarılar")
    if "ev sahibi hangi yarida daha fazla gol" in fn:
        return ParsedMarketSpec(kind="HOME_HIGHEST_SCORING_HALF", group="İY / Yarılar")
    if "deplasman hangi yarida daha fazla gol" in fn:
        return ParsedMarketSpec(kind="AWAY_HIGHEST_SCORING_HALF", group="İY / Yarılar")
    if "hangi yarida daha fazla gol" in fn or "en cok gol hangi yarida" in fn:
        return ParsedMarketSpec(kind="HIGHEST_SCORING_HALF", group="İY / Yarılar")

    # 5. Goal Specials & First Goal & Exact Score
    if mk == "2_87" or "ilk golu hangi takim atar" in fn or "ilk gol" == fn:
        return ParsedMarketSpec(kind="FIRST_GOAL", group="Gol")
    if mk == "2_91" or fn == "tek cift":
        return ParsedMarketSpec(kind="FT_ODD_EVEN", group="Gol")
    if "1 yari tek cift" in fn:
        return ParsedMarketSpec(kind="HT_ODD_EVEN", group="İY / Yarılar")
    if "toplam gol araligi" in fn or "toplam gol" == fn:
        return ParsedMarketSpec(kind="FT_GOAL_RANGE", group="Gol")
    if fn == "mac skoru":
        return ParsedMarketSpec(kind="FT_EXACT_SCORE", group="Gol")
    if "1 yari skoru" in fn:
        return ParsedMarketSpec(kind="HT_EXACT_SCORE", group="İY / Yarılar")
    if "ev sahibi gol yemeden kazanir" in fn:
        return ParsedMarketSpec(kind="HOME_WIN_TO_NIL", group="Handikap & Kombine")
    if "deplasman gol yemeden kazanir" in fn:
        return ParsedMarketSpec(kind="AWAY_WIN_TO_NIL", group="Handikap & Kombine")

    # 6. Handicaps & Combined Markets
    if ("handikapli mac sonucu" in fn or "handikap" in fn) and "korner" not in fn and "kart" not in fn:
        if "yari" in fn:
            return ParsedMarketSpec(kind="LOCKED", group="İY / Yarılar", lock_reason=LOCKED_NO_DATA_REASON)
        h_adj = _parse_handicap_home_adj(market.line)
        if h_adj is not None:
            return ParsedMarketSpec(kind="FT_HANDICAP", group="Handikap & Kombine", handicap_home_adj=h_adj)
    if (mk == "2_7" or ("mac sonucu ve alt ust" in fn or "mac sonucu ve alti ustu" in fn)) and line_f is not None:
        return ParsedMarketSpec(kind="COMBO_1X2_OU", group="Handikap & Kombine", line_float=line_f)
    if "mac sonucu ve karsilikli gol" in fn:
        return ParsedMarketSpec(kind="COMBO_1X2_BTTS", group="Handikap & Kombine")
    if (mk == "2_700" or (("alt ust" in fn or "alti ustu" in fn) and "karsilikli gol" in fn)) and line_f is not None:
        return ParsedMarketSpec(kind="COMBO_OU_BTTS", group="Handikap & Kombine", line_float=line_f)
    if "cifte sans ve alt ust" in fn and line_f is not None:
        return ParsedMarketSpec(kind="COMBO_DC_OU", group="Handikap & Kombine", line_float=line_f)
    if "cifte sans ve karsilikli gol" in fn:
        return ParsedMarketSpec(kind="COMBO_DC_BTTS", group="Handikap & Kombine")

    # 7. Sub-stat Markets (Corners, Cards, Shots, Fouls)
    if "korner" in fn:
        if "ev sahibi" in fn and line_f is not None:
            return ParsedMarketSpec(kind="CORNER_HOME_OU", group="Korner / Kart / İstatistik", line_float=line_f)
        if "deplasman" in fn and line_f is not None:
            return ParsedMarketSpec(kind="CORNER_AWAY_OU", group="Korner / Kart / İstatistik", line_float=line_f)
        if ("alt ust" in fn or "alti ustu" in fn) and "1 yari" not in fn and line_f is not None:
            return ParsedMarketSpec(kind="CORNER_TOTAL_OU", group="Korner / Kart / İstatistik", line_float=line_f)
        if "1 yari" in fn and ("alt ust" in fn or "alti ustu" in fn) and line_f is not None:
            return ParsedMarketSpec(kind="CORNER_HT_OU", group="Korner / Kart / İstatistik", line_float=line_f)
        if "kim daha cok" in fn or "korner sonucu" in fn or "mac sonucu" in fn:
            return ParsedMarketSpec(kind="CORNER_1X2", group="Korner / Kart / İstatistik")
        return ParsedMarketSpec(kind="LOCKED", group="Korner / Kart / İstatistik", lock_reason=LOCKED_NO_DATA_REASON)

    if "kirmizi kart" in fn:
        return ParsedMarketSpec(kind="RED_CARD_YN", group="Korner / Kart / İstatistik")
    if "kart" in fn:
        if "1 yari" not in fn and "2 yari" not in fn and "ev sahibi" not in fn and "deplasman" not in fn:
            if "kim daha cok" in fn:
                return ParsedMarketSpec(kind="CARDS_1X2", group="Korner / Kart / İstatistik")
            if ("alt ust" in fn or "alti ustu" in fn) and line_f is not None:
                return ParsedMarketSpec(kind="CARDS_TOTAL_OU", group="Korner / Kart / İstatistik", line_float=line_f)
        return ParsedMarketSpec(kind="LOCKED", group="Korner / Kart / İstatistik", lock_reason=LOCKED_NO_DATA_REASON)

    if any(
        kw in fn
        for kw in ("sut", "faul", "ofsayt", "penalti", "tac", "kale vurusu", "serbest vurus", "topa sahip")
    ):
        return ParsedMarketSpec(kind="LOCKED", group="Korner / Kart / İstatistik", lock_reason=LOCKED_NO_DATA_REASON)

    return ParsedMarketSpec(kind="UNMAPPED", group="Özel / Kilitli", lock_reason=UNMAPPED_REASON)
