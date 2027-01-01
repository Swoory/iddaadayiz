export interface Provenance {
  source: string;
  source_id: string;
  fetched_at: string;
  raw_sha256?: string | null;
}

export interface TeamPowerSummary {
  elo_overall: number;
  attack_rating: number;
  defense_rating: number;
  rest_days?: number | null;
  matches_last_14d: number;
}

export interface LastFiveMatchRow {
  kickoff_utc: string;
  opponent: string;
  is_home: boolean;
  competition: string;
  ht_score?: string | null;
  ft_score: string;
  goals_for: number;
  goals_against: number;
  xg?: number | null;
  xga?: number | null;
  shots?: number | null;
  shots_on_target?: number | null;
  possession_pct?: number | null;
  pass_accuracy_pct?: number | null;
  corners_for?: number | null;
  corners_against?: number | null;
  yellow_cards?: number | null;
  red_cards?: number | null;
  fouls?: number | null;
  offsides?: number | null;
  anomaly_flag?: boolean;
}

export interface LastFiveAggregate {
  match_count: number;
  sample_status: 'FULL' | 'PARTIAL' | 'INSUFFICIENT';
  avg_goals_for?: number | null;
  avg_goals_against?: number | null;
  avg_ht_goals_for?: number | null;
  avg_ht_goals_against?: number | null;
  avg_xg?: number | null;
  avg_xga?: number | null;
  avg_shots?: number | null;
  avg_shots_on_target?: number | null;
  avg_possession_pct?: number | null;
  avg_pass_accuracy_pct?: number | null;
  avg_corners_for?: number | null;
  avg_corners_against?: number | null;
  avg_yellow_cards?: number | null;
  avg_red_cards?: number | null;
  avg_fouls?: number | null;
  avg_offsides?: number | null;
  elo_adjusted_form_score?: number | null;
  anomaly_count?: number;
  matches?: LastFiveMatchRow[];
}

export interface MarketOutcomePrediction {
  name: string;
  p_model?: number | null;
  fair_odds?: number | null;
  odds_iddaa?: number | null;
  is_tradable?: boolean;
  ev?: number | null;
}

export type MarketGroup =
  | 'Ana'
  | 'Gol'
  | 'İY / Yarılar'
  | 'Handikap & Kombine'
  | 'Korner / Kart / İstatistik'
  | 'Özel / Kilitli';

export interface MarketPrediction {
  market_key: string;
  market_name: string;
  line?: string | null;
  mbc?: number;
  group: MarketGroup;
  status: 'PREDICTED' | 'LOCKED_NO_DATA' | 'UNMAPPED';
  lock_reason?: string | null;
  primary_pick?: string | null;
  primary_prob?: number | null;
  fair_odds?: number | null;
  odds_iddaa?: number | null;
  ev?: number | null;
  value_note?: string | null;
  confidence_score?: number | null;
  confidence_label?: 'Düşük' | 'Orta' | 'Yüksek' | null;
  divergence_note?: string | null;
  rationale?: string | null;
  is_core_market?: boolean;
  outcomes?: MarketOutcomePrediction[];
}

export interface MatchPredictionRecord {
  id: string;
  iddaa_event_id: number;
  tier: 1 | 2;
  competition_id: number;
  league_key?: string | null;
  league_name: string;
  country_code: string;
  category: string;
  kickoff_utc: string;
  home_team: string;
  away_team: string;
  home_canonical_id?: string | null;
  away_canonical_id?: string | null;
  status: 'READY' | 'PARTIAL' | 'INSUFFICIENT_DATA' | 'UNMATCHED' | 'UPCOMING_LATER';
  status_note?: string | null;
  is_neutral_venue?: boolean;
  neutral_venue_note?: string | null;
  derby_label?: string | null;
  derby_note?: string | null;
  sample_badge?: string | null;
  core_max_confidence: number;
  home_power?: TeamPowerSummary | null;
  away_power?: TeamPowerSummary | null;
  home_last5_all?: LastFiveAggregate | null;
  away_last5_all?: LastFiveAggregate | null;
  home_last5_venue?: LastFiveAggregate | null;
  away_last5_venue?: LastFiveAggregate | null;
  context_notes?: string[];
  markets?: MarketPrediction[];
  provenance: Provenance[];
}

