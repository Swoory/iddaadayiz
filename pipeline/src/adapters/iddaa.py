"""Primary iddaa.com bulletin, competition, market_config, and event-detail adapter.

Uses official public sportsbookv2.iddaa.com endpoints with SHA-256 provenance,
version-keyed event caching (so 14:00 / 18:30 refreshes only re-fetch changed events),
and explicit closed-side odd (odd == 1.0) handling.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from src.resolution.normalizer import detect_category
from src.verify.schemas import IddaaFixture, IddaaMarket, IddaaOutcome, Provenance

BASE_URL = "https://sportsbookv2.iddaa.com/sportsbook"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "application/json",
}


def format_market_name(template: str, sov: str | None) -> str:
    out = template
    repl = str(sov).strip() if (sov is not None and str(sov).strip() != "") else ""
    for token in ("{0}", "{h}", "{s}", "{%s}"):
        if token in out:
            out = out.replace(token, repl)
    return " ".join(out.split()).strip()


def parse_iddaa_markets(
    raw_markets: list[dict[str, Any]],
    market_config: dict[str, Any],
    *,
    event_mbc: int = 1,
) -> list[IddaaMarket]:
    parsed: list[IddaaMarket] = []
    for m in raw_markets:
        if m.get("s") not in (1, None):
            # Suspended/closed market status
            pass
        mtype = int(m["t"])
        msub = int(m["st"])
        mkey = f"{mtype}_{msub}"
        cfg = market_config.get(mkey, {})
        sov_raw = m.get("sov")
        sov = str(sov_raw) if sov_raw is not None and str(sov_raw) != "" else None
        template = cfg.get("n") or f"Market {mkey}"
        name = format_market_name(template, sov)

        raw_outcomes = m.get("o", [])
        # Determine if sibling outcomes have tradable odd > 1.0
        has_tradable_sibling = any(
            isinstance(o.get("odd"), (int, float)) and float(o["odd"]) > 1.0 for o in raw_outcomes
        )

        outcomes: list[IddaaOutcome] = []
        for idx, o in enumerate(raw_outcomes):
            raw_odd = o.get("odd")
            oname = str(o.get("n") or o.get("no") or idx + 1).strip()
            no = int(o.get("no") or idx + 1)
            if raw_odd is None:
                outcomes.append(IddaaOutcome(no=no, name=oname, odds_iddaa=None, is_tradable=False))
                continue
            odd_val = float(raw_odd)
            if odd_val == 1.0 and has_tradable_sibling:
                # Official iddaa non-bettable closed-side marker
                outcomes.append(IddaaOutcome(no=no, name=oname, odds_iddaa=None, is_tradable=False))
            else:
                outcomes.append(IddaaOutcome(no=no, name=oname, odds_iddaa=odd_val, is_tradable=True))

        if outcomes:
            parsed.append(
                IddaaMarket(
                    market_id=int(m.get("i") or 0),
                    market_type=mtype,
                    market_subtype=msub,
                    market_key=mkey,
                    name=name,
                    line=sov,
                    mbc=max(int(event_mbc or 1), int(m.get("mbc") or 1)),
                    outcomes=outcomes,
                )
            )
    return parsed


class IddaaAdapter:
    def __init__(self, cache_dir: Path | None = None) -> None:
        self.cache_dir = cache_dir
        self.http_log: list[dict[str, Any]] = []

    async def _get_json(self, client: httpx.AsyncClient, url: str) -> tuple[dict[str, Any], str]:
        last_err: Exception | None = None
        for attempt in range(3):
            try:
                resp = await client.get(url, headers=HEADERS, timeout=20.0)
                raw = resp.content
                sha = hashlib.sha256(raw).hexdigest()
                self.http_log.append(
                    {
                        "url": url,
                        "status": resp.status_code,
                        "sha256": sha,
                        "bytes": len(raw),
                    }
                )
                resp.raise_for_status()
                return resp.json(), sha
            except Exception as exc:
                last_err = exc
                await asyncio.sleep(0.6 * (attempt + 1))
        raise RuntimeError(f"iddaa.com request failed for {url}: {last_err}")

    async def fetch_bulletin_and_markets(
        self,
        *,
        detail_event_ids: set[int] | None = None,
        fetch_all_details: bool = False,
        max_concurrency: int = 8,
    ) -> tuple[list[IddaaFixture], dict[str, Any], dict[int, dict[str, Any]]]:
        """Fetch all open pre-match soccer fixtures, competitions, and market definitions."""
        fetched_at = datetime.now(timezone.utc)
        async with httpx.AsyncClient(follow_redirects=True) as client:
            ev_data, ev_sha = await self._get_json(client, f"{BASE_URL}/events?st=1&type=0&version=0")
            comp_data, _ = await self._get_json(client, f"{BASE_URL}/competitions")
            mcfg_data, _ = await self._get_json(client, f"{BASE_URL}/get_market_config")

            competitions: dict[int, dict[str, Any]] = {
                int(c["i"]): c for c in comp_data.get("data", []) if str(c.get("si")) == "1"
            }
            market_config: dict[str, Any] = mcfg_data.get("data", {}).get("m", {})
            raw_events = [e for e in ev_data.get("data", {}).get("events", []) if e.get("sid") == 1]

            # Cache directory for event details keyed by event_id + version
            ev_cache_dir = (self.cache_dir / "iddaa_events") if self.cache_dir else None
            if ev_cache_dir:
                ev_cache_dir.mkdir(parents=True, exist_ok=True)

            sem = asyncio.Semaphore(max_concurrency)
            detail_map: dict[int, tuple[list[dict[str, Any]], str]] = {}

            async def fetch_one_detail(ev: dict[str, Any]) -> None:
                eid = int(ev["i"])
                ver = int(ev.get("v") or 0)
                if ev_cache_dir:
                    cpath = ev_cache_dir / f"{eid}.json"
                    if cpath.exists():
                        try:
                            cached = json.loads(cpath.read_text(encoding="utf-8"))
                            if cached.get("version") == ver and isinstance(cached.get("markets"), list):
                                detail_map[eid] = (cached["markets"], cached.get("sha256", ev_sha))
                                return
                        except Exception:
                            pass
                async with sem:
                    try:
                        d_json, d_sha = await self._get_json(client, f"{BASE_URL}/event/{eid}")
                        ms = (d_json.get("data") or {}).get("m") or ev.get("m", [])
                        detail_map[eid] = (ms, d_sha)
                        if ev_cache_dir:
                            (ev_cache_dir / f"{eid}.json").write_text(
                                json.dumps({"event_id": eid, "version": ver, "sha256": d_sha, "markets": ms}, ensure_ascii=False),
                                encoding="utf-8",
                            )
                    except Exception:
                        # Fall back to inline bulletin markets (still 100% real from /events)
                        detail_map[eid] = (ev.get("m", []), ev_sha)

            targets: list[dict[str, Any]] = []
            for ev in raw_events:
                eid = int(ev["i"])
                if fetch_all_details or (detail_event_ids is not None and eid in detail_event_ids):
                    targets.append(ev)

            if targets:
                await asyncio.gather(*(fetch_one_detail(ev) for ev in targets))

            fixtures: list[IddaaFixture] = []
            for ev in raw_events:
                eid = int(ev["i"])
                ci = int(ev.get("ci") or 0)
                comp = competitions.get(ci, {})
                comp_name = str(comp.get("n") or f"Lig #{ci}").strip()
                country_code = str(comp.get("cid") or "INT").strip().upper()
                home_name = str(ev.get("hn") or "").strip()
                away_name = str(ev.get("an") or "").strip()
                if not home_name or not away_name:
                    continue

                kickoff_utc = datetime.fromtimestamp(int(ev["d"]), tz=timezone.utc)
                cat_h = detect_category(home_name, comp_name)
                cat_a = detect_category(away_name, comp_name)
                category = cat_h if cat_h == cat_a else (cat_h if cat_h != "SENIOR_MEN" else cat_a)

                raw_ms, ms_sha = detail_map.get(eid, (ev.get("m", []), ev_sha))
                ev_mbc = int(ev.get("mbc") or 1)
                markets = parse_iddaa_markets(raw_ms, market_config, event_mbc=ev_mbc)

                fixtures.append(
                    IddaaFixture(
                        event_id=eid,
                        betradar_id=int(ev["bri"]) if ev.get("bri") else None,
                        version=int(ev.get("v") or 0),
                        competition_id=ci,
                        competition_name=comp_name,
                        country_code=country_code,
                        home_name=home_name,
                        away_name=away_name,
                        kickoff_utc=kickoff_utc,
                        mbc=int(ev.get("mbc") or 1),
                        is_live_supported=bool(ev.get("il", False)),
                        category=category,
                        markets=markets,
                        provenance=Provenance(
                            source="iddaa",
                            source_id=str(eid),
                            fetched_at=fetched_at,
                            raw_sha256=ms_sha,
                        ),
                    )
                )

            return fixtures, market_config, competitions
