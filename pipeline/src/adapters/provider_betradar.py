"""Complementary official BetRadar/Sportradar context adapter via statisticsv2.iddaa.com.

Provides:
- Neutral venue flag (`inv`) & Sportradar team IDs (`shi`, `sai`)
- Lineup status (`pl` official XI vs `pm` probable), manager names (`m`), formations (`f`)
- Recent match 90-min regular scores (`rs`), first-half scores (`fhs`), corners (`c`), cards (`yc`, `rc`)
- Used strictly alongside verified entity matching (never as an unverified guess).
"""

from __future__ import annotations

import asyncio
import hashlib
from datetime import datetime, timezone
from typing import Any

import httpx

BASE_URL = "https://statisticsv2.iddaa.com/statistics/soccer"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "application/json",
}


class BetradarContextAdapter:
    def __init__(self) -> None:
        self.http_log: list[dict[str, Any]] = []

    async def _get(self, client: httpx.AsyncClient, path: str) -> tuple[dict[str, Any] | None, str | None]:
        url = f"{BASE_URL}{path}"
        try:
            resp = await client.get(url, headers=HEADERS, timeout=15.0)
            raw = resp.content
            sha = hashlib.sha256(raw).hexdigest()
            self.http_log.append(
                {"url": url, "status": resp.status_code, "sha256": sha, "bytes": len(raw)}
            )
            if resp.status_code != 200:
                return None, sha
            body = resp.json()
            if not body.get("isSuccess") or not isinstance(body.get("data"), dict):
                return None, sha
            return body["data"], sha
        except Exception:
            return None, None

    async def fetch_event_context(self, client: httpx.AsyncClient, event_id: int) -> dict[str, Any]:
        """Fetch match-card, lineup, and card-corners context for a verified iddaa event."""
        fetched_at = datetime.now(timezone.utc)
        mc_data, mc_sha = await self._get(client, f"/match-card/{event_id}?isLive=false")
        lu_data, _ = await self._get(client, f"/lineup/{event_id}")
        cc_data, _ = await self._get(client, f"/card-corners/{event_id}")

        result: dict[str, Any] = {
            "event_id": event_id,
            "fetched_at": fetched_at,
            "sha256": mc_sha,
            "is_neutral_venue": bool(mc_data.get("inv", False)) if mc_data else False,
            "betradar_home_id": str(mc_data.get("shi")) if mc_data and mc_data.get("shi") else None,
            "betradar_away_id": str(mc_data.get("sai")) if mc_data and mc_data.get("sai") else None,
            "official_lineup_ready": bool(lu_data.get("pl", False)) if lu_data else False,
            "home_manager": ((lu_data or {}).get("h") or {}).get("m"),
            "away_manager": ((lu_data or {}).get("a") or {}).get("m"),
            "home_formation": ((lu_data or {}).get("h") or {}).get("f"),
            "away_formation": ((lu_data or {}).get("a") or {}).get("f"),
            "home_recent_card_corners": ((cc_data or {}).get("h") or {}).get("m") or [],
            "away_recent_card_corners": ((cc_data or {}).get("a") or {}).get("m") or [],
        }
        return result

    async def fetch_many_contexts(
        self, event_ids: list[int], max_concurrency: int = 6
    ) -> dict[int, dict[str, Any]]:
        sem = asyncio.Semaphore(max_concurrency)
        out: dict[int, dict[str, Any]] = {}

        async with httpx.AsyncClient(follow_redirects=True) as client:
            async def _worker(eid: int) -> None:
                async with sem:
                    out[eid] = await self.fetch_event_context(client, eid)

            await asyncio.gather(*(_worker(eid) for eid in event_ids))
        return out
