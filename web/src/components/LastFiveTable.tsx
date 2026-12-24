import { useState } from 'react';
import { formatNum, formatShortDateTR } from '../lib/format';
import type { LastFiveAggregate } from '../lib/types';

interface LastFiveTableProps {
  homeTeam: string;
  awayTeam: string;
  homeAll?: LastFiveAggregate | null;
  awayAll?: LastFiveAggregate | null;
  homeVenue?: LastFiveAggregate | null;
  awayVenue?: LastFiveAggregate | null;
  isNeutralVenue?: boolean;
}

function TeamLastFivePanel({
  title,
  agg,
}: {
  title: string;
  agg?: LastFiveAggregate | null;
}) {
  if (!agg || agg.match_count === 0) {
    return (
      <div className="border border-[#1e222a] bg-[#0d0f13] p-4">
        <h4 className="text-sm font-medium text-[#e6e9ef]">{title}</h4>
        <p className="mt-2 text-xs text-[#6c7586]">Aktif sezonda doğrulanmış resmi maç kaydı bulunamadı.</p>
      </div>
    );
  }

  const rows = agg.matches ?? [];
  const hasAnyXg = rows.some((r) => r.xg != null || r.xga != null);

  return (
    <div className="border border-[#1e222a] bg-[#0d0f13]">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#1e222a] px-4 py-3">
        <div className="flex items-center gap-2">
          <h4 className="text-sm font-semibold text-[#e6e9ef]">{title}</h4>
          <span className="border border-[#262b35] px-2 py-0.5 text-[11px] text-[#9aa3b2] tabular-nums">
            {agg.match_count}/5 maç
          </span>
          {agg.sample_status === 'PARTIAL' ? (
            <span className="border border-[#54462c] px-2 py-0.5 text-[11px] text-[#dfc088]">
              Kısmi örneklem
            </span>
          ) : null}
        </div>
        <div className="flex flex-wrap gap-3 text-xs text-[#9aa3b2] tabular-nums">
          <span>
            Gol: <strong className="text-[#e6e9ef]">{formatNum(agg.avg_goals_for, 2)}</strong> /{' '}
            {formatNum(agg.avg_goals_against, 2)}
          </span>
          <span>
            Şut: <strong className="text-[#e6e9ef]">{formatNum(agg.avg_shots, 1)}</strong> (İs:{' '}
            {formatNum(agg.avg_shots_on_target, 1)})
          </span>
          <span>
            Korner: <strong className="text-[#e6e9ef]">{formatNum(agg.avg_corners_for, 1)}</strong> /{' '}
            {formatNum(agg.avg_corners_against, 1)}
          </span>
          <span>
            Kart (S/K): <strong className="text-[#e6e9ef]">{formatNum(agg.avg_yellow_cards, 1)}</strong> /{' '}
            {formatNum(agg.avg_red_cards, 2)}
          </span>
        </div>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-left text-xs">
          <thead>
            <tr className="border-b border-[#1e222a] text-[11px] text-[#6c7586]">
              <th className="px-3 py-2 font-medium">Tarih</th>
              <th className="px-3 py-2 font-medium">Rakip</th>
              <th className="px-3 py-2 text-right font-medium">İY</th>
              <th className="px-3 py-2 text-right font-medium">90dk</th>
              <th className="px-3 py-2 text-right font-medium">Şut</th>
              <th className="px-3 py-2 text-right font-medium">Top%</th>
              <th className="px-3 py-2 text-right font-medium">Korner</th>
              <th className="px-3 py-2 text-right font-medium">Kart</th>
              <th className="px-3 py-2 text-right font-medium">Faul</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={`${r.kickoff_utc}-${i}`} className="border-b border-[#161920] last:border-b-0">
                <td className="whitespace-nowrap px-3 py-2 font-mono text-[#848e9f] tabular-nums">
                  {formatShortDateTR(r.kickoff_utc)}
                </td>
                <td className="px-3 py-2 text-[#e6e9ef]">
                  <span className="mr-1.5 font-mono text-[11px] text-[#6c7586]">{r.is_home ? 'E' : 'D'}</span>
                  {r.opponent}
                  {r.anomaly_flag ? (
                    <span className="ml-1.5 border border-[#5a2b2b] px-1 py-0.5 text-[10px] text-[#e89e9e]">
                      KK Sapma
                    </span>
                  ) : null}
                </td>
                <td className="whitespace-nowrap px-3 py-2 text-right font-mono text-[#848e9f] tabular-nums">
                  {r.ht_score ?? '—'}
                </td>
                <td className="whitespace-nowrap px-3 py-2 text-right font-mono font-semibold text-[#e6e9ef] tabular-nums">
                  {r.ft_score}
                </td>
                <td className="whitespace-nowrap px-3 py-2 text-right font-mono text-[#c5ccd8] tabular-nums">
                  {r.shots != null ? `${r.shots}${r.shots_on_target != null ? ` (${r.shots_on_target})` : ''}` : '—'}
                </td>
                <td className="whitespace-nowrap px-3 py-2 text-right font-mono text-[#9aa3b2] tabular-nums">
                  {r.possession_pct != null ? `${r.possession_pct.toFixed(0)}%` : '—'}
                </td>
                <td className="whitespace-nowrap px-3 py-2 text-right font-mono text-[#c5ccd8] tabular-nums">
                  {r.corners_for != null ? `${r.corners_for}-${r.corners_against ?? '—'}` : '—'}
                </td>
                <td className="whitespace-nowrap px-3 py-2 text-right font-mono text-[#c5ccd8] tabular-nums">
                  {r.yellow_cards != null ? `${r.yellow_cards}/${r.red_cards ?? 0}` : '—'}
                </td>
                <td className="whitespace-nowrap px-3 py-2 text-right font-mono text-[#9aa3b2] tabular-nums">
                  {r.fouls ?? '—'}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {!hasAnyXg ? (
        <div className="border-t border-[#1e222a] px-4 py-2 text-[11px] text-[#6c7586]">
          Not: xG ücretsiz kaynakta doğrulanmadığı için boş bırakılmıştır (sahte/uydurma xG üretilmez).
        </div>
      ) : null}
    </div>
  );
}

