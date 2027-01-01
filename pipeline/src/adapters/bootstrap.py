"""Active-season (2026-27) bootstrap & permanent cache manager.

1. Seeds & live-verifies 100% of active-season Tier 1 (plus mapped Tier 2) teams
   into data/registry/team_aliases.json with Turkish iddaa abbreviations.
2. Fetches active-season official matches from ESPN into diffable per-league JSONL files
   under data/cache/matches/{league_key}_2026_27.jsonl.
3. Incrementally backfills verified box-scores for completed matches without ever
   re-fetching a match that already has cached box-scores.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from src.adapters.provider_espn import EspnStatsProvider
from src.resolution.normalizer import fold_text
from src.verify.schemas import CachedMatch

ROOT = Path(__file__).resolve().parents[3]
REGISTRY_DIR = ROOT / "data" / "registry"
CACHE_DIR = ROOT / "data" / "cache"
MATCHES_CACHE_DIR = CACHE_DIR / "matches"

# Known Turkish iddaa.com abbreviations & local spellings for Tier 1 + major Tier 2 clubs
CURATED_IDDAA_ALIASES: dict[str, list[str]] = {
    "galatasaray": ["G.Saray", "Galatasaray", "Galatasaray SK"],
    "fenerbahce": ["F.Bahçe", "Fenerbahçe", "Fenerbahce"],
    "besiktas": ["Beşiktaş", "BJK", "Besiktas"],
    "trabzonspor": ["Trabzonspor", "Trabzon"],
    "istanbul basaksehir": ["Başakşehir", "B.Şehir", "İst. Başakşehir", "Rams Başakşehir", "Basaksehir"],
    "caykur rizespor": ["Ç.Rizespor", "Rizespor", "Çaykur Rizespor"],
    "gaziantep fk": ["Gaziantep FK", "Gaziantep"],
    "kasimpasa": ["Kasımpaşa", "Kasimpasa"],
    "goztepe": ["Göztepe", "Goztepe"],
    "alanyaspor": ["Alanyaspor", "Alanya"],
    "antalyaspor": ["Antalyaspor", "Antalya"],
    "konyaspor": ["Konyaspor", "Konya"],
    "samsunspor": ["Samsunspor", "Samsun"],
    "kayserispor": ["Kayserispor", "Kayseri"],
    "eyupspor": ["Eyüpspor", "Eyüp"],
    "kocaelispor": ["Kocaelispor", "Kocaeli"],
    "genclerbirligi": ["Gençlerbirliği", "G.Birliği"],
    "fatih karagumruk": ["F.Karagümrük", "Karagümrük"],
    "amed sfk": ["Amedspor", "Amed SFK", "Amed Sportif"],
    "erzurum bb": ["Erzurumspor", "Erzurumspor FK", "Erzurum BB"],
    "manchester united": ["Man. Utd", "Man Utd", "Manchester Utd", "M.United"],
    "manchester city": ["Man. City", "Man City", "M.City"],
    "nottingham forest": ["Nottm Forest", "N.Forest", "Nottingham"],
    "tottenham hotspur": ["Tottenham", "Spurs"],
    "wolverhampton wanderers": ["Wolverhampton", "Wolves"],
    "brighton hove albion": ["Brighton", "Brighton & Hove Albion"],
    "west ham united": ["West Ham", "West Ham Utd"],
    "newcastle united": ["Newcastle", "Newcastle Utd"],
    "crystal palace": ["Crystal Palace", "C.Palace"],
    "afc bournemouth": ["Bournemouth"],
    "aston villa": ["Aston Villa", "A.Villa"],
    "leicester city": ["Leicester"],
    "ipswich town": ["Ipswich"],
    "leeds united": ["Leeds Utd", "Leeds"],
    "sheffield united": ["Sheffield Utd", "Sheff Utd"],
    "west bromwich albion": ["West Bromwich", "West Brom", "WBA"],
    "queens park rangers": ["QPR"],
    "blackburn rovers": ["Blackburn"],
    "bolton wanderers": ["Bolton"],
    "preston north end": ["Preston"],
    "atletico madrid": ["A.Madrid", "Atletico Madrid", "Atl. Madrid", "Atlético Madrid"],
    "athletic club": ["Ath. Bilbao", "Athletic Bilbao", "Bilbao"],
    "real sociedad": ["R.Sociedad", "Real Sociedad"],
    "real betis": ["Real Betis", "Betis"],
    "real madrid": ["Real Madrid", "R.Madrid"],
    "barcelona": ["Barcelona", "Barca"],
    "rayo vallecano": ["Rayo Vallecano", "Vallecano"],
    "celta vigo": ["Celta Vigo", "Celta"],
    "deportivo alaves": ["Alaves", "Alavés"],
    "espanyol": ["Espanyol"],
    "inter": ["Inter", "İnter", "Inter Milan"],
    "internazionale": ["Inter", "İnter", "Inter Milan", "FC Internazionale"],
    "ac milan": ["Milan", "AC Milan"],
    "juventus": ["Juventus", "Juve"],
    "napoli": ["Napoli"],
    "as roma": ["Roma", "AS Roma"],
    "lazio": ["Lazio"],
    "atalanta": ["Atalanta"],
    "fiorentina": ["Fiorentina"],
    "hellas verona": ["Verona", "Hellas Verona"],
    "bayern munich": ["Bayern Münih", "B.Münih", "Bayern Munich"],
    "borussia dortmund": ["B.Dortmund", "Dortmund"],
    "bayer leverkusen": ["B.Leverkusen", "Leverkusen"],
    "rb leipzig": ["Leipzig", "RB Leipzig"],
    "eintracht frankfurt": ["E.Frankfurt", "Frankfurt"],
    "borussia monchengladbach": ["M'gladbach", "Mönchengladbach", "B.Mönchengladbach"],
    "vfb stuttgart": ["Stuttgart"],
    "sc freiburg": ["Freiburg"],
    "werder bremen": ["W.Bremen", "Werder Bremen"],
    "tsg hoffenheim": ["Hoffenheim"],
    "1 fc union berlin": ["Union Berlin"],
    "vfl wolfsburg": ["Wolfsburg"],
    "1 fsv mainz 05": ["Mainz", "Mainz 05"],
    "fc augsburg": ["Augsburg"],
    "fc st pauli": ["St. Pauli", "St Pauli"],
    "paris saint germain": ["PSG", "Paris SG", "Paris Saint-Germain"],
    "olympique marseille": ["Marsilya", "Marseille", "O.Marsilya"],
    "marseille": ["Marsilya", "Marseille", "O.Marsilya", "Olympique Marseille", "Olympique de Marseille"],
    "olympique lyonnais": ["Lyon", "O.Lyon"],
    "as monaco": ["Monaco"],
    "lille": ["Lille", "LOSC Lille"],
    "ogc nice": ["Nice"],
    "rc lens": ["Lens"],
    "stade rennais": ["Rennes"],
    "stade brestois 29": ["Brest"],
    "ajax": ["Ajax", "Ajax Amsterdam"],
    "psv eindhoven": ["PSV", "PSV Eindhoven"],
    "feyenoord": ["Feyenoord"],
    "az alkmaar": ["AZ Alkmaar", "AZ"],
    "fc twente": ["Twente"],
    "fc utrecht": ["Utrecht"],
    "sporting cp": ["Sp. Lizbon", "Sporting Lizbon", "Sporting CP", "Sporting"],
    "benfica": ["Benfica", "SL Benfica"],
    "fc porto": ["Porto", "FC Porto"],
    "braga": ["Braga", "SC Braga"],
    "vitoria guimaraes": ["Vit. Guimaraes", "Vitoria Guimaraes", "Guimaraes"],
    "vitoria de guimaraes": ["Vitoria Guimaraes", "Vit. Guimaraes", "Guimaraes", "Vitória SC"],
    "academico de viseu": ["A. de Viseu", "Academico Viseu", "Academico de Viseu"],
    "estrela": ["CF Estrela", "Estrela Amadora", "CF Estrela da Amadora"],
    "celtic": ["Celtic"],
    "rangers": ["Rangers", "Glasgow Rangers"],
    "club brugge": ["Club Brugge", "C.Brugge"],
    "anderlecht": ["Anderlecht"],
    "union saint gilloise": ["Union SG", "St. Gilloise", "Royale Union SG", "Union Saint Gilloise"],
    "union st gilloise": ["Union Saint Gilloise", "Union SG", "St. Gilloise", "Royale Union SG"],
    "sint truidense": ["St. Truidense", "Sint-Truiden", "STVV"],
    "racing genk": ["KRC Genk", "Genk"],
    "kv mechelen": ["Mechelen", "KV Mechelen"],
    "waasland beveren": ["SK Beveren", "Beveren", "Waasland-Beveren"],
    "zulte waregem": ["Zulte Waregem", "SV Zulte Waregem"],
    "raal la louviere": ["RAAL La Louviere", "La Louviere"],
    "c d nacional": ["N. Madeira", "Nacional", "Nacional Madeira", "CD Nacional"],
    "southend united": ["Southend", "Southend Utd"],
    "palermo": ["US Palermo", "Palermo"],
    "catanzaro": ["US Catanzaro 1929", "US Catanzaro", "Catanzaro"],
    "mantova": ["Mantova 1911", "Mantova"],
    "carrarese": ["Carrarese Calcio 1908", "Carrarese Calcio", "Carrarese"],
    "arezzo": ["SS Arezzo", "Arezzo"],
    "vicenza": ["LR Vicenza Virtus", "LR Vicenza", "Vicenza"],
    "sudtirol": ["FC Sudtirol", "Südtirol", "Sudtirol"],
    "virtus entella": ["Virtus Entella", "Entella"],
    "central coast mariners fc": ["C Mariners", "Central Coast Mariners", "CC Mariners"],
    "al kholood": ["AL Khlood", "Al Khlood", "Al-Kholood", "Al Kholood"],
    "estoril": ["Estoril Praia", "GD Estoril Praia", "Estoril"],
    "alverca": ["Alverca FC", "FC Alverca", "Alverca"],
    "racing santander": ["Santander", "R.Santander", "Racing Santander"],
    "sporting gijon": ["S.Gijon", "Sp. Gijon", "Sporting Gijon"],
    "deportivo": ["Deportivo La Coruna", "Dep. La Coruna", "RC Deportivo", "La Coruna"],
    "cd sabadell": ["CE Sabadell FC", "CE Sabadell", "Sabadell"],
    "eldense": ["Club Deportivo Eldense", "CD Eldense", "Eldense"],
    "ceuta": ["AD Ceuta", "AD Ceuta FC", "Ceuta"],
    "real sociedad ii": ["Real Sociedad B", "R.Sociedad B", "Real Sociedad II"],
    "rc celta fortuna": ["Celta Vigo B", "Celta B", "RC Celta Fortuna", "Celta Fortuna"],
    "oxford united": ["Oxford", "Oxford Utd", "Oxford United"],
    "fleetwood town": ["Fleetwood", "Fleetwood Town"],
    "wellington phoenix": ["Wellington P", "Wellington P.", "Wellington Phoenix"],
    "newcastle jets": ["Newcastle United Jets", "Newcastle Jets"],
    "western sydney wanderers fc": ["W. Sydney", "Western Sydney Wanderers", "WS Wanderers"],
    "adelaide united fc": ["Adelaide United", "Adelaide Utd"],
    "melbourne city fc": ["Melbourne City"],
    "al ahli": ["Ahli Saudi", "Al-Ahli", "Al Ahli Saudi", "Al Ahli SFC", "AL Ahli Saudi FC"],
    "al diriyah": ["AL Draih", "Al Draih", "Al-Diriyah", "Al Diriyah"],
    "al shabab": ["AL Shabab FC (KSA)", "Al Shabab (KSA)", "Al-Shabab", "Al Shabab FC"],
    "al qadsiah": ["AL Qadisiyah FC", "Al Qadisiyah", "Al-Qadsiah", "Al Qadsiah FC"],
    "al khaleej": ["AL Khaleej Saihat FC", "Al Khaleej Saihat", "Al-Khaleej", "Al Khaleej FC"],
    "al hilal": ["Hilal Saudi", "Al-Hilal", "AL Hilal SFC", "Al Hilal Saudi"],
    "al nassr": ["Nassr Saudi", "Al-Nassr", "AL Nassr FC", "Al Nassr Riyadh"],
    "al ittihad": ["Ittihad Saudi", "Al-Ittihad", "AL Ittihad Jeddah", "Al Ittihad Club"],
    "al taawoun": ["AL Taawoun", "Al-Taawoun", "Al Taawoun FC"],
    "al ettifaq": ["AL Ettifaq", "Al-Ettifaq", "Ettifaq FC"],
    "al fateh": ["AL Fateh", "Al-Fateh", "Al Fateh SC"],
    "al fayha": ["AL Fayha", "Al-Fayha", "Al Fayha FC"],
    "al riyadh": ["AL Riyadh", "Al-Riyadh", "Al Riyadh SC"],
    "al hazem": ["AL Hazem", "Al-Hazem", "Al Hazm"],
    "partick thistle": ["P. Thistle", "Partick Thistle", "Partick"],
    "greenock morton": ["G. Morton", "Greenock Morton", "Morton"],
    "inverness caledonian thistle": ["Inverness", "Inverness CT", "Inverness Caledonian"],
    "clermont foot": ["Clermont", "Clermont Foot", "Clermont Foot 63"],
    "rodez aveyron": ["Rodez AF", "Rodez", "Rodez Aveyron"],
    "dijon fco": ["Dijon", "Dijon FCO"],
}


def apply_curated_aliases_to_registry(aliases_path: Path | None = None) -> int:
    """Deterministically merge CURATED_IDDAA_ALIASES into team_aliases.json without HTTP calls."""
    path = aliases_path or (REGISTRY_DIR / "team_aliases.json")
    if not path.exists():
        return 0
    payload = json.loads(path.read_text(encoding="utf-8"))
    added = 0
    for rec in payload.get("teams", []):
        folded_disp = fold_text(str(rec.get("display_name", "")))
        curated = CURATED_IDDAA_ALIASES.get(folded_disp)
        if not curated:
            continue
        aliases = list(rec.get("aliases", []))
        for a in curated:
            a_clean = a.strip()
            if a_clean and a_clean not in aliases:
                aliases.append(a_clean)
                added += 1
        rec["aliases"] = aliases
    if added > 0:
        payload["updated_at_utc"] = datetime.now(timezone.utc).isoformat()
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    return added


def make_canonical_id(country: str, espn_id: str, display_name: str) -> str:
    slug = fold_text(display_name).replace(" ", "_")
    return f"{country.lower()}_{slug}_{espn_id}"


def load_cached_matches(league_key: str) -> dict[str, CachedMatch]:
    path = MATCHES_CACHE_DIR / f"{league_key}_2026_27.jsonl"
    result: dict[str, CachedMatch] = {}
    if not path.exists():
        return result
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        m = CachedMatch.model_validate_json(line)
        result[m.match_id] = m
    return result


def save_cached_matches(league_key: str, matches_map: dict[str, CachedMatch]) -> Path:
    MATCHES_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = MATCHES_CACHE_DIR / f"{league_key}_2026_27.jsonl"
    ordered = sorted(matches_map.values(), key=lambda m: (m.kickoff_utc, m.match_id))
    lines = [m.model_dump_json() for m in ordered]
    tmp = path.with_suffix(".jsonl.tmp")
    tmp.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    tmp.replace(path)
    return path


def load_all_cached_matches() -> list[CachedMatch]:
    if not MATCHES_CACHE_DIR.exists():
        return []
    out: list[CachedMatch] = []
    for path in sorted(MATCHES_CACHE_DIR.glob("*_2026_27.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                out.append(CachedMatch.model_validate_json(line))
    out.sort(key=lambda m: (m.kickoff_utc, m.match_id))
    return out


async def seed_team_aliases(provider: EspnStatsProvider) -> dict[str, Any]:
    """Live-verify and write 100% of active-season Tier 1 + mapped Tier 2 teams to team_aliases.json."""
    leagues_cfg = json.loads((REGISTRY_DIR / "tier1_leagues.json").read_text(encoding="utf-8"))
    all_leagues = leagues_cfg.get("tier1", []) + leagues_cfg.get("tier2_espn", [])

    # Preserve any existing manual aliases (e.g. mobile edits in team_aliases.json)
    aliases_path = REGISTRY_DIR / "team_aliases.json"
    existing_by_espn: dict[str, dict[str, Any]] = {}
    if aliases_path.exists():
        old = json.loads(aliases_path.read_text(encoding="utf-8"))
        for t in old.get("teams", []):
            if t.get("espn_id"):
                existing_by_espn[str(t["espn_id"])] = t

    teams_by_espn: dict[str, dict[str, Any]] = dict(existing_by_espn)

    for lg in all_leagues:
        slug = lg.get("espn_slug")
        if not slug:
            continue
        try:
            fetched = await provider.fetch_league_teams(slug)
        except Exception:
            continue
        lg_key = lg["league_key"]
        country = lg["country"]

        for t in fetched:
            eid = str(t["espn_id"])
            disp = t["display_name"]
            if eid in teams_by_espn:
                rec = teams_by_espn[eid]
                if lg_key not in rec["league_keys"]:
                    rec["league_keys"].append(lg_key)
                # Prefer non-INT club country over INT continental tournament
                if rec["country"] == "INT" and country != "INT":
                    rec["country"] = country
            else:
                rec = {
                    "canonical_id": make_canonical_id(country, eid, disp),
                    "display_name": disp,
                    "country": country,
                    "category": "SENIOR_MEN",
                    "espn_id": eid,
                    "betradar_id": None,
                    "league_keys": [lg_key],
                    "aliases": [],
                }
                teams_by_espn[eid] = rec

            # Merge official names + curated iddaa abbreviations
            candidate_aliases = [disp, t.get("short_name", ""), t.get("name", "")]
            folded_disp = fold_text(disp)
            if folded_disp in CURATED_IDDAA_ALIASES:
                candidate_aliases.extend(CURATED_IDDAA_ALIASES[folded_disp])
            for a in candidate_aliases:
                a_clean = a.strip()
                if a_clean and a_clean not in rec["aliases"]:
                    rec["aliases"].append(a_clean)

    # Sort deterministically for clean git diffs
    ordered = sorted(teams_by_espn.values(), key=lambda x: (x["country"], x["display_name"]))
    payload = {
        "active_season": "2026-27",
        "updated_at_utc": datetime.now(timezone.utc).isoformat(),
        "team_count": len(ordered),
        "teams": ordered,
    }
    aliases_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


def _month_windows(start_dt: datetime, end_dt: datetime) -> list[tuple[str, str]]:
    windows: list[tuple[str, str]] = []
    cur = start_dt
    while cur <= end_dt:
        nxt = min(cur + timedelta(days=27), end_dt)
        windows.append((cur.strftime("%Y%m%d"), nxt.strftime("%Y%m%d")))
        cur = nxt + timedelta(days=1)
    return windows


async def bootstrap_active_season(
    *,
    include_tier2: bool = True,
    max_boxscore_fetches: int = 180,
    lookback_days: int | None = None,
) -> dict[str, Any]:
    """Bootstrap/update active-season 2026-27 matches and box-scores into data/cache/."""
    provider = EspnStatsProvider()
    aliases_payload = await seed_team_aliases(provider)

    leagues_cfg = json.loads((REGISTRY_DIR / "tier1_leagues.json").read_text(encoding="utf-8"))
    target_leagues = list(leagues_cfg.get("tier1", []))
    if include_tier2:
        target_leagues.extend(leagues_cfg.get("tier2_espn", []))

    now_utc = datetime.now(timezone.utc)
    # Build team_ids index by league_key from seeded aliases so we avoid redundant /teams calls
    tids_by_league: dict[str, list[str]] = {}
    for t in aliases_payload.get("teams", []):
        eid = t.get("espn_id")
        if not eid:
            continue
        for lk in t.get("league_keys", []):
            tids_by_league.setdefault(lk, []).append(str(eid))

    # Daily dates window for upcoming fixtures + yesterday's results (single-day scoreboard calls)
    if lookback_days is not None:
        day_range = [(now_utc + timedelta(days=d)).strftime("%Y%m%d") for d in range(-lookback_days, 8)]
    else:
        day_range = [(now_utc + timedelta(days=d)).strftime("%Y%m%d") for d in range(-2, 8)]

    total_matches_cached = 0
    boxscores_fetched = 0

    for lg in target_leagues:
        slug = lg.get("espn_slug")
        if not slug:
            continue
        lg_key = lg["league_key"]
        existing = load_cached_matches(lg_key)

        batches: list[CachedMatch] = []
        if lookback_days is None or not existing:
            # Full active-season fetch via team schedules (1 request per team, concurrent)
            # Also auto-populates any newly added league that does not yet have a cache file
            try:
                batches.extend(
                    await provider.fetch_season_matches(
                        league_key=lg_key,
                        league_slug=slug,
                        country=lg["country"],
                        competition_type=lg["competition_type"],
                        team_ids=tids_by_league.get(lg_key),
                    )
                )
            except Exception:
                pass
        # Also pull upcoming + recent daily scoreboards (ensures scheduled fixtures within 7d are fresh)
        try:
            batches.extend(
                await provider.fetch_scoreboard_dates(
                    league_key=lg_key,
                    league_slug=slug,
                    country=lg["country"],
                    competition_type=lg["competition_type"],
                    dates_yyyymmdd=day_range,
                )
            )
        except Exception:
            pass

        for m in batches:
            prev = existing.get(m.match_id)
            if prev is not None:
                upd: dict[str, Any] = {
                    "home_stats": m.home_stats if m.home_stats is not None else prev.home_stats,
                    "away_stats": m.away_stats if m.away_stats is not None else prev.away_stats,
                }
                if m.status == "FINISHED":
                    upd["ft_home"] = m.ft_home if m.ft_home is not None else prev.ft_home
                    upd["ft_away"] = m.ft_away if m.ft_away is not None else prev.ft_away
                    upd["ht_home"] = m.ht_home if m.ht_home is not None else prev.ht_home
                    upd["ht_away"] = m.ht_away if m.ht_away is not None else prev.ht_away
                m = m.model_copy(update=upd)
            existing[m.match_id] = m

        # Backfill missing box-scores & recent HT scores for most recent finished matches
        if boxscores_fetched < max_boxscore_fetches:
            recent_cutoff = now_utc - timedelta(days=7)
            need_bs = [
                m
                for m in existing.values()
                if m.status == "FINISHED"
                and m.is_official
                and not m.is_awarded
                and not m.is_abandoned
                and (
                    m.ft_home is None
                    or m.ft_away is None
                    or (m.kickoff_utc >= recent_cutoff and (m.ht_home is None or m.ht_away is None))
                    or m.home_stats is None
                    or m.away_stats is None
                )
            ]
            # Prioritize: 1) missing 90m FT, 2) recent matches missing HT, 3) newest box-scores
            need_bs.sort(
                key=lambda x: (
                    x.ft_home is not None and x.ft_away is not None,
                    not (x.kickoff_utc >= recent_cutoff and (x.ht_home is None or x.ht_away is None)),
                    -x.kickoff_utc.timestamp(),
                )
            )
            # Fair per-league cap so earlier leagues never starve later leagues (e.g. por.1) during refresh
            per_league_cap = min(6 if lookback_days is not None else 25, max_boxscore_fetches - boxscores_fetched)
            sem = asyncio.Semaphore(6)

            async def _fetch_bs(match: CachedMatch) -> None:
                nonlocal boxscores_fetched
                async with sem:
                    try:
                        espn_eid = match.provenance.source_id
                        hs, as_, meta = await provider.fetch_match_boxscore(slug, espn_eid)
                        updates: dict[str, Any] = {}
                        if hs is not None:
                            updates["home_stats"] = hs
                        if as_ is not None:
                            updates["away_stats"] = as_
                        for k in ("ft_home", "ft_away", "ht_home", "ht_away", "et_home", "et_away", "pen_home", "pen_away"):
                            if meta.get(k) is not None:
                                updates[k] = meta[k]
                        if "neutral_site" in meta:
                            updates["is_neutral_venue"] = bool(meta["neutral_site"])
                        if updates:
                            existing[match.match_id] = match.model_copy(update=updates)
                        boxscores_fetched += 1
                    except Exception:
                        pass

            if per_league_cap > 0 and need_bs:
                await asyncio.gather(*(_fetch_bs(m) for m in need_bs[:per_league_cap]))

        save_cached_matches(lg_key, existing)
        total_matches_cached += len(existing)

    return {
        "teams_seeded": aliases_payload["team_count"],
        "total_matches_cached": total_matches_cached,
        "boxscores_fetched_this_run": boxscores_fetched,
        "http_requests": len(provider.http_log),
    }


if __name__ == "__main__":
    res = asyncio.run(bootstrap_active_season(include_tier2=True, max_boxscore_fetches=220))
    print("Bootstrap complete:", json.dumps(res, ensure_ascii=False))
