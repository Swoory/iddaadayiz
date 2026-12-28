"""Independent ESPN StatsProvider adapter (zero API key, active-season 2026-27).

Strictly enforces the 90-minute FT rule:
- Uses linescores[0] + linescores[1] whenever extra time / penalties occurred.
- Keeps ET and penalty scores strictly separate from ft_home / ft_away.
- Excludes friendlies, awarded/forfeit, and abandoned matches via status flags.
- Leaves unavailable box-score metrics as None (never 0).
"""

from __future__ import annotations

import asyncio
import hashlib
from datetime import datetime, timezone
from typing import Any

import httpx

from src.adapters.stats_base import StatsProvider
from src.resolution.normalizer import detect_category
from src.verify.schemas import BoxScoreStats, CachedMatch, CompetitionType, MatchStatus, Provenance

ESPN_BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "application/json",
}


def _parse_int(val: Any) -> int | None:
    if val is None or val == "":
        return None
    try:
        return int(round(float(val)))
    except (ValueError, TypeError):
        return None


def _parse_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        return float(val)
    except (ValueError, TypeError):
        return None


def _map_espn_status(status_type: dict[str, Any]) -> tuple[MatchStatus, bool, bool]:
    name = str(status_type.get("name") or "").upper()
    detail = str(status_type.get("detail") or "").upper()
    completed = bool(status_type.get("completed", False))
    if "POSTPONED" in name:
        return "POSTPONED", False, False
    if "CANCEL" in name:
        return "CANCELLED", False, False
    if "ABANDON" in name or "SUSPEND" in name:
        return "ABANDONED", False, True
    if "FORFEIT" in name or "AWARD" in name or "WALKOVER" in detail:
        return "AWARDED", True, False
    if completed or "FULL_TIME" in name or "FINAL" in name:
        return "FINISHED", False, False
    if str(status_type.get("state") or "") == "in":
        return "IN_PLAY", False, False
    return "SCHEDULED", False, False


def parse_espn_90min_scores(
    competitor: dict[str, Any], status_type: dict[str, Any]
) -> tuple[int | None, int | None, int | None, int | None]:
    """Return (ft_90m, ht, et, pen) strictly separating 90-minute regular time from ET/Pen."""
    linescores = competitor.get("linescores") or []
    detail = str(status_type.get("detail") or "").upper()
    short_det = str(status_type.get("shortDetail") or "").upper()
    desc = str(status_type.get("description") or "").upper()
    name = str(status_type.get("name") or "").upper()
    raw_sc = competitor.get("score")
    if isinstance(raw_sc, dict):
        total_score = _parse_int(raw_sc.get("value") if "value" in raw_sc else raw_sc.get("displayValue"))
    else:
        total_score = _parse_int(raw_sc)

    ht: int | None = None
    ft_90: int | None = None
    et: int | None = None
    pen: int | None = _parse_int(competitor.get("shootoutScore"))

    if len(linescores) >= 2:
        h1 = _parse_int(linescores[0].get("value") if "value" in linescores[0] else linescores[0].get("displayValue"))
        h2 = _parse_int(linescores[1].get("value") if "value" in linescores[1] else linescores[1].get("displayValue"))
        if h1 is not None and h2 is not None:
            ht = h1
            ft_90 = h1 + h2
            if len(linescores) >= 3:
                et_parts = [
                    _parse_int(ls.get("value") if "value" in ls else ls.get("displayValue")) or 0
                    for ls in linescores[2:]
                ]
                et = sum(et_parts)
    elif len(linescores) == 1:
        ht = _parse_int(linescores[0].get("value") if "value" in linescores[0] else linescores[0].get("displayValue"))

    is_et_match = (
        ("AET" in detail)
        or ("PEN" in detail)
        or ("AFTER EXTRA" in detail)
        or ("AET" in short_det)
        or ("PEN" in short_det)
        or ("EXTRA" in name)
        or ("SHOOTOUT" in name)
        or ("PEN" in name)
        or ("EXTRA TIME" in desc)
        or ("PENALT" in desc)
        or (et is not None and et > 0)
        or (pen is not None)
    )
    if ft_90 is None:
        if is_et_match and total_score is not None:
            # Without linescores in an ET/PEN match, we cannot verify 90-min FT score cleanly
            ft_90 = None
        else:
            ft_90 = total_score

    return ft_90, ht, et, pen


