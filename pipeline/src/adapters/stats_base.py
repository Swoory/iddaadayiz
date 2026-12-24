"""Abstract StatsProvider interface for zero-cost verified football statistics."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any

from src.verify.schemas import BoxScoreStats, CachedMatch


class StatsProvider(ABC):
    source_name: str

    @abstractmethod
    async def fetch_league_teams(self, league_slug: str) -> list[dict[str, Any]]:
        """Fetch active-season teams for a league."""

    @abstractmethod
    async def fetch_season_matches(
        self,
        league_key: str,
        league_slug: str,
        country: str,
        competition_type: str,
        start_date: str,
        end_date: str,
    ) -> list[CachedMatch]:
        """Fetch active-season matches in YYYYMMDD range."""

    @abstractmethod
    async def fetch_match_boxscore(
        self, league_slug: str, event_id: str
    ) -> tuple[BoxScoreStats | None, BoxScoreStats | None, dict[str, Any]]:
        """Fetch verified box-score statistics and match metadata for a completed match."""
