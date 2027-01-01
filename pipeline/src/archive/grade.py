"""Automated 90-minute FT & VOID grading of archived predictions + AccuracySummary builder."""

from __future__ import annotations

import json
import math
from collections import defaultdict
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from src.models.calibrator import CalibrationReport, evaluate_multi_market_calibration
from src.resolution.normalizer import fold_text
from src.verify.schemas import AccuracySummary, CachedMatch, MarketAccuracyRow


def _safe_line_float(line: str | None) -> float | None:
    if line is None:
        return None
    try:
        return float(str(line).strip().replace(",", "."))
    except ValueError:
        return None


def _winning_outcome_name(market_key: str, line: str | None, ft_h: int, ft_a: int, outcomes: list[dict]) -> str | None:
    if market_key == "1_1":
        want = "1" if ft_h > ft_a else ("0" if ft_h == ft_a else "2")
        for o in outcomes:
            fn = fold_text(o["name"])
            if (want == "1" and fn == "1") or (want == "0" and fn in ("0", "x")) or (want == "2" and fn == "2"):
                return o["name"]
    elif market_key == "2_89":
        btts = (ft_h >= 1) and (ft_a >= 1)
        for o in outcomes:
            fn = fold_text(o["name"])
            if btts and fn in ("var", "evet"):
                return o["name"]
            if (not btts) and fn in ("yok", "hayir"):
                return o["name"]
    elif market_key == "2_101" and line is not None:
        thresh = _safe_line_float(line)
        if thresh is None:
            return None
        over = (ft_h + ft_a) > thresh
        for o in outcomes:
            fn = fold_text(o["name"])
            if over and "ust" in fn:
                return o["name"]
            if (not over) and "alt" in fn:
                return o["name"]
    elif market_key == "2_92":
        # Double chance can have 2 winning outcomes; check primary hit separately
        return None
    return None


def _is_pick_hit(market_key: str, line: str | None, pick: str, ft_h: int, ft_a: int) -> bool | None:
    fn = fold_text(pick)
    if market_key == "1_1":
        if fn == "1":
            return ft_h > ft_a
        if fn in ("0", "x"):
            return ft_h == ft_a
        if fn == "2":
            return ft_h < ft_a
    elif market_key == "2_92":
        if "1" in fn and ("0" in fn or "x" in fn) and "2" not in fn:
            return ft_h >= ft_a
        if "1" in fn and "2" in fn:
            return ft_h != ft_a
        if ("0" in fn or "x" in fn) and "2" in fn:
            return ft_h <= ft_a
    elif market_key == "2_89":
        btts = (ft_h >= 1) and (ft_a >= 1)
        if fn in ("var", "evet"):
            return btts
        if fn in ("yok", "hayir"):
            return not btts
    elif market_key == "2_101" and line is not None:
        thresh = _safe_line_float(line)
        if thresh is None:
            return None
        if "ust" in fn:
            return (ft_h + ft_a) > thresh
        if "alt" in fn:
            return (ft_h + ft_a) < thresh
    return None


