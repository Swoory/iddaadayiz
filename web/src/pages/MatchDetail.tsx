import { useMemo, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { LastFiveTable } from '../components/LastFiveTable';
import { MarketRow } from '../components/MarketRow';
import { formatDateTimeTR, formatNum } from '../lib/format';
import type { MarketGroup, PublicSnapshot } from '../lib/types';

interface MatchDetailProps {
  snapshot: PublicSnapshot;
}

const GROUP_ORDER: MarketGroup[] = [
  'Ana',
  'Gol',
  'İY / Yarılar',
  'Handikap & Kombine',
  'Korner / Kart / İstatistik',
  'Özel / Kilitli',
];

export function MatchDetail({ snapshot }: MatchDetailProps) {
  const { id } = useParams<{ id: string }>();
  const [selectedGroup, setSelectedGroup] = useState<MarketGroup | 'Tümü'>('Tümü');

  const match = useMemo(() => snapshot.matches.find((m) => m.id === id), [snapshot.matches, id]);

  const groupedMarkets = useMemo(() => {
    if (!match) return [];
    const all = match.markets ?? [];
    const map = new Map<MarketGroup, typeof all>();
    for (const g of GROUP_ORDER) map.set(g, []);
    for (const mk of all) {
      const bucket = map.get(mk.group) ?? [];
      bucket.push(mk);
      map.set(mk.group, bucket);
    }
    return GROUP_ORDER.map((g) => ({ group: g, items: map.get(g) ?? [] })).filter((x) => x.items.length > 0);
  }, [match]);

  if (!match) {
    return (
      <main className="mx-auto max-w-5xl px-4 py-8">
        <Link
          to="/"
          className="inline-flex min-h-[44px] items-center border border-[#1e222a] px-3 text-xs text-[#c5ccd8] hover:border-[#2d3340]"
        >
          ← Maç Listesine Dön
        </Link>
        <div className="mt-4 border border-[#1e222a] bg-[#0d0f13] p-6 text-sm text-[#9aa3b2]">
          Maç bulunamadı veya bültenden kaldırılmış olabilir.
        </div>
      </main>
    );
  }

  const totalMarkets = (match.markets ?? []).length;
  const predictedMarkets = (match.markets ?? []).filter((m) => m.status === 'PREDICTED').length;
  const visibleGroups =
    selectedGroup === 'Tümü' ? groupedMarkets : groupedMarkets.filter((g) => g.group === selectedGroup);

  return (
    <main className="mx-auto max-w-5xl px-4 py-5">
      <div className="mb-4 flex items-center justify-between gap-2">
        <Link
          to="/"
          className="inline-flex min-h-[44px] items-center border border-[#1e222a] px-3 text-xs font-medium text-[#c5ccd8] hover:border-[#2d3340] hover:text-white"
        >
          ← Bültene Dön
        </Link>
        <span className="font-mono text-xs text-[#6c7586] tabular-nums">
          İddaa #{match.iddaa_event_id} · {formatDateTimeTR(match.kickoff_utc)}
        </span>
      </div>

      {/* Match Header */}
      <section className="border border-[#1e222a] bg-[#0d0f13] p-4 sm:p-5">
        <div className="flex flex-wrap items-center gap-2 text-xs text-[#848e9f]">
          <span>{match.league_name}</span>
          {match.tier === 1 ? (
            <span className="border border-[#343c4d] px-1.5 py-0.5 text-[10px] uppercase tracking-wider text-[#d4dce8]">
              Tier 1
            </span>
          ) : null}
          {match.derby_label ? (
            <span className="border border-[#54462c] px-1.5 py-0.5 text-[11px] text-[#dfc088]">
              {match.derby_label}
            </span>
          ) : null}
          {match.is_neutral_venue ? (
            <span className="border border-[#363d4a] px-1.5 py-0.5 text-[11px] text-[#c5ccd8]">
              Tarafsız Saha
            </span>
          ) : null}
          {match.sample_badge ? (
            <span className="border border-[#54462c] px-1.5 py-0.5 text-[11px] text-[#dfc088]">
              {match.sample_badge}
            </span>
          ) : null}
        </div>

        <h1 className="mt-2 text-xl font-semibold tracking-tight text-[#f4f6fa] sm:text-2xl">
          {match.home_team} <span className="font-normal text-[#6c7586]">—</span> {match.away_team}
        </h1>

        {match.status_note && match.status !== 'READY' && match.status !== 'PARTIAL' ? (
          <p className="mt-2 border-l-2 border-[#54462c] pl-3 text-xs text-[#dfc088]">{match.status_note}</p>
        ) : null}

        {match.derby_note ? <p className="mt-2 text-xs text-[#c5ccd8]">{match.derby_note}</p> : null}
        {match.neutral_venue_note ? (
          <p className="mt-1 text-xs text-[#dfc088]">{match.neutral_venue_note}</p>
        ) : null}

        {match.context_notes && match.context_notes.length > 0 ? (
          <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 border-t border-[#1e222a] pt-2.5 text-xs text-[#848e9f]">
            {match.context_notes.map((n, i) => (
              <span key={i}>{n}</span>
            ))}
          </div>
        ) : null}

        <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-[#1e222a] pt-2.5 text-[11px] text-[#6c7586] tabular-nums">
          <span>
            Kaynaklar: {match.provenance.map((p) => p.source).join(' + ')}
          </span>
          <span>
            Marketler: {predictedMarkets}/{totalMarkets} türetildi
          </span>
          {match.core_max_confidence > 0 ? (
            <span>Çekirdek maks. güven: {match.core_max_confidence}/100</span>
          ) : null}
        </div>
      </section>

      {/* Team Power Comparison */}
      {match.home_power && match.away_power ? (
        <section className="mt-6" aria-label="Takım güç profili">
          <h2 className="mb-2.5 text-sm font-semibold uppercase tracking-wider text-[#c5ccd8]">
            Takım Güç Profili & Dinlenme
          </h2>
          <div className="overflow-x-auto border border-[#1e222a] bg-[#0d0f13]">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-[#1e222a] text-[11px] text-[#6c7586]">
                  <th className="px-4 py-2.5 font-medium">Takım</th>
                  <th className="px-4 py-2.5 text-right font-medium">Genel Elo</th>
                  <th className="px-4 py-2.5 text-right font-medium">Hücum Gücü</th>
                  <th className="px-4 py-2.5 text-right font-medium">Savunma Gücü</th>
                  <th className="px-4 py-2.5 text-right font-medium">Dinlenme (Gün)</th>
                  <th className="px-4 py-2.5 text-right font-medium">Son 14g Maç</th>
                </tr>
              </thead>
              <tbody>
                <tr className="border-b border-[#181b22]">
                  <td className="px-4 py-2.5 font-medium text-[#e6e9ef]">{match.home_team} (Ev)</td>
                  <td className="px-4 py-2.5 text-right font-mono text-[#e6e9ef] tabular-nums">
                    {formatNum(match.home_power.elo_overall, 1)}
                  </td>
                  <td className="px-4 py-2.5 text-right font-mono text-[#c5ccd8] tabular-nums">
                    {formatNum(match.home_power.attack_rating, 1)}
                  </td>
                  <td className="px-4 py-2.5 text-right font-mono text-[#c5ccd8] tabular-nums">
                    {formatNum(match.home_power.defense_rating, 1)}
                  </td>
                  <td className="px-4 py-2.5 text-right font-mono text-[#9aa3b2] tabular-nums">
                    {formatNum(match.home_power.rest_days, 1)}
                  </td>
                  <td className="px-4 py-2.5 text-right font-mono text-[#9aa3b2] tabular-nums">
                    {match.home_power.matches_last_14d}
                  </td>
                </tr>
                <tr>
                  <td className="px-4 py-2.5 font-medium text-[#e6e9ef]">{match.away_team} (Dep)</td>
                  <td className="px-4 py-2.5 text-right font-mono text-[#e6e9ef] tabular-nums">
                    {formatNum(match.away_power.elo_overall, 1)}
                  </td>
                  <td className="px-4 py-2.5 text-right font-mono text-[#c5ccd8] tabular-nums">
                    {formatNum(match.away_power.attack_rating, 1)}
                  </td>
                  <td className="px-4 py-2.5 text-right font-mono text-[#c5ccd8] tabular-nums">
                    {formatNum(match.away_power.defense_rating, 1)}
                  </td>
                  <td className="px-4 py-2.5 text-right font-mono text-[#9aa3b2] tabular-nums">
                    {formatNum(match.away_power.rest_days, 1)}
                  </td>
                  <td className="px-4 py-2.5 text-right font-mono text-[#9aa3b2] tabular-nums">
                    {match.away_power.matches_last_14d}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      {/* Last 5 Matches */}
      {match.home_last5_all || match.away_last5_all ? (
        <LastFiveTable
          homeTeam={match.home_team}
          awayTeam={match.away_team}
          homeAll={match.home_last5_all}
          awayAll={match.away_last5_all}
          homeVenue={match.home_last5_venue}
          awayVenue={match.away_last5_venue}
          isNeutralVenue={match.is_neutral_venue}
        />
      ) : null}

      {/* All Iddaa Markets */}
      <section className="mt-8" aria-label="Tüm İddaa Marketleri">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold uppercase tracking-wider text-[#c5ccd8]">
            İddaa Marketleri ({totalMarkets})
          </h2>
          <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="Market grupları">
            <button
              type="button"
              onClick={() => setSelectedGroup('Tümü')}
              className={`inline-flex min-h-[44px] items-center border px-3 text-xs font-medium ${
                selectedGroup === 'Tümü'
                  ? 'border-[#556075] bg-[#171b22] text-[#f4f6fa]'
                  : 'border-[#1e222a] bg-[#0e1014] text-[#9aa3b2] hover:border-[#2d3340]'
              }`}
            >
              Tümü
            </button>
            {groupedMarkets.map(({ group, items }) => (
              <button
                key={group}
                type="button"
                onClick={() => setSelectedGroup(group)}
                className={`inline-flex min-h-[44px] items-center border px-3 text-xs font-medium tabular-nums ${
                  selectedGroup === group
                    ? 'border-[#556075] bg-[#171b22] text-[#f4f6fa]'
                    : 'border-[#1e222a] bg-[#0e1014] text-[#9aa3b2] hover:border-[#2d3340]'
                }`}
              >
                {group} ({items.length})
              </button>
            ))}
          </div>
        </div>

        <div className="space-y-5">
          {visibleGroups.map(({ group, items }) => (
            <div key={group} className="border border-[#1e222a] bg-[#0d0f13]">
              <div className="border-b border-[#1e222a] bg-[#101319] px-4 py-2.5 text-xs font-semibold uppercase tracking-wider text-[#9aa3b2]">
                {group} ({items.length})
              </div>
              <div className="px-4">
                {items.map((mk, idx) => (
                  <MarketRow key={`${mk.market_key}-${mk.line ?? ''}-${idx}`} market={mk} />
                ))}
              </div>
            </div>
          ))}
        </div>
      </section>
    </main>
  );
}
