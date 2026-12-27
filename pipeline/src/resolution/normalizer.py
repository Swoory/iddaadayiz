"""Strict text normalization and team/competition category isolation.

Hard rule: SENIOR_MEN, WOMEN, U19/U20/U21/U23, RESERVE_B, YOUTH, AMATEUR must NEVER cross-match.
"""

from __future__ import annotations

import re
import unicodedata

from src.verify.schemas import TeamCategory

TR_FOLD = str.maketrans(
    {
        "ğ": "g",
        "Ğ": "g",
        "ü": "u",
        "Ü": "u",
        "ş": "s",
        "Ş": "s",
        "ı": "i",
        "İ": "i",
        "ö": "o",
        "Ö": "o",
        "ç": "c",
        "Ç": "c",
    }
)

CLUB_AFFIXES = {
    "fc",
    "fk",
    "sk",
    "sc",
    "cf",
    "ac",
    "as",
    "afc",
    "sv",
    "ssc",
    "cd",
    "ud",
    "rcd",
    "rc",
    "sd",
    "ca",
    "bsc",
    "vfb",
    "vfl",
    "tsg",
    "fsv",
    "bv",
    "ogc",
    "osc",
    "aj",
    "stade",
    "sporting",
    "clube",
    "club",
    "futbol",
    "kulubu",
    "spor",
    "us",
    "ss",
    "ssd",
    "calcio",
    "kv",
    "krc",
    "ksv",
    "kaa",
    "kvc",
    "raal",
    "lr",
    "virtus",
}


def fold_text(text: str) -> str:
    """Fold Turkish characters and Latin diacritics into lowercase ASCII."""
    s = text.translate(TR_FOLD).lower()
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def detect_category(team_name: str, competition_name: str = "") -> TeamCategory:
    """Detect strict category from team and competition names."""
    combined = f" {fold_text(team_name)} {fold_text(competition_name)} "
    raw_combined = f" {team_name} {competition_name} "

    if re.search(r"\b(kadin|kadinlar|women|womens|woman|feminino|femenino|femenil|feminin|vrouwen|frauen|ladies)\b", combined) or re.search(
        r"\((k|w)\)", raw_combined, re.IGNORECASE
    ):
        return "WOMEN"
    if re.search(r"\b(u19|u 19|under 19|19 yas)\b", combined):
        return "U19"
    if re.search(r"\b(u20|u 20|under 20)\b", combined):
        return "U20"
    if re.search(r"\b(u21|u 21|under 21)\b", combined):
        return "U21"
    if re.search(r"\b(u23|u 23|under 23)\b", combined):
        return "U23"
    if re.search(r"\b(u17|u18|youth|genc|gencler|primavera|juvenil)\b", combined):
        return "YOUTH"
    if re.search(r"\b(reserves|rezerv|jong)\b", combined) or re.search(r"\S+\s+(ii|b)\s*$", fold_text(team_name)):
        return "RESERVE_B"
    if re.search(r"\b(amator|amateur)\b", combined):
        return "AMATEUR"
    return "SENIOR_MEN"


def normalize_team_name(name: str) -> str:
    """Normalize a club/national team name while preserving distinctive tokens."""
    folded = fold_text(name)
    tokens = [
        t
        for t in folded.split()
        if t not in CLUB_AFFIXES and not re.match(r"^(18\d\d|19\d\d)$", t)
    ]
    return " ".join(tokens) if tokens else folded