def derive_ht_scores_from_goal_events(
    events_or_details: list[dict[str, Any]],
    *,
    home_team_id: str | None,
    away_team_id: str | None,
    ft_home: int | None,
    ft_away: int | None,
) -> tuple[int | None, int | None]:
    """Fail-closed 1st-half score derivation from ESPN scoringPlay details/keyEvents.

    Only returns (ht_home, ht_away) when 90-minute goal counts per team strictly equal
    (ft_home, ft_away), guaranteeing 100% accuracy and zero false half-time scores.
    """
    if ft_home is None or ft_away is None or not home_team_id or not away_team_id:
        return None, None
    if ft_home == 0 and ft_away == 0:
        return 0, 0

    g90_h = g90_a = 0
    g1h_h = g1h_a = 0

    for item in events_or_details:
        if not bool(item.get("scoringPlay")) or bool(item.get("shootout")):
            continue

        period_num = _parse_int((item.get("period") or {}).get("number"))
        clk_str = str((item.get("clock") or {}).get("displayValue") or "")
        base_min = _parse_int(clk_str.split("'")[0].split("+")[0]) if clk_str else None

        # Ignore extra-time goals (> 90m or period > 2)
        if (period_num is not None and period_num > 2) or (
            period_num is None and base_min is not None and base_min > 90
        ):
            continue

        tid = str((item.get("team") or {}).get("id") or "")
        if tid != home_team_id and tid != away_team_id:
            return None, None

        is_first_half = (
            (period_num == 1)
            if period_num is not None
            else (base_min is not None and base_min <= 45)
        )
        if period_num is None and base_min is None:
            return None, None

        if tid == home_team_id:
            g90_h += 1
            if is_first_half:
                g1h_h += 1
        else:
            g90_a += 1
            if is_first_half:
                g1h_a += 1

    if g90_h == ft_home and g90_a == ft_away:
        return g1h_h, g1h_a
    return None, None


def parse_espn_boxscore_team(stats_list: list[dict[str, Any]], early_red: bool | None = None) -> BoxScoreStats:
    by_name: dict[str, str] = {}
    for item in stats_list:
        n = str(item.get("name") or "")
        v = item.get("displayValue")
        if n and v is not None:
            by_name[n] = str(v)

    pass_pct = _parse_float(by_name.get("passPct"))
    if pass_pct is not None and pass_pct <= 1.0:
        pass_pct = round(pass_pct * 100.0, 1)

    return BoxScoreStats(
        xg=None,  # ESPN does not publish verified xG -> strictly None
        shots=_parse_int(by_name.get("totalShots")),
        shots_on_target=_parse_int(by_name.get("shotsOnTarget")),
        shots_inside_box=None,
        possession_pct=_parse_float(by_name.get("possessionPct")),
        pass_accuracy_pct=pass_pct,
        big_chances=None,
        corners=_parse_int(by_name.get("wonCorners")),
        ht_corners=None,
        yellow_cards=_parse_int(by_name.get("yellowCards")),
        red_cards=_parse_int(by_name.get("redCards")),
        fouls=_parse_int(by_name.get("foulsCommitted")),
        offsides=_parse_int(by_name.get("offsides")),
        penalties=_parse_int(by_name.get("penaltyKickShots")),
        early_red_card=early_red,
    )


