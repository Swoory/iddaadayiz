import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { formatDateTimeTR, formatEv, formatOdds, formatPct } from '../lib/format';
import type { MatchPredictionRecord } from '../lib/types';
import { FormPills } from './FormPills';

interface MatchDrawerProps {
  match: MatchPredictionRecord | null;
  onClose: () => void;
}

export function MatchDrawer({ match, onClose }: MatchDrawerProps) {
  const [tab, setTab] = useState<'popular' | 'ev' | 'all'>('popular');

  useEffect(() => {
    setTab('popular');
  }, [match?.id]);

  useEffect(() => {
    if (!match) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [match, onClose]);

  if (!match) return null;

  const mkts = match.markets ?? [];
  const ms = mkts.find((x) => x.market_key === '1_1' && x.status === 'PREDICTED');
  let p1 = 0;
  let px = 0;
  let p2 = 0;
  if (ms?.outcomes) {
    for (const o of ms.outcomes) {
      if (o.name === '1') p1 = o.p_model ?? 0;
      else if (o.name === '0' || o.name === 'X') px = o.p_model ?? 0;
      else if (o.name === '2') p2 = o.p_model ?? 0;
    }
  }

  const visible = mkts.filter((mk) => {
    if (tab === 'popular') {
      return (
        mk.status === 'PREDICTED' &&
        (mk.is_core_market || ['2_101', '2_603', '2_604', '2_87', '2_90'].includes(mk.market_key))
      );
    }
    if (tab === 'ev') {
      return (
        mk.status === 'PREDICTED' &&
        (mk.outcomes ?? []).some((o) => o.is_tradable !== false && (o.ev ?? -1) >= 0.03)
      );
    }
    return true;
  });

  const pillCls = (active: boolean) =>
    `inline-flex min-h-[44px] items-center rounded-lg border px-3 text-xs font-medium ${
      active
        ? 'border-[#4cc38a]/40 bg-[#4cc38a]/12 text-[#4cc38a]'
        : 'border-white/[0.08] bg-[#19191b] text-[#a1a1a6] hover:border-white/[0.18] hover:text-[#ededed]'
    }`;

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-black/60"
      role="dialog"
      aria-modal="true"
      aria-label={`${match.home_team} - ${match.away_team} hızlı analiz`}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <aside className="flex h-full w-full max-w-[540px] flex-col border-l border-white/[0.10] bg-[#141415] text-[#ededed]">
        <div className="flex items-start justify-between gap-3 border-b border-white/[0.08] bg-[#0f0f10] px-5 py-4">
          <div className="min-w-0">
            <div className="font-mono text-xs text-[#85858b] tabular-nums">
              {match.league_name} · {formatDateTimeTR(match.kickoff_utc)}
            </div>
            <h2 className="mt-1 truncate text-lg font-medium text-[#ededed]">
              {match.home_team} — {match.away_team}
            </h2>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            <Link
              to={`/mac/${match.id}`}
              onClick={onClose}
              className="inline-flex min-h-[44px] items-center rounded-lg border border-white/[0.12] bg-[#222225] px-3 text-xs font-medium text-[#ededed] hover:border-white/[0.24]"
            >
              Tam analiz →
            </Link>
            <button
              type="button"
              onClick={onClose}
              aria-label="Kapat"
              className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-lg border border-white/[0.10] bg-[#19191b] text-lg text-[#a1a1a6] hover:border-white/[0.22] hover:text-[#ededed]"
            >
              ×
            </button>
          </div>
        </div>

        <div className="flex-1 space-y-5 overflow-y-auto px-5 py-5">
          {ms ? (
            <div className="rounded-xl border border-white/[0.08] bg-[#19191b] p-4">
              <div className="flex justify-between font-mono text-xs font-medium tabular-nums">
                <span className="text-[#4cc38a]">Ev {formatPct(p1)}</span>
                <span className="text-[#a1a1a6]">Beraberlik {formatPct(px)}</span>
                <span className="text-[#60a5fa]">Dep {formatPct(p2)}</span>
              </div>
              <div className="mt-2 flex h-2 gap-0.5 overflow-hidden rounded-sm bg-[#141415]">
                <div style={{ width: `${(p1 * 100).toFixed(1)}%` }} className="bg-[#4cc38a]" />
                <div style={{ width: `${(px * 100).toFixed(1)}%` }} className="bg-[#64748b]" />
                <div style={{ width: `${(p2 * 100).toFixed(1)}%` }} className="bg-[#60a5fa]" />
              </div>
            </div>
          ) : null}

          {match.home_power && match.away_power ? (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="rounded-xl border border-white/[0.08] bg-[#19191b] p-3.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate text-xs font-medium text-[#ededed]">{match.home_team}</span>
                  <FormPills agg={match.home_last5_all} compact />
                </div>
                <div className="mt-2 font-mono text-xs text-[#a1a1a6] tabular-nums">
                  Elo <strong className="text-[#ededed]">{match.home_power.elo_overall.toFixed(0)}</strong> · H/S{' '}
                  {match.home_power.attack_rating.toFixed(0)}/{match.home_power.defense_rating.toFixed(0)}
                </div>
              </div>
              <div className="rounded-xl border border-white/[0.08] bg-[#19191b] p-3.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate text-xs font-medium text-[#ededed]">{match.away_team}</span>
                  <FormPills agg={match.away_last5_all} compact />
                </div>
                <div className="mt-2 font-mono text-xs text-[#a1a1a6] tabular-nums">
                  Elo <strong className="text-[#ededed]">{match.away_power.elo_overall.toFixed(0)}</strong> · H/S{' '}
                  {match.away_power.attack_rating.toFixed(0)}/{match.away_power.defense_rating.toFixed(0)}
                </div>
              </div>
            </div>
          ) : null}

          <div className="flex flex-wrap gap-2">
            <button type="button" className={pillCls(tab === 'popular')} onClick={() => setTab('popular')}>
              Popüler
            </button>
            <button type="button" className={pillCls(tab === 'ev')} onClick={() => setTab('ev')}>
              +EV Fırsatlar
            </button>
            <button type="button" className={pillCls(tab === 'all')} onClick={() => setTab('all')}>
              Tümü ({mkts.length})
            </button>
          </div>

          <div className="space-y-3">
            {visible.slice(0, 24).map((mk, idx) => {
              const isPred = mk.status === 'PREDICTED';
              return (
                <div
                  key={`${mk.market_key}-${mk.line ?? ''}-${idx}`}
                  className="rounded-xl border border-white/[0.08] bg-[#19191b] p-3.5"
                >
                  <div className="flex items-center justify-between gap-2 text-xs">
                    <span className="font-medium text-[#ededed]">{mk.market_name}</span>
                    <span className={`font-mono tabular-nums ${isPred ? 'text-[#4cc38a]' : 'text-[#85858b]'}`}>
                      {isPred ? `${mk.confidence_label} · ${mk.confidence_score}` : 'Kilitli'}
                    </span>
                  </div>
                  <div className="mt-2.5 grid grid-cols-2 gap-2 sm:grid-cols-3">
                    {(mk.outcomes ?? []).slice(0, 6).map((o) => {
                      const isPrimary = isPred && o.name === mk.primary_pick;
                      return (
                        <div
                          key={o.name}
                          className={`rounded-lg border px-2.5 py-2 text-xs ${
                            isPrimary
                              ? 'border-[#4cc38a]/40 bg-[#4cc38a]/10'
                              : 'border-white/[0.07] bg-[#141415]'
                          }`}
                        >
                          <div className="flex items-center justify-between gap-1 font-medium text-[#ededed]">
                            <span className="truncate">{o.name}</span>
                            <span className="font-mono tabular-nums">
                              {o.is_tradable === false || o.odds_iddaa == null ? 'Kapalı' : formatOdds(o.odds_iddaa)}
                            </span>
                          </div>
                          {isPred ? (
                            <div className="mt-1 flex items-center justify-between font-mono text-[11px] text-[#a1a1a6] tabular-nums">
                              <span>{formatPct(o.p_model)}</span>
                              <span>EV {formatEv(o.ev)}</span>
                            </div>
                          ) : null}
                        </div>
                      );
                    })}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </aside>
    </div>
  );
}
