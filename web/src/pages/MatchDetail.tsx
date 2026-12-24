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
      <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
        <Link
          to="/"
          className="inline-flex min-h-[44px] items-center rounded border border-[rgba(237,239,244,0.09)] bg-[#101216] px-3 text-xs font-medium text-[#edeff4] hover:border-[rgba(237,239,244,0.22)]"
        >
          ← Maç listesine dön
        </Link>
        <div className="mt-4 rounded-lg border border-[rgba(237,239,244,0.09)] bg-[#101216] p-6 text-sm text-[#a4aab6]">
          Maç bulunamadı veya bültenden kaldırılmış olabilir
        </div>
      </main>
    );
  }

  const totalMarkets = (match.markets ?? []).length;
  const predictedMarkets = (match.markets ?? []).filter((m) => m.status === 'PREDICTED').length;
  const visibleGroups =
    selectedGroup === 'Tümü' ? groupedMarkets : groupedMarkets.filter((g) => g.group === selectedGroup);

  return (
    <main className="mx-auto max-w-6xl px-4 py-6 sm:px-6">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <Link
          to="/"
          className="inline-flex min-h-[44px] items-center rounded border border-[rgba(237,239,244,0.09)] bg-[#101216] px-3 text-xs font-medium text-[#edeff4] hover:border-[rgba(237,239,244,0.22)]"
        >
          ← Bültene dön
        </Link>
        <span className="font-mono text-xs text-[#858c9b] tabular-nums">
          İddaa #{match.iddaa_event_id} · {formatDateTimeTR(match.kickoff_utc)}
        </span>
      </div>

      {/* Match Header & Signature Provenance Strip */}
      <section className="rounded-lg border border-[rgba(237,239,244,0.09)] bg-[#101216] p-5">
        <div className="flex flex-wrap items-center gap-2 text-xs text-[#a4aab6]">
          <span>{match.league_name}</span>
          {match.tier === 1 ? (
            <span className="rounded border border-[rgba(237,239,244,0.18)] px-2 py-0.5 text-xs text-[#edeff4]">
              Tier 1
            </span>
          ) : null}
          {match.derby_label ? (
            <span className="rounded border border-[#d4a45c]/40 px-2 py-0.5 text-xs text-[#e4c287]">
              {match.derby_label}
            </span>
          ) : null}
          {match.is_neutral_venue ? (
            <span className="rounded border border-[rgba(237,239,244,0.14)] px-2 py-0.5 text-xs text-[#d4dbe6]">
              Tarafsız saha
            </span>
          ) : null}
          {match.sample_badge ? (
            <span className="rounded border border-[#d4a45c]/40 px-2 py-0.5 text-xs text-[#e4c287]">
              {match.sample_badge}
            </span>
          ) : null}
        </div>

        <h1 className="mt-2 text-2xl font-medium tracking-tight text-[#edeff4]">
          {match.home_team} <span className="font-normal text-[#858c9b]">—</span> {match.away_team}
        </h1>

        {match.status_note && match.status !== 'READY' && match.status !== 'PARTIAL' ? (
          <p className="mt-3 border-l-2 border-[#d4a45c] pl-3 text-xs text-[#e4c287]">{match.status_note}</p>
        ) : null}

        {match.derby_note ? <p className="mt-2 text-xs text-[#a4aab6]">{match.derby_note}</p> : null}
        {match.neutral_venue_note ? <p className="mt-1 text-xs text-[#e4c287]">{match.neutral_venue_note}</p> : null}

        {match.context_notes && match.context_notes.length > 0 ? (
          <div className="mt-4 flex flex-wrap gap-x-4 gap-y-1 border-t border-[rgba(237,239,244,0.09)] pt-3 text-xs text-[#a4aab6]">
            {match.context_notes.map((n, i) => (
              <span key={i}>{n}</span>
            ))}
          </div>
        ) : null}

        <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-[rgba(237,239,244,0.09)] pt-3 text-xs text-[#858c9b] tabular-nums">
          <span>Kaynaklar: {match.provenance.map((p) => p.source).join(' + ')}</span>
          <span>
            Marketler: {predictedMarkets}/{totalMarkets} türetildi
          </span>
          {match.core_max_confidence > 0 ? <span>Çekirdek maks. güven: {match.core_max_confidence}/100</span> : null}
        </div>
      </section>

      {/* Team Power Comparison */}
      {match.home_power && match.away_power ? (
        <section className="mt-6" aria-label="Takım güç profili">
          <h2 className="mb-3 text-sm font-medium text-[#edeff4]">Takım güç profili ve dinlenme</h2>
          <div className="overflow-x-auto rounded-lg border border-[rgba(237,239,244,0.09)] bg-[#101216]">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-[rgba(237,239,244,0.09)] text-xs text-[#858c9b]">
                  <th className="px-4 py-3 font-medium">Takım</th>
                  <th className="px-4 py-3 text-right font-medium">Genel Elo</th>
                  <th className="px-4 py-3 text-right font-medium">Hücum gücü</th>
                  <th className="px-4 py-3 text-right font-medium">Savunma gücü</th>
                  <th className="px-4 py-3 text-right font-medium">Dinlenme (gün)</th>
                  <th className="px-4 py-3 text-right font-medium">Son 14g maç</th>
                </tr>
              </thead>
              <tbody>
                <tr className="border-b border-[rgba(237,239,244,0.06)]">
                  <td className="px-4 py-3 font-medium text-[#edeff4]">{match.home_team} (Ev)</td>
                  <td className="px-4 py-3 text-right font-mono text-[#edeff4] tabular-nums">
                    {formatNum(match.home_power.elo_overall, 1)}
                  </td>
                  <td className="px-4 py-3 text-right font-mono text-[#a4aab6] tabular-nums">
                    {formatNum(match.home_power.attack_rating, 1)}
                  </td>
                  <td className="px-4 py-3 text-right font-mono text-[#a4aab6] tabular-nums">
                    {formatNum(match.home_power.defense_rating, 1)}
                  </td>
                  <td className="px-4 py-3 text-right font-mono text-[#a4aab6] tabular-nums">
                    {formatNum(match.home_power.rest_days, 1)}
                  </td>
                  <td className="px-4 py-3 text-right font-mono text-[#a4aab6] tabular-nums">
                    {match.home_power.matches_last_14d}
                  </td>
                </tr>
                <tr>
                  <td className="px-4 py-3 font-medium text-[#edeff4]">{match.away_team} (Dep)</td>
                  <td className="px-4 py-3 text-right font-mono text-[#edeff4] tabular-nums">
                    {formatNum(match.away_power.elo_overall, 1)}
                  </td>
                  <td className="px-4 py-3 text-right font-mono text-[#a4aab6] tabular-nums">
                    {formatNum(match.away_power.attack_rating, 1)}
                  </td>
                  <td className="px-4 py-3 text-right font-mono text-[#a4aab6] tabular-nums">
                    {formatNum(match.away_power.defense_rating, 1)}
                  </td>
                  <td className="px-4 py-3 text-right font-mono text-[#a4aab6] tabular-nums">
                    {formatNum(match.away_power.rest_days, 1)}
                  </td>
                  <td className="px-4 py-3 text-right font-mono text-[#a4aab6] tabular-nums">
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
      <section className="mt-8" aria-label="Tüm İddaa marketleri">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-medium text-[#edeff4] tabular-nums">İddaa marketleri ({totalMarkets})</h2>
          <div className="flex flex-wrap gap-2" role="tablist" aria-label="Market grupları">
            <button
              type="button"
              onClick={() => setSelectedGroup('Tümü')}
              className={`inline-flex min-h-[44px] items-center rounded border px-3 text-xs font-medium ${
                selectedGroup === 'Tümü'
                  ? 'border-[rgba(237,239,244,0.28)] bg-[#16191f] text-[#edeff4]'
                  : 'border-[rgba(237,239,244,0.09)] bg-[#101216] text-[#a4aab6] hover:border-[rgba(237,239,244,0.18)]'
              }`}
            >
              Tümü
            </button>
            {groupedMarkets.map(({ group, items }) => (
              <button
                key={group}
                type="button"
                onClick={() => setSelectedGroup(group)}
                className={`inline-flex min-h-[44px] items-center rounded border px-3 text-xs font-medium tabular-nums ${
                  selectedGroup === group
                    ? 'border-[rgba(237,239,244,0.28)] bg-[#16191f] text-[#edeff4]'
                    : 'border-[rgba(237,239,244,0.09)] bg-[#101216] text-[#a4aab6] hover:border-[rgba(237,239,244,0.18)]'
                }`}
              >
                {group} ({items.length})
              </button>
            ))}
          </div>
        </div>

        <div className="space-y-4">
          {visibleGroups.map(({ group, items }) => (
            <div key={group} className="rounded-lg border border-[rgba(237,239,244,0.09)] bg-[#101216]">
              <div className="border-b border-[rgba(237,239,244,0.09)] bg-[#16191f] px-4 py-3 text-xs font-medium text-[#d4dbe6] tabular-nums">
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