export function LastFiveTable({
  homeTeam,
  awayTeam,
  homeAll,
  awayAll,
  homeVenue,
  awayVenue,
  isNeutralVenue,
}: LastFiveTableProps) {
  const [scope, setScope] = useState<'all' | 'venue'>('all');

  const btnCls = (active: boolean) =>
    `inline-flex min-h-[44px] items-center border px-3 text-xs font-medium transition-colors ${
      active
        ? 'border-[#556075] bg-[#171b22] text-[#f4f6fa]'
        : 'border-[#1e222a] bg-[#0e1014] text-[#9aa3b2] hover:border-[#2d3340] hover:text-[#e6e9ef]'
    }`;

  return (
    <section className="mt-6" aria-label="Son 5 resmi maç analizi">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold uppercase tracking-wider text-[#c5ccd8]">
            Son 5 Resmi Maç Analizi (90 dk)
          </h3>
          {isNeutralVenue ? (
            <p className="mt-0.5 text-xs text-[#dfc088]">
              Tarafsız saha algılandı — ev/deplasman ayrımı yerine genel son 5 resmi maç kullanıldı.
            </p>
          ) : null}
        </div>

        {!isNeutralVenue ? (
          <div className="flex items-center gap-1.5">
            <button type="button" className={btnCls(scope === 'all')} onClick={() => setScope('all')}>
              Genel Son 5
            </button>
            <button type="button" className={btnCls(scope === 'venue')} onClick={() => setScope('venue')}>
              Ev / Deplasman Son 5
            </button>
          </div>
        ) : null}
      </div>

      <div className="grid grid-cols-1 gap-4">
        <TeamLastFivePanel
          title={scope === 'venue' && !isNeutralVenue ? `${homeTeam} — Son 5 Ev Maçı` : `${homeTeam} — Genel Son 5`}
          agg={scope === 'venue' && !isNeutralVenue ? homeVenue : homeAll}
        />
        <TeamLastFivePanel
          title={scope === 'venue' && !isNeutralVenue ? `${awayTeam} — Son 5 Deplasman` : `${awayTeam} — Genel Son 5`}
          agg={scope === 'venue' && !isNeutralVenue ? awayVenue : awayAll}
        />
      </div>
    </section>
  );
}