def evaluate_and_stage_archive_grading(
    archive_dir: Path,
    cached_matches: list[CachedMatch],
    espn_id_to_canonical: dict[str, str],
    *,
    now_utc: datetime | None = None,
) -> tuple[AccuracySummary, CalibrationReport, Callable[[], None]]:
    """Grade all finished or VOID archived predictions in memory and return a deferred commit callback."""
    ref_now = now_utc or datetime.now(timezone.utc)
    archive_dir.mkdir(parents=True, exist_ok=True)

    # Load all archived predictions (deduplicated by earliest pre-kickoff record per match id)
    preds: list[dict[str, Any]] = []
    seen_pred_ids: set[str] = set()
    for pfile in sorted(archive_dir.glob("predictions_*.jsonl")):
        for line in pfile.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec_p = json.loads(line)
                pid_p = str(rec_p.get("id", ""))
                if pid_p and pid_p not in seen_pred_ids:
                    seen_pred_ids.add(pid_p)
                    preds.append(rec_p)

    # Load already-graded ids
    graded_by_id: dict[str, dict[str, Any]] = {}
    for gfile in sorted(archive_dir.glob("graded_*.jsonl")):
        for line in gfile.read_text(encoding="utf-8").splitlines():
            if line.strip():
                g = json.loads(line)
                graded_by_id[str(g["id"])] = g

    # Index cached matches by (home_canon, away_canon)
    by_pair: dict[tuple[str, str], list[CachedMatch]] = defaultdict(list)
    for cm in cached_matches:
        hc = espn_id_to_canonical.get(cm.home_team_id.replace("espn:", ""))
        ac = espn_id_to_canonical.get(cm.away_team_id.replace("espn:", ""))
        if hc and ac:
            by_pair[(hc, ac)].append(cm)

    new_graded: list[dict[str, Any]] = []
    for pred in preds:
        pid = str(pred["id"])
        if pid in graded_by_id:
            continue
        kickoff = datetime.fromisoformat(pred["kickoff_utc"])
        if kickoff + timedelta(hours=2) > ref_now:
            continue  # Not finished yet

        hc = pred.get("home_canonical_id")
        ac = pred.get("away_canonical_id")
        candidates = by_pair.get((hc, ac), [])
        matched_cm: CachedMatch | None = None
        for cm in candidates:
            if abs((cm.kickoff_utc - kickoff).total_seconds()) <= 48 * 3600:
                matched_cm = cm
                break

        if matched_cm is None:
            # If > 48h past kickoff with no official completed match -> mark VOID
            if ref_now - kickoff > timedelta(hours=48):
                rec = {
                    "id": pid,
                    "graded_at_utc": ref_now.isoformat(),
                    "result_status": "VOID",
                    "void_reason": "48 saat içinde doğrulanmış 90 dk sonuç bulunamadı",
                }
                graded_by_id[pid] = rec
                new_graded.append(rec)
            continue

        if matched_cm.status in ("POSTPONED", "CANCELLED", "ABANDONED", "AWARDED") or matched_cm.is_awarded or matched_cm.is_abandoned:
            rec = {
                "id": pid,
                "graded_at_utc": ref_now.isoformat(),
                "result_status": "VOID",
                "void_reason": f"Maç durumu: {matched_cm.status}",
            }
            graded_by_id[pid] = rec
            new_graded.append(rec)
            continue

        if matched_cm.status == "FINISHED" and matched_cm.ft_home is not None and matched_cm.ft_away is not None:
            ft_h = int(matched_cm.ft_home)
            ft_a = int(matched_cm.ft_away)
            mkt_grades: list[dict[str, Any]] = []
            for mk in pred.get("core_markets", []):
                mkey = mk["market_key"]
                pick = mk["primary_pick"]
                hit = _is_pick_hit(mkey, mk.get("line"), pick, ft_h, ft_a)
                if hit is None:
                    continue
                p_pick = max(1e-6, min(1.0 - 1e-6, float(mk["primary_prob"])))
                y_bin = 1.0 if hit else 0.0
                brier = (p_pick - y_bin) ** 2
                logloss = -(y_bin * math.log(p_pick) + (1.0 - y_bin) * math.log(1.0 - p_pick))
                odd = mk.get("odds_iddaa")
                realized_ev = ((float(odd) - 1.0) if hit else -1.0) if (odd is not None and float(odd) > 1.0) else None
                mkt_grades.append(
                    {
                        "market_key": mkey,
                        "market_name": mk["market_name"],
                        "hit": hit,
                        "brier": round(brier, 6),
                        "logloss": round(logloss, 6),
                        "realized_ev": round(realized_ev, 4) if realized_ev is not None else None,
                        "outcomes": mk.get("outcomes", []),
                        "winner": _winning_outcome_name(mkey, mk.get("line"), ft_h, ft_a, mk.get("outcomes", [])),
                    }
                )
            rec = {
                "id": pid,
                "graded_at_utc": ref_now.isoformat(),
                "result_status": "GRADED",
                "ft_home": ft_h,
                "ft_away": ft_a,
                "markets": mkt_grades,
            }
            graded_by_id[pid] = rec
            new_graded.append(rec)

    def _commit() -> None:
        if not new_graded:
            return
        gfile = archive_dir / f"graded_{ref_now.strftime('%Y-%m')}.jsonl"
        with gfile.open("a", encoding="utf-8") as fh:
            for rec in new_graded:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    # Aggregate metrics (VOID strictly excluded from accuracy counts!)
    pred_kickoff_by_id = {str(p["id"]): str(p.get("kickoff_utc", "")) for p in preds}
    graded_count = 0
    void_count = 0
    by_market: dict[str, list[dict[str, Any]]] = defaultdict(list)
    market_samples: dict[str, tuple[list[list[float]], list[int]]] = {
        "1_1": ([], []),
        "2_101": ([], []),
        "2_89": ([], []),
    }

    ordered_records = sorted(
        graded_by_id.values(),
        key=lambda r: (pred_kickoff_by_id.get(str(r.get("id", "")), ""), str(r.get("id", ""))),
    )

    for rec in ordered_records:
        if rec.get("result_status") == "VOID":
            void_count += 1
            continue
        if rec.get("result_status") != "GRADED":
            continue
        graded_count += 1
        for mk in rec.get("markets", []):
            mkey = mk["market_key"]
            by_market[mkey].append(mk)
            if mkey in market_samples and mk.get("winner"):
                outs = mk.get("outcomes", [])
                expected_k = 3 if mkey == "1_1" else 2
                if len(outs) != expected_k:
                    continue
                ps = [float(o["p_model"]) for o in outs if o.get("p_model") is not None]
                names = [o["name"] for o in outs]
                if len(ps) == expected_k and mk["winner"] in names:
                    # Canonical outcome order: 1_1 -> [1,0,2], 2_101 -> [Alt,Üst] (2.5 only), 2_89 -> [Var,Yok]
                    if mkey == "2_101":
                        line_val = _safe_line_float(mk.get("line"))
                        if line_val is not None and abs(line_val - 2.5) > 1e-6:
                            continue
                        if line_val is None and "2.5" not in str(mk.get("market_name", "")) and "2,5" not in str(mk.get("market_name", "")):
                            continue
                        idx_alt = next((i for i, nm in enumerate(names) if "alt" in fold_text(nm)), None)
                        idx_ust = next((i for i, nm in enumerate(names) if "ust" in fold_text(nm)), None)
                        if idx_alt is None or idx_ust is None:
                            continue
                        order = [idx_alt, idx_ust]
                    elif mkey == "2_89":
                        idx_var = next((i for i, nm in enumerate(names) if fold_text(nm) in ("var", "evet")), None)
                        idx_yok = next((i for i, nm in enumerate(names) if fold_text(nm) in ("yok", "hayir")), None)
                        if idx_var is None or idx_yok is None:
                            continue
                        order = [idx_var, idx_yok]
                    else:
                        order = list(range(expected_k))
                    ordered_ps = [ps[i] for i in order]
                    s_p = sum(ordered_ps)
                    if s_p <= 0:
                        continue
                    ordered_ps = [p / s_p for p in ordered_ps]
                    ordered_names = [names[i] for i in order]
                    market_samples[mkey][0].append(ordered_ps)
                    market_samples[mkey][1].append(ordered_names.index(mk["winner"]))

    cal_report, _ = evaluate_multi_market_calibration(market_samples)

    rows: list[MarketAccuracyRow] = []
    for mkey, items in sorted(by_market.items()):
        n = len(items)
        hits = sum(1 for x in items if x["hit"])
        brier = sum(float(x["brier"]) for x in items) / n
        ll = sum(float(x["logloss"]) for x in items) / n
        evs = [float(x["realized_ev"]) for x in items if x.get("realized_ev") is not None]
        rows.append(
            MarketAccuracyRow(
                market_key=mkey,
                market_name=items[-1]["market_name"],
                sample_count=n,
                hit_count=hits,
                hit_rate=round(hits / n, 4),
                brier_score=round(brier, 4),
                log_loss=round(ll, 4),
                avg_realized_ev=round(sum(evs) / len(evs), 4) if evs else None,
            )
        )

    summary = AccuracySummary(
        updated_at_utc=ref_now,
        graded_match_count=graded_count,
        void_match_count=void_count,
        calibrator_active=cal_report.enabled,
        calibrator_note=cal_report.note,
        markets=rows,
    )
    return summary, cal_report, _commit


def grade_archive_and_build_accuracy(
    archive_dir: Path,
    cached_matches: list[CachedMatch],
    espn_id_to_canonical: dict[str, str],
    *,
    now_utc: datetime | None = None,
    persist: bool = True,
) -> AccuracySummary:
    """Grade all finished or VOID archived predictions strictly on 90-min FT scores."""
    summary, _, commit_fn = evaluate_and_stage_archive_grading(
        archive_dir,
        cached_matches,
        espn_id_to_canonical,
        now_utc=now_utc,
    )
    if persist:
        commit_fn()
    return summary
