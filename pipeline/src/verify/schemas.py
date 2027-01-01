"""Strict Pydantic v2 schemas for iddaadayiz pipeline and public artifacts.

Every external record carries mandatory Provenance (source, source_id, fetched_at).
Unverified statistics are strictly None — never fabricated defaults.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Provenance(StrictModel):
    source: str = Field(min_length=1)
    source_id: str = Field(min_length=1)
    fetched_at: datetime
    raw_sha256: str | None = None


TeamCategory = Literal[
    "SENIOR_MEN",
    "WOMEN",
    "U19",
    "U20",
    "U21",
    "U23",
    "RESERVE_B",
    "YOUTH",
    "AMATEUR",
]

CompetitionType = Literal["league", "domestic_cup", "continental_cup", "international"]

MatchStatus = Literal[
    "SCHEDULED",
    "FINISHED",
    "POSTPONED",
    "CANCELLED",
    "ABANDONED",
    "AWARDED",
    "IN_PLAY",
]


class BoxScoreStats(StrictModel):
    """All fields are None when not verified by the source."""

    xg: float | None = None
    shots: int | None = None
    shots_on_target: int | None = None
    shots_inside_box: int | None = None
    possession_pct: float | None = None
    pass_accuracy_pct: float | None = None
    big_chances: int | None = None
    corners: int | None = None
    ht_corners: int | None = None
    yellow_cards: int | None = None
    red_cards: int | None = None
    fouls: int | None = None
    offsides: int | None = None
    penalties: int | None = None
    early_red_card: bool | None = None


class CachedMatch(StrictModel):
    """Canonical completed or scheduled official match stored in data/cache/."""

    match_id: str = Field(min_length=1)
    season: str = Field(min_length=4)
    league_key: str = Field(min_length=1)
    competition_name: str = Field(min_length=1)
    competition_type: CompetitionType = "league"
    country: str = Field(min_length=2)
    category: TeamCategory = "SENIOR_MEN"
    kickoff_utc: datetime
    home_team_id: str = Field(min_length=1)
    home_team_name: str = Field(min_length=1)
    away_team_id: str = Field(min_length=1)
    away_team_name: str = Field(min_length=1)
    status: MatchStatus
    is_official: bool = True
    is_neutral_venue: bool = False
    is_awarded: bool = False
    is_abandoned: bool = False
    # Strictly 90-minute regular time + stoppage time goals:
    ft_home: int | None = None
    ft_away: int | None = None
    ht_home: int | None = None
    ht_away: int | None = None
    # Extra time & shootout kept strictly separate from 90-min FT:
    et_home: int | None = None
    et_away: int | None = None
    pen_home: int | None = None
    pen_away: int | None = None
    home_stats: BoxScoreStats | None = None
    away_stats: BoxScoreStats | None = None
    provenance: Provenance


class IddaaOutcome(StrictModel):
    no: int
    name: str = Field(min_length=1)
    odds_iddaa: float | None = None
    is_tradable: bool = True


class IddaaMarket(StrictModel):
    market_id: int
    market_type: int
    market_subtype: int
    market_key: str = Field(min_length=1)
    name: str = Field(min_length=1)
    line: str | None = None
    mbc: int = 1
    outcomes: list[IddaaOutcome] = Field(default_factory=list)


class IddaaFixture(StrictModel):
    event_id: int
    betradar_id: int | None = None
    version: int
    competition_id: int
    competition_name: str = Field(min_length=1)
    country_code: str = Field(min_length=2)
    home_name: str = Field(min_length=1)
    away_name: str = Field(min_length=1)
    kickoff_utc: datetime
    mbc: int = 1
    is_live_supported: bool = False
    category: TeamCategory = "SENIOR_MEN"
    markets: list[IddaaMarket] = Field(default_factory=list)
    provenance: Provenance


class TeamPowerSummary(StrictModel):
    elo_overall: float
    attack_rating: float
    defense_rating: float
    rest_days: float | None = None
    matches_last_14d: int = 0


class LastFiveMatchRow(StrictModel):
    kickoff_utc: datetime
    opponent: str
    is_home: bool
    competition: str
    ht_score: str | None = None
    ft_score: str
    goals_for: int
    goals_against: int
    xg: float | None = None
    xga: float | None = None
    shots: int | None = None
    shots_on_target: int | None = None
    possession_pct: float | None = None
    pass_accuracy_pct: float | None = None
    corners_for: int | None = None
    corners_against: int | None = None
    yellow_cards: int | None = None
    red_cards: int | None = None
    fouls: int | None = None
    offsides: int | None = None
    anomaly_flag: bool = False


class LastFiveAggregate(StrictModel):
    match_count: int
    sample_status: Literal["FULL", "PARTIAL", "INSUFFICIENT"]
    avg_goals_for: float | None = None
    avg_goals_against: float | None = None
    avg_ht_goals_for: float | None = None
    avg_ht_goals_against: float | None = None
    avg_xg: float | None = None
    avg_xga: float | None = None
    avg_shots: float | None = None
    avg_shots_on_target: float | None = None
    avg_possession_pct: float | None = None
    avg_pass_accuracy_pct: float | None = None
    avg_corners_for: float | None = None
    avg_corners_against: float | None = None
    avg_yellow_cards: float | None = None
    avg_red_cards: float | None = None
    avg_fouls: float | None = None
    avg_offsides: float | None = None
    elo_adjusted_form_score: float | None = None
    anomaly_count: int = 0
    matches: list[LastFiveMatchRow] = Field(default_factory=list)


class MarketOutcomePrediction(StrictModel):
    name: str
    p_model: float | None = None
    fair_odds: float | None = None
    odds_iddaa: float | None = None
    is_tradable: bool = True
    ev: float | None = None


MarketGroup = Literal[
    "Ana",
    "Gol",
    "İY / Yarılar",
    "Handikap & Kombine",
    "Korner / Kart / İstatistik",
    "Özel / Kilitli",
]


class MarketPrediction(StrictModel):
    market_key: str
    market_name: str
    line: str | None = None
    mbc: int = 1
    group: MarketGroup
    status: Literal["PREDICTED", "LOCKED_NO_DATA", "UNMAPPED"]
    lock_reason: str | None = None
    primary_pick: str | None = None
    primary_prob: float | None = None
    fair_odds: float | None = None
    odds_iddaa: float | None = None
    ev: float | None = None
    value_note: str | None = None
    confidence_score: int | None = None
    confidence_label: Literal["Düşük", "Orta", "Yüksek"] | None = None
    divergence_note: str | None = None
    rationale: str | None = None
    is_core_market: bool = False
    outcomes: list[MarketOutcomePrediction] = Field(default_factory=list)


class MatchPredictionRecord(StrictModel):
    id: str = Field(min_length=1)
    iddaa_event_id: int
    tier: Literal[1, 2]
    competition_id: int
    league_key: str | None = None
    league_name: str
    country_code: str
    category: TeamCategory
    kickoff_utc: datetime
    home_team: str
    away_team: str
    home_canonical_id: str | None = None
    away_canonical_id: str | None = None
    status: Literal["READY", "PARTIAL", "INSUFFICIENT_DATA", "UNMATCHED", "UPCOMING_LATER"]
    status_note: str | None = None
    is_neutral_venue: bool = False
    neutral_venue_note: str | None = None
    derby_label: str | None = None
    derby_note: str | None = None
    sample_badge: str | None = None
    core_max_confidence: int = 0
    home_power: TeamPowerSummary | None = None
    away_power: TeamPowerSummary | None = None
    home_last5_all: LastFiveAggregate | None = None
    away_last5_all: LastFiveAggregate | None = None
    home_last5_venue: LastFiveAggregate | None = None
    away_last5_venue: LastFiveAggregate | None = None
    context_notes: list[str] = Field(default_factory=list)
    markets: list[MarketPrediction] = Field(default_factory=list)
    provenance: list[Provenance] = Field(default_factory=list)


class PublicSnapshot(StrictModel):
    schema_version: str = "1.0.0"
    generated_at_utc: datetime
    active_season: str
    mode: Literal["full", "refresh"]
    match_count: int
    ready_count: int
    tier1_count: int
    matches: list[MatchPredictionRecord] = Field(default_factory=list)


class MarketAccuracyRow(StrictModel):
    market_key: str
    market_name: str
    sample_count: int
    hit_count: int
    hit_rate: float
    brier_score: float
    log_loss: float
    avg_realized_ev: float | None = None


class AccuracySummary(StrictModel):
    schema_version: str = "1.0.0"
    updated_at_utc: datetime
    graded_match_count: int
    void_match_count: int
    calibrator_active: bool = False
    calibrator_note: str | None = None
    markets: list[MarketAccuracyRow] = Field(default_factory=list)


class PublicStatus(StrictModel):
    last_attempt_at: datetime
    status: Literal["ok", "failed"]
    reason: str | None = None
    last_valid_snapshot_at: datetime | None = None


CouponStrategy = Literal[
    "SAFE_CORE",
    "BALANCED_MAIN",
    "VALUE_HUNTER",
    "GOALS_TEMPO",
    "HIGH_ODDS_UPSIDE",
]
LegStatus = Literal["PENDING", "WON", "LOST", "VOID"]
CouponStatus = Literal["PENDING", "WON", "LOST", "VOID"]


class CouponLeg(StrictModel):
    match_id: str = Field(min_length=1)
    iddaa_event_id: int
    kickoff_utc: datetime
    league_name: str = Field(min_length=1)
    home_team: str = Field(min_length=1)
    away_team: str = Field(min_length=1)
    home_canonical_id: str | None = None
    away_canonical_id: str | None = None
    market_key: str = Field(min_length=1)
    market_name: str = Field(min_length=1)
    line: str | None = None
    pick: str = Field(min_length=1)
    mbc: int = 1
    p_model: float
    fair_odds: float
    odds_iddaa: float
    ev: float
    confidence_score: int
    status: LegStatus = "PENDING"
    settled_at_utc: datetime | None = None
    ft_score: str | None = None
    ht_score: str | None = None
    settlement_note: str | None = None


class CouponRecord(StrictModel):
    coupon_id: str = Field(min_length=1)
    round_id: int
    slot: int
    strategy: CouponStrategy
    title: str = Field(min_length=1)
    description: str = Field(min_length=1)
    created_at_utc: datetime
    settled_at_utc: datetime | None = None
    status: CouponStatus = "PENDING"
    stake_tl: float
    initial_total_odds: float
    effective_total_odds: float
    combined_prob: float
    potential_payout_tl: float
    payout_tl: float = 0.0
    net_profit_tl: float = 0.0
    legs: list[CouponLeg] = Field(default_factory=list)


class BankrollTransaction(StrictModel):
    tx_id: str = Field(min_length=1)
    timestamp_utc: datetime
    kind: Literal["INIT", "STAKE", "PAYOUT_WIN", "REFUND_VOID", "SETTLE_LOSS"]
    coupon_id: str | None = None
    round_id: int | None = None
    amount_tl: float
    balance_after_tl: float
    note: str = Field(min_length=1)


class StrategyPerformanceRow(StrictModel):
    slot: int
    won_count: int = 0
    lost_count: int = 0
    void_count: int = 0
    open_count: int = 0
    staked_tl: float = 0.0
    returned_tl: float = 0.0
    net_profit_tl: float = 0.0
    roi_pct: float = 0.0


class PublicBankroll(StrictModel):
    schema_version: str = "1.0.0"
    updated_at_utc: datetime
    initial_bankroll_tl: float = 5000.0
    available_balance_tl: float
    reserved_in_open_coupons_tl: float
    total_equity_tl: float
    total_staked_tl: float
    total_returned_tl: float
    realized_pnl_tl: float
    roi_pct: float
    current_round_id: int
    total_coupons_played: int
    settled_coupons_count: int
    won_coupons_count: int
    lost_coupons_count: int
    void_coupons_count: int
    open_coupons_count: int
    status_note: str | None = None
    strategy_stats: list[StrategyPerformanceRow] = Field(default_factory=list)
    active_coupons: list[CouponRecord] = Field(default_factory=list)
    settled_coupons: list[CouponRecord] = Field(default_factory=list)
    transactions: list[BankrollTransaction] = Field(default_factory=list)