class EspnStatsProvider(StatsProvider):
    source_name = "espn"

    def __init__(self) -> None:
        self.http_log: list[dict[str, Any]] = []

    async def _get_json(self, client: httpx.AsyncClient, url: str) -> tuple[dict[str, Any], str]:
        last_err: Exception | None = None
        for attempt in range(3):
            try:
                resp = await client.get(url, headers=HEADERS, timeout=20.0)
                raw = resp.content
                sha = hashlib.sha256(raw).hexdigest()
                self.http_log.append(
                    {"url": url, "status": resp.status_code, "sha256": sha, "bytes": len(raw)}
                )
                resp.raise_for_status()
                return resp.json(), sha
            except Exception as exc:
                last_err = exc
                await asyncio.sleep(0.6 * (attempt + 1))
        raise RuntimeError(f"ESPN request failed for {url}: {last_err}")

    async def fetch_league_teams(self, league_slug: str) -> list[dict[str, Any]]:
        async with httpx.AsyncClient(follow_redirects=True) as client:
            data, _ = await self._get_json(client, f"{ESPN_BASE}/{league_slug}/teams")
            teams_raw = (
                data.get("sports", [{}])[0]
                .get("leagues", [{}])[0]
                .get("teams", [])
            )
            results: list[dict[str, Any]] = []
            for entry in teams_raw:
                t = entry.get("team", {})
                if not t.get("id") or not t.get("displayName"):
                    continue
                results.append(
                    {
                        "espn_id": str(t["id"]),
                        "display_name": str(t["displayName"]).strip(),
                        "short_name": str(t.get("shortDisplayName") or "").strip(),
                        "abbreviation": str(t.get("abbreviation") or "").strip(),
                        "name": str(t.get("name") or "").strip(),
                    }
                )
            return results

    def _parse_event_list(
        self,
        events: list[dict[str, Any]],
        *,
        league_key: str,
        league_slug: str,
        lg_name: str,
        country: str,
        competition_type: str,
        season: str,
        fetched_at: datetime,
        sha: str,
    ) -> list[CachedMatch]:
        matches: list[CachedMatch] = []
        for ev in events:
            eid = str(ev.get("id") or "")
            comps = ev.get("competitions") or []
            if not eid or not comps:
                continue
            comp = comps[0]
            competitors = comp.get("competitors") or []
            home_c = next((c for c in competitors if c.get("homeAway") == "home"), None)
            away_c = next((c for c in competitors if c.get("homeAway") == "away"), None)
            if not home_c or not away_c:
                continue

            status_type = (comp.get("status") or ev.get("status") or {}).get("type") or {}
            m_status, is_awarded, is_abandoned = _map_espn_status(status_type)

            date_str = str(comp.get("date") or ev.get("date") or "")
            try:
                kickoff_utc = datetime.fromisoformat(date_str.replace("Z", "+00:00")).astimezone(timezone.utc)
            except ValueError:
                continue

            h_team = home_c.get("team") or {}
            a_team = away_c.get("team") or {}
            h_name = str(h_team.get("displayName") or "").strip()
            a_name = str(a_team.get("displayName") or "").strip()
            if not h_name or not a_name:
                continue

            ev_lg = ev.get("league") or {}
            ev_lg_name = str(ev_lg.get("name") or lg_name)
            cat = detect_category(f"{h_name} {a_name}", ev_lg_name)

            ft_h, ht_h, et_h, pen_h = (
                parse_espn_90min_scores(home_c, status_type)
                if m_status == "FINISHED"
                else (None, None, None, None)
            )
            ft_a, ht_a, et_a, pen_a = (
                parse_espn_90min_scores(away_c, status_type)
                if m_status == "FINISHED"
                else (None, None, None, None)
            )
            if (
                m_status == "FINISHED"
                and ft_h is not None
                and ft_a is not None
                and (ht_h is None or ht_a is None)
            ):
                d_ht_h, d_ht_a = derive_ht_scores_from_goal_events(
                    comp.get("details") or [],
                    home_team_id=str(h_team.get("id") or ""),
                    away_team_id=str(a_team.get("id") or ""),
                    ft_home=ft_h,
                    ft_away=ft_a,
                )
                if d_ht_h is not None and d_ht_a is not None:
                    ht_h, ht_a = d_ht_h, d_ht_a

            is_official = "friendly" not in league_slug.lower() and "friendly" not in ev_lg_name.lower()

            matches.append(
                CachedMatch(
                    match_id=f"espn:{eid}",
                    season=season,
                    league_key=league_key,
                    competition_name=ev_lg_name,
                    competition_type=competition_type,  # type: ignore[arg-type]
                    country=country,
                    category=cat,
                    kickoff_utc=kickoff_utc,
                    home_team_id=f"espn:{h_team.get('id')}",
                    home_team_name=h_name,
                    away_team_id=f"espn:{a_team.get('id')}",
                    away_team_name=a_name,
                    status=m_status,
                    is_official=is_official,
                    is_neutral_venue=bool(comp.get("neutralSite", False)),
                    is_awarded=is_awarded,
                    is_abandoned=is_abandoned,
                    ft_home=ft_h,
                    ft_away=ft_a,
                    ht_home=ht_h,
                    ht_away=ht_a,
                    et_home=et_h,
                    et_away=et_a,
                    pen_home=pen_h,
                    pen_away=pen_a,
                    home_stats=None,
                    away_stats=None,
                    provenance=Provenance(
                        source="espn",
                        source_id=eid,
                        fetched_at=fetched_at,
                        raw_sha256=sha,
                    ),
                )
            )
        return matches

    async def fetch_season_matches(
        self,
        league_key: str,
        league_slug: str,
        country: str,
        competition_type: str,
        start_date: str = "",
        end_date: str = "",
        season: str = "2026-27",
        team_ids: list[str] | None = None,
    ) -> list[CachedMatch]:
        """Fetch full active-season matches via ESPN team schedules (deduplicated by match_id)."""
        fetched_at = datetime.now(timezone.utc)
        dedup: dict[str, CachedMatch] = {}

        async with httpx.AsyncClient(follow_redirects=True) as client:
            tids = team_ids
            if tids is None:
                teams = await self.fetch_league_teams(league_slug)
                tids = [t["espn_id"] for t in teams]

            sem = asyncio.Semaphore(10)

            async def _fetch_team(tid: str) -> None:
                async with sem:
                    try:
                        data, sha = await self._get_json(
                            client, f"{ESPN_BASE}/{league_slug}/teams/{tid}/schedule"
                        )
                    except Exception:
                        return
                    lg_name = str((data.get("team") or {}).get("standingSummary") or league_key)
                    parsed = self._parse_event_list(
                        data.get("events", []),
                        league_key=league_key,
                        league_slug=league_slug,
                        lg_name=lg_name,
                        country=country,
                        competition_type=competition_type,
                        season=season,
                        fetched_at=fetched_at,
                        sha=sha,
                    )
                    for m in parsed:
                        dedup[m.match_id] = m

            await asyncio.gather(*(_fetch_team(tid) for tid in tids))
        return list(dedup.values())

    async def fetch_scoreboard_dates(
        self,
        league_key: str,
        league_slug: str,
        country: str,
        competition_type: str,
        dates_yyyymmdd: list[str],
        season: str = "2026-27",
    ) -> list[CachedMatch]:
        """Fetch single-day scoreboards for exact dates (for upcoming fixtures & yesterday's results)."""
        fetched_at = datetime.now(timezone.utc)
        dedup: dict[str, CachedMatch] = {}
        async with httpx.AsyncClient(follow_redirects=True) as client:
            sem = asyncio.Semaphore(8)

            async def _fetch_day(dstr: str) -> None:
                async with sem:
                    try:
                        data, sha = await self._get_json(
                            client, f"{ESPN_BASE}/{league_slug}/scoreboard?dates={dstr}"
                        )
                    except Exception:
                        return
                    lg_name = str((data.get("leagues") or [{}])[0].get("name") or league_key)
                    parsed = self._parse_event_list(
                        data.get("events", []),
                        league_key=league_key,
                        league_slug=league_slug,
                        lg_name=lg_name,
                        country=country,
                        competition_type=competition_type,
                        season=season,
                        fetched_at=fetched_at,
                        sha=sha,
                    )
                    for m in parsed:
                        dedup[m.match_id] = m

            await asyncio.gather(*(_fetch_day(d) for d in dates_yyyymmdd))
        return list(dedup.values())

    async def fetch_match_boxscore(
        self, league_slug: str, event_id: str
    ) -> tuple[BoxScoreStats | None, BoxScoreStats | None, dict[str, Any]]:
        async with httpx.AsyncClient(follow_redirects=True) as client:
            url = f"{ESPN_BASE}/{league_slug}/summary?event={event_id}"
            data, sha = await self._get_json(client, url)

            header_comp = (data.get("header") or {}).get("competitions", [{}])[0]
            competitors = header_comp.get("competitors") or []
            home_id = next((str(c["team"]["id"]) for c in competitors if c.get("homeAway") == "home"), None)
            away_id = next((str(c["team"]["id"]) for c in competitors if c.get("homeAway") == "away"), None)

            # Extract HT/FT 90m scores cleanly from summary header linescores if present
            status_type = (header_comp.get("status") or {}).get("type") or {}
            home_c = next((c for c in competitors if c.get("homeAway") == "home"), None)
            away_c = next((c for c in competitors if c.get("homeAway") == "away"), None)
            scores_meta: dict[str, Any] = {
                "sha256": sha,
                "neutral_site": bool(header_comp.get("neutralSite", False)),
            }
            if home_c and away_c:
                ft_h, ht_h, et_h, pen_h = parse_espn_90min_scores(home_c, status_type)
                ft_a, ht_a, et_a, pen_a = parse_espn_90min_scores(away_c, status_type)
                if ft_h is not None and ft_a is not None and (ht_h is None or ht_a is None):
                    d_ht_h, d_ht_a = derive_ht_scores_from_goal_events(
                        (data.get("keyEvents") or []) or (header_comp.get("details") or []),
                        home_team_id=home_id,
                        away_team_id=away_id,
                        ft_home=ft_h,
                        ft_away=ft_a,
                    )
                    if d_ht_h is not None and d_ht_a is not None:
                        ht_h, ht_a = d_ht_h, d_ht_a
                scores_meta.update(
                    {
                        "ft_home": ft_h,
                        "ft_away": ft_a,
                        "ht_home": ht_h,
                        "ht_away": ht_a,
                        "et_home": et_h,
                        "et_away": et_a,
                        "pen_home": pen_h,
                        "pen_away": pen_a,
                    }
                )

            # Detect early red cards (<= 45th minute) from keyEvents
            early_red_home = False
            early_red_away = False
            for ke in data.get("keyEvents") or []:
                ktype = str((ke.get("type") or {}).get("text") or "").lower()
                if "red card" in ktype:
                    clk = str((ke.get("clock") or {}).get("displayValue") or "")
                    minute = _parse_int(clk.split("'")[0].split("+")[0])
                    tid = str((ke.get("team") or {}).get("id") or "")
                    if minute is not None and minute <= 45:
                        if tid == home_id:
                            early_red_home = True
                        elif tid == away_id:
                            early_red_away = True

            bs_teams = (data.get("boxscore") or {}).get("teams") or []
            home_stats: BoxScoreStats | None = None
            away_stats: BoxScoreStats | None = None
            for bt in bs_teams:
                tid = str((bt.get("team") or {}).get("id") or "")
                stats_list = bt.get("statistics") or []
                if not stats_list:
                    continue
                if tid == home_id:
                    home_stats = parse_espn_boxscore_team(stats_list, early_red=early_red_home)
                elif tid == away_id:
                    away_stats = parse_espn_boxscore_team(stats_list, early_red=early_red_away)

            return home_stats, away_stats, scores_meta
