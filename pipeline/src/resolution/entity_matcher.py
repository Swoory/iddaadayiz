"""Fail-closed entity resolution between iddaa.com and independent stats providers.

Rules (plan.md Section 6):
1. Strict category isolation (SENIOR_MEN vs WOMEN vs U19/U20/U21/U23 vs RESERVE_B vs YOUTH vs AMATEUR).
2. Country / league compatibility check.
3. Exact alias lookup from data/registry/team_aliases.json (100% pre-seeded for Tier 1).
4. Strict ±15 minute UTC kickoff tolerance when cross-matching against independent ESPN fixtures.
5. Any ambiguity -> UNMATCHED quarantine (logged to data/audit/unmatched.json).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from src.resolution.normalizer import detect_category, fold_text, normalize_team_name
from src.verify.schemas import CachedMatch, IddaaFixture, TeamCategory

MAX_KICKOFF_DIFF_SECONDS = 15 * 60  # ±15 minutes strict window
GB_COUNTRY_SET = {"GB", "EN", "ENG", "UK", "SCO", "WAL", "NIR"}
CROSS_BORDER_COUNTRY_PAIRS = {
    frozenset({"AU", "NZ"}),  # Wellington Phoenix / Auckland FC in A-League
    frozenset({"FR", "MC"}),  # AS Monaco in Ligue 1
    frozenset({"ES", "AD"}),  # FC Andorra in La Liga 2
    frozenset({"CH", "LI"}),  # FC Vaduz in Swiss leagues
    frozenset({"US", "CA"}),  # Canadian MLS clubs
}
# Official professional 2nd-tier leagues where reserve/B teams compete against senior A-teams
PRO_LEAGUES_WITH_OFFICIAL_B_TEAMS = {"esp_la_liga_2", "ned_eerste_divisie"}


def _countries_compatible(c1: str, c2: str) -> bool:
    u1, u2 = c1.upper(), c2.upper()
    if u1 == u2:
        return True
    if u1 in ("", "INT", "EU", "UEFA", "FIFA") or u2 in ("", "INT", "EU", "UEFA", "FIFA"):
        return True
    if u1 in GB_COUNTRY_SET and u2 in GB_COUNTRY_SET:
        return True
    return frozenset({u1, u2}) in CROSS_BORDER_COUNTRY_PAIRS


def _is_verified_b_team_entry(entry: "TeamRegistryEntry") -> bool:
    """True iff the registry entry itself represents a distinct official reserve/B club."""
    return any(detect_category(nm) == "RESERVE_B" for nm in (entry.display_name, *entry.aliases))


@dataclass
class TeamRegistryEntry:
    canonical_id: str
    display_name: str
    country: str
    category: TeamCategory
    espn_id: str | None
    betradar_id: str | None
    aliases: list[str]
    league_keys: list[str]


@dataclass
class MatchResolutionResult:
    matched: bool
    home_canonical_id: str | None = None
    away_canonical_id: str | None = None
    espn_match_id: str | None = None
    league_key: str | None = None
    tier: int = 2
    reason: str | None = None
    diagnostic: dict[str, Any] | None = None


class EntityMatcher:
    def __init__(self, aliases_path: Path, leagues_path: Path) -> None:
        self.aliases_path = aliases_path
        self.leagues_path = leagues_path
        self.teams_by_id: dict[str, TeamRegistryEntry] = {}
        self.espn_id_to_canonical: dict[str, str] = {}
        # Maps (normalized_alias, category) -> list[TeamRegistryEntry]
        self.alias_index: dict[tuple[str, str], list[TeamRegistryEntry]] = {}
        self.exact_fold_index: dict[tuple[str, str], list[TeamRegistryEntry]] = {}

        # League mappings
        self.iddaa_ci_to_league: dict[int, dict[str, Any]] = {}
        self.all_leagues: list[dict[str, Any]] = []
        self.tier1_cis: set[int] = set()
        self._load()

    def _load(self) -> None:
        if self.leagues_path.exists():
            ldata = json.loads(self.leagues_path.read_text(encoding="utf-8"))
            for lg in ldata.get("tier1", []):
                entry = {**lg, "tier": 1}
                self.all_leagues.append(entry)
                for ci in lg.get("iddaa_competition_ids", []):
                    self.iddaa_ci_to_league[int(ci)] = entry
                    self.tier1_cis.add(int(ci))
            for lg in ldata.get("tier2_espn", []):
                entry = {**lg, "tier": 2}
                self.all_leagues.append(entry)
                for ci in lg.get("iddaa_competition_ids", []):
                    self.iddaa_ci_to_league[int(ci)] = entry

        if self.aliases_path.exists():
            adata = json.loads(self.aliases_path.read_text(encoding="utf-8"))
            for item in adata.get("teams", []):
                entry = TeamRegistryEntry(
                    canonical_id=item["canonical_id"],
                    display_name=item["display_name"],
                    country=item["country"].upper(),
                    category=item.get("category", "SENIOR_MEN"),
                    espn_id=str(item["espn_id"]) if item.get("espn_id") else None,
                    betradar_id=str(item["betradar_id"]) if item.get("betradar_id") else None,
                    aliases=list(item.get("aliases", [])),
                    league_keys=list(item.get("league_keys", [])),
                )
                self.teams_by_id[entry.canonical_id] = entry
                if entry.espn_id:
                    self.espn_id_to_canonical[entry.espn_id] = entry.canonical_id

                all_names = [entry.display_name, *entry.aliases]
                for alias in all_names:
                    f_key = (fold_text(alias), entry.category)
                    self.exact_fold_index.setdefault(f_key, [])
                    if entry not in self.exact_fold_index[f_key]:
                        self.exact_fold_index[f_key].append(entry)

                    n_key = (normalize_team_name(alias), entry.category)
                    self.alias_index.setdefault(n_key, [])
                    if entry not in self.alias_index[n_key]:
                        self.alias_index[n_key].append(entry)

    def lookup_league(
        self,
        competition_id: int,
        country_code: str = "",
        competition_name: str = "",
    ) -> dict[str, Any] | None:
        """Resolve an Iddaa competition by explicit ID first, then by dynamic (country, name_pattern)."""
        by_id = self.iddaa_ci_to_league.get(int(competition_id))
        if by_id is not None:
            return by_id
        if not competition_name:
            return None

        fn_comp = fold_text(competition_name)
        if any(
            bad in fn_comp
            for bad in (
                "gunluk bahis",
                "ozel",
                "kadin",
                "women",
                "u19",
                "u20",
                "u21",
                "u22",
                "u23",
                "rezerv",
            )
        ):
            return None

        cc = country_code.upper()
        for lg in self.all_leagues:
            patterns = lg.get("iddaa_name_patterns") or []
            if not patterns:
                continue
            lg_cc = str(lg.get("country") or "").upper()
            country_ok = _countries_compatible(lg_cc, cc)
            if not country_ok:
                continue
            if any(pat in fn_comp for pat in patterns):
                return lg
        return None

    def resolve_team(
        self,
        raw_name: str,
        *,
        country_code: str,
        competition_name: str = "",
        league_key: str | None = None,
        expected_category: TeamCategory | None = None,
        allow_pro_b_team: bool = False,
    ) -> tuple[TeamRegistryEntry | None, str | None]:
        """Deterministically resolve a team name; returns (entry, None) or (None, fail_reason)."""
        detected_cat = detect_category(raw_name, competition_name)
        if expected_category is not None and detected_cat != expected_category:
            return None, f"Kategori uyuşmazlığı: {detected_cat} != {expected_category}"

        country_norm = country_code.upper()
        pro_b_mode = (
            allow_pro_b_team
            and detected_cat == "RESERVE_B"
            and league_key in PRO_LEAGUES_WITH_OFFICIAL_B_TEAMS
        )

        def _filter_candidates(cands: list[TeamRegistryEntry]) -> list[TeamRegistryEntry]:
            if pro_b_mode:
                # Official pro-league B-teams ONLY match verified distinct B-team entries in that league
                cands = [
                    c
                    for c in cands
                    if league_key in c.league_keys and _is_verified_b_team_entry(c)
                ]
            else:
                # Hard category filter
                cands = [c for c in cands if c.category == detected_cat]
            if len(cands) <= 1:
                return cands
            # League key filter if known
            if league_key:
                by_lg = [c for c in cands if league_key in c.league_keys]
                if len(by_lg) == 1:
                    return by_lg
            # Country filter (unless continental/international tournament)
            if country_norm not in ("INT", "EU", "UEFA", "FIFA"):
                by_c = [c for c in cands if _countries_compatible(c.country, country_norm)]
                if by_c:
                    return by_c
            return cands

        lookup_cats = ("RESERVE_B", "SENIOR_MEN") if pro_b_mode else (detected_cat,)

        # 1. Exact folded alias match
        raw_exact: list[TeamRegistryEntry] = []
        for lc in lookup_cats:
            for e in self.exact_fold_index.get((fold_text(raw_name), lc), []):
                if e not in raw_exact:
                    raw_exact.append(e)
        exact_cands = _filter_candidates(raw_exact)
        if len(exact_cands) == 1:
            c = exact_cands[0]
            if not _countries_compatible(c.country, country_norm):
                return None, f"Ülke uyuşmazlığı: {raw_name} ({country_norm}) != {c.display_name} ({c.country})"
            return c, None
        if len(exact_cands) > 1:
            return None, f"Belirsiz çoklu eşleşme ({raw_name}): {[c.canonical_id for c in exact_cands]}"

        # 2. Normalized affix-stripped alias match
        raw_norm: list[TeamRegistryEntry] = []
        for lc in lookup_cats:
            for e in self.alias_index.get((normalize_team_name(raw_name), lc), []):
                if e not in raw_norm:
                    raw_norm.append(e)
        norm_cands = _filter_candidates(raw_norm)
        if len(norm_cands) == 1:
            c = norm_cands[0]
            if not _countries_compatible(c.country, country_norm):
                return None, f"Ülke uyuşmazlığı: {raw_name} ({country_norm}) != {c.display_name} ({c.country})"
            return c, None
        if len(norm_cands) > 1:
            return None, f"Belirsiz çoklu eşleşme ({raw_name}): {[c.canonical_id for c in norm_cands]}"

        return None, f"Takım kayıtta bulunamadı: {raw_name} ({country_norm}, {detected_cat})"

    def resolve_fixture(
        self,
        fixture: IddaaFixture,
        espn_upcoming: list[CachedMatch],
        *,
        betradar_context: dict[str, Any] | None = None,
    ) -> MatchResolutionResult:
        """Fail-closed two-source fixture verification."""
        lg_info = self.lookup_league(fixture.competition_id, fixture.country_code, fixture.competition_name)
        tier = int(lg_info["tier"]) if lg_info else 2
        league_key = lg_info["league_key"] if lg_info else None
        allow_pro_b = league_key in PRO_LEAGUES_WITH_OFFICIAL_B_TEAMS

        # Detect categories individually for home and away
        cat_h = detect_category(fixture.home_name, fixture.competition_name)
        cat_a = detect_category(fixture.away_name, fixture.competition_name)
        pro_b_pair_ok = allow_pro_b and {cat_h, cat_a} <= {"SENIOR_MEN", "RESERVE_B"}
        if cat_h != cat_a and not pro_b_pair_ok:
            return MatchResolutionResult(
                matched=False,
                tier=tier,
                league_key=league_key,
                reason=f"Ev/deplasman kategori tutarsızlığı ({cat_h} vs {cat_a})",
                diagnostic={
                    "iddaa_event_id": fixture.event_id,
                    "home": fixture.home_name,
                    "away": fixture.away_name,
                    "competition": fixture.competition_name,
                },
            )

        home_entry, h_err = self.resolve_team(
            fixture.home_name,
            country_code=fixture.country_code,
            competition_name=fixture.competition_name,
            league_key=league_key,
            expected_category=cat_h,
            allow_pro_b_team=allow_pro_b,
        )
        away_entry, a_err = self.resolve_team(
            fixture.away_name,
            country_code=fixture.country_code,
            competition_name=fixture.competition_name,
            league_key=league_key,
            expected_category=cat_a,
            allow_pro_b_team=allow_pro_b,
        )

        if not home_entry or not away_entry:
            return MatchResolutionResult(
                matched=False,
                tier=tier,
                league_key=league_key,
                reason="; ".join(x for x in (h_err, a_err) if x),
                diagnostic={
                    "iddaa_event_id": fixture.event_id,
                    "competition_id": fixture.competition_id,
                    "competition_name": fixture.competition_name,
                    "country_code": fixture.country_code,
                    "home": fixture.home_name,
                    "away": fixture.away_name,
                    "kickoff_utc": fixture.kickoff_utc.isoformat(),
                },
            )

        if home_entry.canonical_id == away_entry.canonical_id:
            return MatchResolutionResult(
                matched=False,
                tier=tier,
                league_key=league_key,
                reason="Ev sahibi ve deplasman aynı takıma eşleşti",
                diagnostic={"iddaa_event_id": fixture.event_id},
            )

        # Cross-verify against independent ESPN upcoming fixture (strict ±15 min UTC kickoff window)
        espn_matches: list[CachedMatch] = []
        for em in espn_upcoming:
            if pro_b_pair_ok:
                if em.category not in ("SENIOR_MEN", "RESERVE_B"):
                    continue
            elif em.category != cat_h:
                continue
            eh_canon = self.espn_id_to_canonical.get(em.home_team_id.replace("espn:", ""))
            ea_canon = self.espn_id_to_canonical.get(em.away_team_id.replace("espn:", ""))
            if eh_canon == home_entry.canonical_id and ea_canon == away_entry.canonical_id:
                diff = abs((em.kickoff_utc - fixture.kickoff_utc).total_seconds())
                if diff <= MAX_KICKOFF_DIFF_SECONDS:
                    espn_matches.append(em)

        if len(espn_matches) == 1:
            return MatchResolutionResult(
                matched=True,
                home_canonical_id=home_entry.canonical_id,
                away_canonical_id=away_entry.canonical_id,
                espn_match_id=espn_matches[0].match_id,
                league_key=league_key or espn_matches[0].league_key,
                tier=tier,
            )

        if len(espn_matches) > 1:
            return MatchResolutionResult(
                matched=False,
                tier=tier,
                league_key=league_key,
                reason="ESPN tarafında birden fazla aday maç eşleşti",
                diagnostic={
                    "iddaa_event_id": fixture.event_id,
                    "candidates": [m.match_id for m in espn_matches],
                },
            )

        # Special verified path for leagues without ESPN slug (e.g., Türkiye Kupası ci=1983)
        # where BOTH teams are verified in team_aliases.json AND BetRadar match-card confirms event identity.
        if lg_info and lg_info.get("cross_verify_via_betradar_and_aliases") and betradar_context:
            if betradar_context.get("betradar_home_id") and betradar_context.get("betradar_away_id"):
                return MatchResolutionResult(
                    matched=True,
                    home_canonical_id=home_entry.canonical_id,
                    away_canonical_id=away_entry.canonical_id,
                    espn_match_id=None,
                    league_key=league_key,
                    tier=tier,
                )

        # Check if there was a kickoff time mismatch outside ±15 min for diagnostic clarity
        time_mismatch = None
        for em in espn_upcoming:
            eh_canon = self.espn_id_to_canonical.get(em.home_team_id.replace("espn:", ""))
            ea_canon = self.espn_id_to_canonical.get(em.away_team_id.replace("espn:", ""))
            if eh_canon == home_entry.canonical_id and ea_canon == away_entry.canonical_id:
                diff_min = abs((em.kickoff_utc - fixture.kickoff_utc).total_seconds()) / 60.0
                time_mismatch = f"Başlama saati farkı {diff_min:.1f} dk (>15 dk tolerans)"
                break

        return MatchResolutionResult(
            matched=False,
            tier=tier,
            league_key=league_key,
            reason=time_mismatch or "İkinci kaynakta (ESPN) ±15 dk içinde eşleşen fikstür bulunamadı",
            diagnostic={
                "iddaa_event_id": fixture.event_id,
                "competition_id": fixture.competition_id,
                "competition_name": fixture.competition_name,
                "home": fixture.home_name,
                "away": fixture.away_name,
                "home_canonical_id": home_entry.canonical_id,
                "away_canonical_id": away_entry.canonical_id,
                "kickoff_utc": fixture.kickoff_utc.isoformat(),
            },
        )
