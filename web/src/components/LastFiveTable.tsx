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
      <div className="rounded-lg border border-[rgba(237,239,244,0.09)] bg-[#101216] p-4">
        <h4 className="text-sm font-medium text-[#edeff4]">{title}</h4>
        <p className="mt-2 text-xs text-[#858c9b]">Aktif sezonda doğrulanmış resmi maç kaydı bulunamadı</p>
      </div>
    );
  }

  const rows = agg.matches ?? [];
  const hasAnyXg = rows.some((r) => r.xg != null || r.xga != null);

  return (
    <div className="rounded-lg border border-[rgba(237,239,244,0.09)] bg-[#101216]">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[rgba(237,239,244,0.09)] px-4 py-3">
        <div className="flex flex-wrap items-center gap-2">
          <h4 className="text-sm font-medium text-[#edeff4]">{title}</h4>
          <span className="rounded border border-[rgba(237,239,244,0.12)] px-2 py-0.5 text-xs text-[#a4aab6] tabular-nums">
            {agg.match_count}/5 maç
          </span>
          {agg.sample_status === 'PARTIAL' ? (
            <span className="rounded border border-[#d4a45c]/40 px-2 py-0.5 text-xs text-[#e4c287]">
              Kısmi örneklem
            </span>
          ) : null}
        </div>
        <div className="flex flex-wrap gap-3 text-xs text-[#a4aab6] tabular-nums">
          <span>
            Gol: <strong className="font-medium text-[#edeff4]">{formatNum(agg.avg_goals_for, 2)}</strong> /{' '}
            {formatNum(agg.avg_goals_against, 2)}
          </span>
          <span>
            Şut: <strong className="font-medium text-[#edeff4]">{formatNum(agg.avg_shots, 1)}</strong> (İs:{' '}
            {formatNum(agg.avg_shots_on_target, 1)})
          </span>
          <span>
            Korner: <strong className="font-medium text-[#edeff4]">{formatNum(agg.avg_corners_for, 1)}</strong> /{' '}
            {formatNum(agg.avg_corners_against, 1)}
          </span>
          <span>
            Kart (S/K): <strong className="font-medium text-[#edeff4]">{formatNum(agg.avg_yellow_cards, 1)}</strong> /{' '}
            {formatNum(agg.avg_red_cards, 2)}
          </span>
        </div>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-left text-xs">
          <thead>
            <tr className="border-b border-[rgba(237,239,244,0.09)] text-xs text-[#858c9b]">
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
              <tr key={`${r.kickoff_utc}-${i}`} className="border-b border-[rgba(237,239,244,0.06)] last:border-b-0">
                <td className="whitespace-nowrap px-3 py-2 font-mono text-[#858c9b] tabular-nums">
                  {formatShortDateTR(r.kickoff_utc)}
                </td>
                <td className="px-3 py-2 text-[#edeff4]">
                  <span className="mr-2 font-mono text-xs text-[#858c9b]">{r.is_home ? 'E' : 'D'}</span>
                  {r.opponent}
                  {r.anomaly_flag ? (
                    <span className="ml-2 rounded border border-[#e5484d]/40 px-1.5 py-0.5 text-xs text-[#f4b6b8]">
                      KK sapma
                    </span>
                  ) : null}
                </td>
                <td className="whitespace-nowrap px-3 py-2 text-right font-mono text-[#858c9b] tabular-nums">
                  {r.ht_score ?? '—'}
                </td>
                <td className="whitespace-nowrap px-3 py-2 text-right font-mono font-medium text-[#edeff4] tabular-nums">
                  {r.ft_score}
                </td>
                <td className="whitespace-nowrap px-3 py-2 text-right font-mono text-[#a4aab6] tabular-nums">
                  {r.shots != null ? `${r.shots}${r.shots_on_target != null ? ` (${r.shots_on_target})` : ''}` : '—'}
                </td>
                <td className="whitespace-nowrap px-3 py-2 text-right font-mono text-[#a4aab6] tabular-nums">
                  {r.possession_pct != null ? `${r.possession_pct.toFixed(0)}%` : '—'}
                </td>
                <td className="whitespace-nowrap px-3 py-2 text-right font-mono text-[#a4aab6] tabular-nums">
                  {r.corners_for != null ? `${r.corners_for}-${r.corners_against ?? '—'}` : '—'}
                </td>
                <td className="whitespace-nowrap px-3 py-2 text-right font-mono text-[#a4aab6] tabular-nums">
                  {r.yellow_cards != null ? `${r.yellow_cards}/${r.red_cards ?? 0}` : '—'}
                </td>
                <td className="whitespace-nowrap px-3 py-2 text-right font-mono text-[#a4aab6] tabular-nums">
                  {r.fouls ?? '—'}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {!hasAnyXg ? (
        <div className="border-t border-[rgba(237,239,244,0.09)] px-4 py-2 text-xs text-[#858c9b]">
          xG ücretsiz kaynakta doğrulanmadığı için boş bırakıldı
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
    `inline-flex min-h-[44px] items-center rounded border px-3 text-xs font-medium ${
      active
        ? 'border-[rgba(237,239,244,0.28)] bg-[#16191f] text-[#edeff4]'
        : 'border-[rgba(237,239,244,0.09)] bg-[#101216] text-[#a4aab6] hover:border-[rgba(237,239,244,0.18)] hover:text-[#edeff4]'
    }`;

  return (
    <section className="mt-6" aria-label="Son 5 resmi maç analizi">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-medium text-[#edeff4]">Son 5 resmi maç analizi (90 dk)</h3>
          {isNeutralVenue ? (
            <p className="mt-1 text-xs text-[#e4c287]">
              Tarafsız saha algılandı — ev/deplasman ayrımı yerine genel son 5 resmi maç kullanıldı
            </p>
          ) : null}
        </div>

        {!isNeutralVenue ? (
          <div className="flex items-center gap-2">
            <button type="button" className={btnCls(scope === 'all')} onClick={() => setScope('all')}>
              Genel son 5
            </button>
            <button type="button" className={btnCls(scope === 'venue')} onClick={() => setScope('venue')}>
              Ev / Deplasman son 5
            </button>
          </div>
        ) : null}
      </div>

      <div className="grid grid-cols-1 gap-4">
        <TeamLastFivePanel
          title={scope === 'venue' && !isNeutralVenue ? `${homeTeam} — Son 5 ev maçı` : `${homeTeam} — Genel son 5`}
          agg={scope === 'venue' && !isNeutralVenue ? homeVenue : homeAll}
        />
        <TeamLastFivePanel
          title={scope === 'venue' && !isNeutralVenue ? `${awayTeam} — Son 5 deplasman` : `${awayTeam} — Genel son 5`}
          agg={scope === 'venue' && !isNeutralVenue ? awayVenue : awayAll}
        />
      </div>
    </section>
  );
}
