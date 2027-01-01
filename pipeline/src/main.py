"""Main CLI entry point for iddaadayiz pipeline.

Modes:
- `bootstrap`: Full active-season 2026-27 cache & Tier 1 aliases seed
- `full`: 08:00 TR full run (update recent results/boxscores, recompute Elo & bridge,
          grade archive, fetch full iddaa bulletin, derive all markets, verify 5 gates, publish)
- `refresh`: 14:00 / 18:30 TR lightweight refresh (iddaa odds/market/lineup delta for 48h, verify, publish)
- `backtest`: Strict chronological walk-forward backtest over cached 2026-27 matches
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from src.adapters.bootstrap import bootstrap_active_season, load_all_cached_matches
from src.adapters.iddaa import IddaaAdapter
from src.adapters.provider_betradar import BetradarContextAdapter
from src.archive.append_predictions import append_pre_kickoff_predictions
from src.archive.grade import evaluate_and_stage_archive_grading
from src.archive.metrics import run_walk_forward_backtest
from src.coupons.ledger import has_due_pending_coupon_legs, stage_bankroll_and_coupons
from src.coupons.telegram_notify import sync_telegram_notifications
from src.features.context import build_context_adjustment
from src.features.derby import DerbyEngine
from src.features.h2h import compute_h2h
from src.features.last5 import build_last5_aggregate
from src.features.neutral import detect_neutral_venue
from src.features.rest import compute_rest
from src.markets.derive import derive_all_markets
from src.models.calibrator import calibrate_goal_matrix_1x2, calibrate_goal_matrix_suite
from src.models.corners_cards import build_substat_models
from src.models.dixon_coles import build_dixon_coles_matrix, compute_expected_goals
from src.models.halves import build_joint_half_distribution
from src.ratings.elo import RatingEngine
from src.resolution.entity_matcher import EntityMatcher
from src.verify.audit import write_audit_artifacts
from src.verify.gates import atomic_publish_or_fail_closed
from src.verify.schemas import (
    MatchPredictionRecord,
    Provenance,
    PublicSnapshot,
    TeamPowerSummary,
)
from src.verify.status import write_status

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
REGISTRY_DIR = DATA_DIR / "registry"
CACHE_DIR = DATA_DIR / "cache"
ARCHIVE_DIR = DATA_DIR / "archive"
AUDIT_DIR = DATA_DIR / "audit"
PUBLIC_DIR = DATA_DIR / "public"


async def run_pipeline(
    mode: str,
    *,
    skip_cache_update: bool = False,
    defer_telegram: bool = False,
) -> dict[str, Any]:
    now_utc = datetime.now(timezone.utc)
    if mode not in ("full", "refresh"):
        raise ValueError(f"Unsupported run mode: {mode}")

    # 1. In full mode (08:00 TR) OR whenever open coupon legs have finished (>2h past kickoff),
    #    refresh recent ESPN results & box-scores so coupons settle immediately on every run.
    bootstrap_stats: dict[str, Any] = {}
    if not skip_cache_update:
        if mode == "full":
            bootstrap_stats = await bootstrap_active_season(
                include_tier2=True,
                max_boxscore_fetches=80,
                lookback_days=3,
            )
        elif has_due_pending_coupon_legs(ARCHIVE_DIR, now_utc):
            bootstrap_stats = await bootstrap_active_season(
                include_tier2=True,
                max_boxscore_fetches=30,
                lookback_days=2,
            )

    # 2. Load active-season cache, entity matcher, derby engine, and fit chronological Elo/League Bridge
    cached_matches = load_all_cached_matches()
    matcher = EntityMatcher(REGISTRY_DIR / "team_aliases.json", REGISTRY_DIR / "tier1_leagues.json")
    derby_engine = DerbyEngine(REGISTRY_DIR / "derbies.json")

    rating_engine = RatingEngine()
    rating_engine.fit_chronological(cached_matches, as_of_utc=now_utc)

    # 2.5 Stage archive grading & walk-forward calibration BEFORE deriving new match markets
    accuracy, cal_report, commit_graded = evaluate_and_stage_archive_grading(
        ARCHIVE_DIR, cached_matches, matcher.espn_id_to_canonical, now_utc=now_utc
    )

    # Upcoming ESPN fixtures for independent two-source cross-verification
    espn_upcoming = [m for m in cached_matches if m.kickoff_utc >= now_utc - timedelta(hours=1)]

    # 3. Fetch live iddaa.com bulletin & competitions & market_config
    iddaa = IddaaAdapter(cache_dir=CACHE_DIR)
    # First pass: fetch bulletin list to know which event_ids are within 48h or Tier 1 for full market details
    fixtures_initial, market_config, _ = await iddaa.fetch_bulletin_and_markets(fetch_all_details=False)

    cutoff_48h = now_utc + timedelta(hours=48)
    priority_eids: set[int] = set()
    for fx in fixtures_initial:
        if fx.kickoff_utc <= now_utc:
            continue
        lg_match = matcher.lookup_league(fx.competition_id, fx.country_code, fx.competition_name)
        is_t1 = (lg_match is not None and int(lg_match.get("tier", 2)) == 1)
        is_mapped_t2 = lg_match is not None
        if is_t1 or (is_mapped_t2 and fx.kickoff_utc <= cutoff_48h) or is_mapped_t2:
            priority_eids.add(fx.event_id)

    # Fetch full open markets (version-cached!) for all priority matches
    fixtures, _, _ = await iddaa.fetch_bulletin_and_markets(detail_event_ids=priority_eids)

    # 4. Fetch BetRadar complementary context (inv neutral flag, official lineups, managers) for 48h priority matches
    betradar = BetradarContextAdapter()
    ctx_targets = [
        fx.event_id
        for fx in fixtures
        if fx.kickoff_utc > now_utc
        and fx.event_id in priority_eids
        and (fx.kickoff_utc <= cutoff_48h or fx.competition_id in matcher.tier1_cis)
    ][:90]
    betradar_contexts = await betradar.fetch_many_contexts(ctx_targets) if ctx_targets else {}

    # 5. Resolve entities, compute features, derive all markets
    records: list[MatchPredictionRecord] = []
    unmatched_items: list[dict[str, Any]] = []
    unmapped_markets_seen: dict[str, dict[str, Any]] = {}

    for fx in sorted(fixtures, key=lambda x: (x.kickoff_utc, x.event_id)):
        if fx.kickoff_utc <= now_utc:
            continue  # Strictly pre-match only!

        br_ctx = betradar_contexts.get(fx.event_id)
        res = matcher.resolve_fixture(fx, espn_upcoming, betradar_context=br_ctx)
        tier = 1 if res.tier == 1 else 2
        match_uid = f"iddaa_{fx.event_id}"
        provs: list[Provenance] = [fx.provenance]

        # Build raw locked market list helper for non-predicted states
        def _raw_unpredicted_markets() -> list:
            from src.markets.parser import classify_iddaa_market
            from src.verify.schemas import MarketOutcomePrediction, MarketPrediction

            out = []
            for mk in fx.markets:
                spec = classify_iddaa_market(mk)
                out.append(
                    MarketPrediction(
                        market_key=mk.market_key,
                        market_name=mk.name,
                        line=mk.line,
                        mbc=max(fx.mbc, mk.mbc),
                        group=spec.group,
                        status="LOCKED_NO_DATA",
                        lock_reason="Maç analiz edilmediği için tahmin kapalı",
                        is_core_market=spec.is_core,
                        outcomes=[
                            MarketOutcomePrediction(
                                name=o.name,
                                p_model=None,
                                fair_odds=None,
                                odds_iddaa=o.odds_iddaa,
                                is_tradable=o.is_tradable,
                                ev=None,
                            )
                            for o in mk.outcomes
                        ],
                    )
                )
            return out

        if not res.matched:
            # Distinguish Tier 2 outside our verified stats catalog (honest insufficient data) vs true UNMATCHED quarantine
            in_tracked_league = matcher.lookup_league(fx.competition_id, fx.country_code, fx.competition_name) is not None
            if in_tracked_league:
                status = "UNMATCHED"
                note = "Eşleşme doğrulanamadı — güvenlik için tahmin kapalı"
                unmatched_items.append(
                    {
                        "iddaa_event_id": fx.event_id,
                        "tier": tier,
                        "competition": fx.competition_name,
                        "home": fx.home_name,
                        "away": fx.away_name,
                        "kickoff_utc": fx.kickoff_utc.isoformat(),
                        "reason": res.reason,
                    }
                )
            elif fx.kickoff_utc > cutoff_48h:
                status = "UPCOMING_LATER"
                note = "Maç yaklaşınca analiz edilecek"
            else:
                status = "INSUFFICIENT_DATA"
                note = "Yetersiz doğrulanmış veri — tahmin üretilmedi"

            records.append(
                MatchPredictionRecord(
                    id=match_uid,
                    iddaa_event_id=fx.event_id,
                    tier=tier,  # type: ignore[arg-type]
                    competition_id=fx.competition_id,
                    league_key=res.league_key,
                    league_name=fx.competition_name,
                    country_code=fx.country_code,
                    category=fx.category,
                    kickoff_utc=fx.kickoff_utc,
                    home_team=fx.home_name,
                    away_team=fx.away_name,
                    status=status,  # type: ignore[arg-type]
                    status_note=note,
                    markets=_raw_unpredicted_markets(),
                    provenance=provs,
                )
            )
            continue

        # Matched! Look up canonical teams & ESPN IDs
        h_entry = matcher.teams_by_id[res.home_canonical_id]  # type: ignore[index]
        a_entry = matcher.teams_by_id[res.away_canonical_id]  # type: ignore[index]
        h_tid = f"espn:{h_entry.espn_id}" if h_entry.espn_id else h_entry.canonical_id
        a_tid = f"espn:{a_entry.espn_id}" if a_entry.espn_id else a_entry.canonical_id

        if res.espn_match_id:
            provs.append(
                Provenance(
                    source="espn",
                    source_id=res.espn_match_id.replace("espn:", ""),
                    fetched_at=now_utc,
                )
            )
        if br_ctx and br_ctx.get("sha256"):
            provs.append(
                Provenance(
                    source="betradar_stats",
                    source_id=str(fx.event_id),
                    fetched_at=br_ctx["fetched_at"],
                    raw_sha256=br_ctx["sha256"],
                )
            )

        # Neutral venue detection
        espn_match_obj = next((m for m in espn_upcoming if m.match_id == res.espn_match_id), None)
        lg_info = matcher.iddaa_ci_to_league.get(fx.competition_id, {})
        is_neutral, neutral_note = detect_neutral_venue(
            competition_name=fx.competition_name,
            espn_neutral_site=bool(espn_match_obj.is_neutral_venue) if espn_match_obj else False,
            betradar_inv=bool(br_ctx.get("is_neutral_venue", False)) if br_ctx else False,
            competition_type=str(lg_info.get("competition_type", "league")),
        )

        # Last-5 official matches (strictly before kickoff)
        hl5_all = build_last5_aggregate(h_tid, cached_matches, as_of_utc=fx.kickoff_utc, rating_engine=rating_engine)
        al5_all = build_last5_aggregate(a_tid, cached_matches, as_of_utc=fx.kickoff_utc, rating_engine=rating_engine)
        hl5_venue = (
            None
            if is_neutral
            else build_last5_aggregate(
                h_tid, cached_matches, as_of_utc=fx.kickoff_utc, rating_engine=rating_engine, venue_filter="HOME"
            )
        )
        al5_venue = (
            None
            if is_neutral
            else build_last5_aggregate(
                a_tid, cached_matches, as_of_utc=fx.kickoff_utc, rating_engine=rating_engine, venue_filter="AWAY"
            )
        )

        h_rating = rating_engine.get_team_rating(h_tid, res.league_key)
        a_rating = rating_engine.get_team_rating(a_tid, res.league_key)
        h_rest = compute_rest(h_tid, cached_matches, as_of_utc=fx.kickoff_utc)
        a_rest = compute_rest(a_tid, cached_matches, as_of_utc=fx.kickoff_utc)
        h2h = compute_h2h(h_tid, a_tid, cached_matches, as_of_utc=fx.kickoff_utc)
        derby = derby_engine.detect(
            home_names=[fx.home_name, h_entry.display_name, *h_entry.aliases],
            away_names=[fx.away_name, a_entry.display_name, *a_entry.aliases],
            h2h_matches=h2h.matches,
        )
        ctx_adj = build_context_adjustment(br_ctx)

        home_power = TeamPowerSummary(
            elo_overall=round(h_rating.elo_overall, 1),
            attack_rating=round(h_rating.attack_rating, 1),
            defense_rating=round(h_rating.defense_rating, 1),
            rest_days=h_rest.rest_days,
            matches_last_14d=h_rest.matches_last_14d,
        )
        away_power = TeamPowerSummary(
            elo_overall=round(a_rating.elo_overall, 1),
            attack_rating=round(a_rating.attack_rating, 1),
            defense_rating=round(a_rating.defense_rating, 1),
            rest_days=a_rest.rest_days,
            matches_last_14d=a_rest.matches_last_14d,
        )

        # Sample threshold check (< 3 matches -> reject prediction)
        min_sample = min(hl5_all.match_count, al5_all.match_count)
        if min_sample < 3:
            records.append(
                MatchPredictionRecord(
                    id=match_uid,
                    iddaa_event_id=fx.event_id,
                    tier=tier,  # type: ignore[arg-type]
                    competition_id=fx.competition_id,
                    league_key=res.league_key,
                    league_name=fx.competition_name,
                    country_code=fx.country_code,
                    category=fx.category,
                    kickoff_utc=fx.kickoff_utc,
                    home_team=fx.home_name,
                    away_team=fx.away_name,
                    home_canonical_id=h_entry.canonical_id,
                    away_canonical_id=a_entry.canonical_id,
                    status="INSUFFICIENT_DATA",
                    status_note="Yetersiz doğrulanmış veri — aktif sezonda en az 3 resmi maç gerekli",
                    is_neutral_venue=is_neutral,
                    neutral_venue_note=neutral_note,
                    derby_label=derby.label,
                    derby_note=derby.explanation,
                    home_power=home_power,
                    away_power=away_power,
                    home_last5_all=hl5_all,
                    away_last5_all=al5_all,
                    home_last5_venue=hl5_venue,
                    away_last5_venue=al5_venue,
                    context_notes=ctx_adj.notes,
                    markets=_raw_unpredicted_markets(),
                    provenance=provs,
                )
            )
            continue

        is_partial = min_sample < 5
        sample_badge = f"Kısmi örneklem ({min_sample}/5 maç)" if is_partial else None

        # Joint Dixon-Coles + 4D Half Tensor + SubStat Models
        lam_h, lam_a, sh_h, sh_a = compute_expected_goals(
            home_rating=h_rating,
            away_rating=a_rating,
            league_key=res.league_key,
            rating_engine=rating_engine,
            is_neutral_venue=is_neutral,
            home_last5_all=hl5_all,
            away_last5_all=al5_all,
            home_last5_venue=hl5_venue,
            away_last5_venue=al5_venue,
            derby=derby,
            h2h=h2h,
            home_rest=h_rest,
            away_rest=a_rest,
            context=ctx_adj,
            iddaa_markets=fx.markets,
        )
        goal_model = build_dixon_coles_matrix(
            lam_h, lam_a, first_half_share_home=sh_h, first_half_share_away=sh_a
        )
        if cal_report.enabled:
            if cal_report.market_reports:
                goal_model.p_ft = calibrate_goal_matrix_suite(goal_model.p_ft, cal_report.market_reports)
            else:
                goal_model.p_ft = calibrate_goal_matrix_1x2(
                    goal_model.p_ft, cal_report.temperature, cal_report.class_bias
                )
        joint_dist = build_joint_half_distribution(goal_model)
        substats = build_substat_models(home_l5=hl5_all, away_l5=al5_all, derby=derby)

        # Data completeness & stability ratios for deterministic 0-100 confidence
        sample_ratio = min(1.0, (hl5_all.match_count + al5_all.match_count) / 10.0)
        box_has = (1.0 if substats.corners is not None else 0.0) + (1.0 if substats.cards is not None else 0.0)
        lineup_bonus = 0.10 if ctx_adj.has_official_lineup else 0.0
        data_comp = min(1.0, 0.70 * sample_ratio + 0.20 * (box_has / 2.0) + lineup_bonus)

        anom_pen = 0.08 * (hl5_all.anomaly_count + al5_all.anomaly_count)
        rd_pen = max(0.0, ((h_rating.rd + a_rating.rd) / 2.0 - 55.0) / 150.0)
        stability = max(0.35, min(1.0, 1.0 - anom_pen - rd_pen))

        elo_diff_val = round(h_rating.elo_overall - a_rating.elo_overall)
        elo_sign = "+" if elo_diff_val >= 0 else ""
        parts_rat = [
            f"Beklenen gol {lam_h:.2f}–{lam_a:.2f}",
            f"Elo farkı {elo_sign}{elo_diff_val}",
        ]
        if derby.label:
            parts_rat.append(derby.label)
        if is_neutral:
            parts_rat.append("Tarafsız saha")
        base_rationale = " · ".join(parts_rat)

        derived_markets, unmapped_mk = derive_all_markets(
            iddaa_markets=fx.markets,
            joint=joint_dist,
            substats=substats,
            data_completeness_ratio=data_comp,
            stability_ratio=stability,
            is_partial_sample=is_partial,
            base_rationale=base_rationale,
            fixture_mbc=fx.mbc,
        )
        for um in unmapped_mk:
            unmapped_markets_seen[f"{um['market_key']}:{um['market_name']}"] = um

        core_confs = [
            mk.confidence_score
            for mk in derived_markets
            if mk.is_core_market and mk.status == "PREDICTED" and mk.confidence_score is not None
        ]
        core_max_conf = max(core_confs) if core_confs else 0

        records.append(
            MatchPredictionRecord(
                id=match_uid,
                iddaa_event_id=fx.event_id,
                tier=tier,  # type: ignore[arg-type]
                competition_id=fx.competition_id,
                league_key=res.league_key,
                league_name=fx.competition_name,
                country_code=fx.country_code,
                category=fx.category,
                kickoff_utc=fx.kickoff_utc,
                home_team=fx.home_name,
                away_team=fx.away_name,
                home_canonical_id=h_entry.canonical_id,
                away_canonical_id=a_entry.canonical_id,
                status="PARTIAL" if is_partial else "READY",
                status_note=sample_badge,
                is_neutral_venue=is_neutral,
                neutral_venue_note=neutral_note,
                derby_label=derby.label,
                derby_note=derby.explanation,
                sample_badge=sample_badge,
                core_max_confidence=core_max_conf,
                home_power=home_power,
                away_power=away_power,
                home_last5_all=hl5_all,
                away_last5_all=al5_all,
                home_last5_venue=hl5_venue,
                away_last5_venue=al5_venue,
                context_notes=ctx_adj.notes,
                markets=derived_markets,
                provenance=provs,
            )
        )

    # 6. Build candidate snapshot & stage bankroll/coupon update in memory (NO archive writes yet!)
    ready_count = sum(1 for r in records if r.status in ("READY", "PARTIAL"))
    tier1_count = sum(1 for r in records if r.tier == 1)

    snapshot = PublicSnapshot(
        generated_at_utc=now_utc,
        active_season="2026-27",
        mode=mode,  # type: ignore[arg-type]
        match_count=len(records),
        ready_count=ready_count,
        tier1_count=tier1_count,
        matches=records,
    )

    bankroll, commit_bankroll = stage_bankroll_and_coupons(
        ARCHIVE_DIR,
        snapshot=snapshot,
        cached_matches=cached_matches,
        espn_id_to_canonical=matcher.espn_id_to_canonical,
        now_utc=now_utc,
    )

    # 7. Fail-Closed Verification Gates + Atomic Publish (preserves old snapshot/accuracy/bankroll on ANY failure)
    status_obj = atomic_publish_or_fail_closed(
        PUBLIC_DIR, snapshot=snapshot, accuracy=accuracy, bankroll=bankroll, now_utc=now_utc
    )

    # 7.5 Commit archive & bankroll state ONLY AFTER all verification gates passed and public files published
    commit_graded()
    archived_new = append_pre_kickoff_predictions(ARCHIVE_DIR, records, now_utc=now_utc)
    commit_bankroll()

    # 7.6 Send optional one-way Telegram coupon/bankroll alerts (fail-open: never blocks published data)
    if defer_telegram:
        telegram_res: dict[str, Any] = {"sent_messages": 0, "skipped": "deferred"}
    else:
        telegram_res = sync_telegram_notifications(
            ARCHIVE_DIR,
            strict=False,
            snapshot=snapshot,
            mode=mode,
            now_utc=now_utc,
        )

    # 8. Write audit trail + 30-day automatic pruning
    run_summary = {
        "run_at_utc": now_utc.isoformat(),
        "mode": mode,
        "status": status_obj.status,
        "total_fixtures": len(records),
        "ready_or_partial": ready_count,
        "tier1_count": tier1_count,
        "unmatched_count": len(unmatched_items),
        "unmapped_market_types": len(unmapped_markets_seen),
        "archived_new_predictions": archived_new,
        "graded_matches_total": accuracy.graded_match_count,
        "void_matches_total": accuracy.void_match_count,
        "bankroll_equity_tl": bankroll.total_equity_tl,
        "bankroll_available_tl": bankroll.available_balance_tl,
        "open_coupons": bankroll.open_coupons_count,
        "current_round_id": bankroll.current_round_id,
        "telegram": telegram_res,
        "iddaa_http_requests": len(iddaa.http_log),
        "betradar_http_requests": len(betradar.http_log),
        "bootstrap_stats": bootstrap_stats,
    }
    write_audit_artifacts(
        AUDIT_DIR,
        run_summary=run_summary,
        unmatched=unmatched_items,
        unmapped_markets=list(unmapped_markets_seen.values()),
        now_utc=now_utc,
    )
    return run_summary


def main() -> int:
    parser = argparse.ArgumentParser(description="iddaadayiz fail-closed football pipeline")
    parser.add_argument("mode", choices=["bootstrap", "full", "refresh", "backtest"])
    parser.add_argument("--skip-cache-update", action="store_true")
    parser.add_argument("--defer-telegram", action="store_true")
    args = parser.parse_args()

    try:
        if args.mode == "bootstrap":
            out = asyncio.run(bootstrap_active_season(include_tier2=True, max_boxscore_fetches=220))
            print(json.dumps(out, ensure_ascii=False, indent=2))
            return 0
        if args.mode == "backtest":
            matches = load_all_cached_matches()
            derby = DerbyEngine(REGISTRY_DIR / "derbies.json")
            out = run_walk_forward_backtest(matches, derby, max_eval_matches=220)
            print(json.dumps(out, ensure_ascii=False, indent=2))
            return 0

        out = asyncio.run(
            run_pipeline(
                args.mode,
                skip_cache_update=args.skip_cache_update,
                defer_telegram=args.defer_telegram,
            )
        )
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        # Ensure status.json records failure while leaving snapshot.json & accuracy.json untouched
        write_status(PUBLIC_DIR / "status.json", ok=False, reason=str(exc))
        print(f"PIPELINE FAILED (fail-closed): {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