export interface PublicSnapshot {
  schema_version: string;
  generated_at_utc: string;
  active_season: string;
  mode: 'full' | 'refresh';
  match_count: number;
  ready_count: number;
  tier1_count: number;
  matches: MatchPredictionRecord[];
}

export interface MarketAccuracyRow {
  market_key: string;
  market_name: string;
  sample_count: number;
  hit_count: number;
  hit_rate: number;
  brier_score: number;
  log_loss: number;
  avg_realized_ev?: number | null;
}

export interface AccuracySummary {
  schema_version: string;
  updated_at_utc: string;
  graded_match_count: number;
  void_match_count: number;
  calibrator_active: boolean;
  calibrator_note?: string | null;
  markets: MarketAccuracyRow[];
}

export interface PublicStatus {
  last_attempt_at: string;
  status: 'ok' | 'failed';
  reason?: string | null;
  last_valid_snapshot_at?: string | null;
}

export type CouponStrategy =
  | 'SAFE_CORE'
  | 'BALANCED_MAIN'
  | 'VALUE_HUNTER'
  | 'GOALS_TEMPO'
  | 'HIGH_ODDS_UPSIDE';

export type LegStatus = 'PENDING' | 'WON' | 'LOST' | 'VOID';
export type CouponStatus = 'PENDING' | 'WON' | 'LOST' | 'VOID';

export interface CouponLeg {
  match_id: string;
  iddaa_event_id: number;
  kickoff_utc: string;
  league_name: string;
  home_team: string;
  away_team: string;
  home_canonical_id?: string | null;
  away_canonical_id?: string | null;
  market_key: string;
  market_name: string;
  line?: string | null;
  pick: string;
  mbc: number;
  p_model: number;
  fair_odds: number;
  odds_iddaa: number;
  ev: number;
  confidence_score: number;
  status: LegStatus;
  settled_at_utc?: string | null;
  ft_score?: string | null;
  ht_score?: string | null;
  settlement_note?: string | null;
}

export interface CouponRecord {
  coupon_id: string;
  round_id: number;
  slot: number;
  strategy: CouponStrategy;
  title: string;
  description: string;
  created_at_utc: string;
  settled_at_utc?: string | null;
  status: CouponStatus;
  stake_tl: number;
  initial_total_odds: number;
  effective_total_odds: number;
  combined_prob: number;
  potential_payout_tl: number;
  payout_tl: number;
  net_profit_tl: number;
  legs: CouponLeg[];
}

export interface BankrollTransaction {
  tx_id: string;
  timestamp_utc: string;
  kind: 'INIT' | 'STAKE' | 'PAYOUT_WIN' | 'REFUND_VOID' | 'SETTLE_LOSS';
  coupon_id?: string | null;
  round_id?: number | null;
  amount_tl: number;
  balance_after_tl: number;
  note: string;
}

export interface StrategyPerformanceRow {
  slot: number;
  won_count: number;
  lost_count: number;
  void_count: number;
  open_count: number;
  staked_tl: number;
  returned_tl: number;
  net_profit_tl: number;
  roi_pct: number;
}

export interface PublicBankroll {
  schema_version: string;
  updated_at_utc: string;
  initial_bankroll_tl: number;
  available_balance_tl: number;
  reserved_in_open_coupons_tl: number;
  total_equity_tl: number;
  total_staked_tl: number;
  total_returned_tl: number;
  realized_pnl_tl: number;
  roi_pct: number;
  current_round_id: number;
  total_coupons_played: number;
  settled_coupons_count: number;
  won_coupons_count: number;
  lost_coupons_count: number;
  void_coupons_count: number;
  open_coupons_count: number;
  status_note?: string | null;
  strategy_stats?: StrategyPerformanceRow[];
  active_coupons: CouponRecord[];
  settled_coupons: CouponRecord[];
  transactions: BankrollTransaction[];
}
