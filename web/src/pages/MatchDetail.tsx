import { useMemo, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { FormPills } from '../components/FormPills';
import { LastFiveTable } from '../components/LastFiveTable';
import { MarketRow } from '../components/MarketRow';
import { formatDateTimeTR, formatNum, formatPct } from '../lib/format';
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

type MarketTabFilter = MarketGroup | 'Tümü' | 'Popüler' | '+EV Fırsat';

export function MatchDetail({ snapshot }: MatchDetailProps) {
  const { id } = useParams<{ id: string }>();
  const [selectedTab, setSelectedTab] = useState<MarketTabFilter>('Tümü');

  const match = useMemo(() => snapshot.matches.find((m) => m.id === id), [snapshot.matches, id]);

  const msSplit = useMemo(() => {
    if (!match) return null;
    const ms = (match.markets ?? []).find((x) => x.market_key === '1_1' && x.status === 'PREDICTED');
    if (!ms?.outcomes) return null;
    let p1 = 0;
    let px = 0;
    let p2 = 0;
    for (const o of ms.outcomes) {
      if (o.name === '1') p1 = o.p_model ?? 0;
      else if (o.name === '0' || o.name === 'X') px = o.p_model ?? 0;
      else if (o.name === '2') p2 = o.p_model ?? 0;
    }
    return p1 + px + p2 > 0 ? { p1, px, p2 } : null;
  }, [match]);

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
      <main className="mx-auto max-w-[1260px] px-4 py-8 lg:px-8">
        <Link
          to="/"
          className="inline-flex min-h-[44px] items-center rounded-lg border border-white/[0.08] bg-[#19191b] px-3.5 text-xs font-medium text-[#ededed] hover:border-white/[0.22]"
        >
          ← Maç listesine dön
        </Link>
        <div className="mt-4 rounded-xl border border-white/[0.08] bg-[#19191b] p-6 text-sm text-[#a1a1a6]">
          Maç bulunamadı veya bültenden kaldırılmış olabilir
        </div>
      </main>
    );
  }

  const totalMarkets = (match.markets ?? []).length;
  const predictedMarkets = (match.markets ?? []).filter((m) => m.status === 'PREDICTED').length;

  const visibleGroups = (() => {
    if (selectedTab === 'Tümü') return groupedMarkets;
    if (selectedTab === 'Popüler') {
      const pop = (match.markets ?? []).filter(
        (mk) =>
          mk.status === 'PREDICTED' &&
          (mk.is_core_market || ['2_101', '2_603', '2_604', '2_87', '2_90'].includes(mk.market_key)),
      );
      return pop.length > 0 ? [{ group: 'Popüler marketler' as string, items: pop }] : [];
    }
    if (selectedTab === '+EV Fırsat') {
      const evItems = (match.markets ?? []).filter(
        (mk) =>
          mk.status === 'PREDICTED' &&
          (mk.outcomes ?? []).some((o) => o.is_tradable !== false && (o.ev ?? -1) >= 0.03),
      );
      return evItems.length > 0 ? [{ group: '+EV değerli marketler' as string, items: evItems }] : [];
    }
    return groupedMarkets.filter((g) => g.group === selectedTab);
  })();

  const tabBtn = (active: boolean) =>
    `inline-flex min-h-[44px] items-center rounded-lg border px-3 text-xs font-medium tabular-nums ${
      active
        ? 'border-white/[0.22] bg-[#222225] text-[#ededed]'
        : 'border-white/[0.08] bg-[#19191b] text-[#a1a1a6] hover:border-white/[0.16] hover:text-[#ededed]'
    }`;

  return (
    <main className="mx-auto max-w-[1260px] px-4 py-6 lg:px-8 lg:py-7">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <Link
          to="/"
          className="inline-flex min-h-[44px] items-center rounded-lg border border-white/[0.08] bg-[#19191b] px-3.5 text-xs font-medium text-[#ededed] hover:border-white/[0.22]"
        >
          ← Bültene dön
        </Link>
        <span className="font-mono text-xs text-[#85858b] tabular-nums">
          İddaa #{match.iddaa_event_id} · {formatDateTimeTR(match.kickoff_utc)}
        </span>
      </div>

      {/* Match Header & 1X2 Probability Split */}
      <section className="rounded-xl border border-white/[0.08] bg-[#19191b] p-5">
        <div className="flex flex-wrap items-center gap-2 text-xs text-[#a1a1a6]">
          <span>{match.league_name}</span>
          {match.tier === 1 ? (
            <span className="rounded border border-white/[0.16] px-2 py-0.5 text-xs text-[#ededed]">
              Tier 1
            </span>
          ) : null}
          {match.derby_label ? (
            <span className="rounded border border-[#d4a45c]/40 px-2 py-0.5 text-xs text-[#e4c287]">
              {match.derby_label}
            </span>
          ) : null}
          {match.is_neutral_venue ? (
            <span className="rounded border border-white/[0.14] px-2 py-0.5 text-xs text-[#d4d4d8]">
              Tarafsız saha
            </span>
          ) : null}
          {match.sample_badge ? (
            <span className="rounded border border-[#d4a45c]/40 px-2 py-0.5 text-xs text-[#e4c287]">
              {match.sample_badge}
            </span>
          ) : null}
        </div>

        <h1 className="mt-2 text-2xl font-medium tracking-tight text-[#ededed] sm:text-3xl">
          {match.home_team} <span className="font-normal text-[#85858b]">—</span> {match.away_team}
        </h1>

        {msSplit ? (
          <div className="mt-4 rounded-lg border border-white/[0.06] bg-[#141415] p-3.5">
            <div className="flex justify-between font-mono text-xs font-medium tabular-nums">
              <span className="text-[#4cc38a]">
                {match.home_team} {formatPct(msSplit.p1)}
              </span>
              <span className="text-[#a1a1a6]">Beraberlik {formatPct(msSplit.px)}</span>
              <span className="text-[#60a5fa]">
                {match.away_team} {formatPct(msSplit.p2)}
              </span>
            </div>
            <div className="mt-2 flex h-2 gap-0.5 overflow-hidden rounded-sm bg-[#19191b]">
              <div style={{ width: `${(msSplit.p1 * 100).toFixed(1)}%` }} className="bg-[#4cc38a]" />
              <div style={{ width: `${(msSplit.px * 100).toFixed(1)}%` }} className="bg-[#64748b]" />
              <div style={{ width: `${(msSplit.p2 * 100).toFixed(1)}%` }} className="bg-[#60a5fa]" />
            </div>
          </div>
        ) : null}

        {match.status_note && match.status !== 'READY' && match.status !== 'PARTIAL' ? (
          <p className="mt-3 border-l-2 border-[#d4a45c] pl-3 text-xs text-[#e4c287]">{match.status_note}</p>
        ) : null}

        {match.derby_note ? <p className="mt-2 text-xs text-[#a1a1a6]">{match.derby_note}</p> : null}
        {match.neutral_venue_note ? <p className="mt-1 text-xs text-[#e4c287]">{match.neutral_venue_note}</p> : null}

        {match.context_notes && match.context_notes.length > 0 ? (
          <div className="mt-4 flex flex-wrap gap-x-4 gap-y-1 border-t border-white/[0.08] pt-3 text-xs text-[#a1a1a6]">
            {match.context_notes.map((n, i) => (
              <span key={i}>{n}</span>
            ))}
          </div>
        ) : null}

        <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-white/[0.08] pt-3 text-xs text-[#85858b] tabular-nums">
          <span>Kaynaklar: {match.provenance.map((p) => p.source).join(' + ')}</span>
          <span>
            Marketler: {predictedMarkets}/{totalMarkets} türetildi
          </span>
          {match.core_max_confidence > 0 ? <span>Çekirdek maks. güven: {match.core_max_confidence}/100</span> : null}
        </div>
      </section>

      {/* Team Power Comparison + Form Pills */}
      {match.home_power && match.away_power ? (
        <section className="mt-6" aria-label="Takım güç profili">
          <h2 className="mb-3 text-sm font-medium text-[#ededed]">Takım güç profili ve dinlenme</h2>
          <div className="overflow-x-auto rounded-xl border border-white/[0.08] bg-[#19191b]">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-white/[0.08] text-xs text-[#85858b]">
                  <th className="px-4 py-3 font-medium">Takım</th>
                  <th className="px-4 py-3 font-medium">Son 5 form</th>
                  <th className="px-4 py-3 text-right font-medium">Genel Elo</th>
                  <th className="px-4 py-3 text-right font-medium">Hücum gücü</th>
                  <th className="px-4 py-3 text-right font-medium">Savunma gücü</th>
                  <th className="px-4 py-3 text-right font-medium">Dinlenme (gün)</th>
                  <th className="px-4 py-3 text-right font-medium">Son 14g maç</th>
                </tr>
              </thead>
              <tbody>
                <tr className="border-b border-white/[0.06]">
                  <td className="px-4 py-3 font-medium text-[#ededed]">{match.home_team} (Ev)</td>
                  <td className="px-4 py-3">
                    <FormPills agg={match.home_last5_all} compact />
                  </td>
                  <td className="px-4 py-3 text-right font-mono text-[#ededed] tabular-nums">
                    {formatNum(match.home_power.elo_overall, 1)}
                  </td>
                  <td className="px-4 py-3 text-right font-mono text-[#a1a1a6] tabular-nums">
                    {formatNum(match.home_power.attack_rating, 1)}
                  </td>
                  <td className="px-4 py-3 text-right font-mono text-[#a1a1a6] tabular-nums">
                    {formatNum(match.home_power.defense_rating, 1)}
                  </td>
                  <td className="px-4 py-3 text-right font-mono text-[#a1a1a6] tabular-nums">
                    {formatNum(match.home_power.rest_days, 1)}
                  </td>
                  <td className="px-4 py-3 text-right font-mono text-[#a1a1a6] tabular-nums">
                    {match.home_power.matches_last_14d}
                  </td>
                </tr>
                <tr>
                  <td className="px-4 py-3 font-medium text-[#ededed]">{match.away_team} (Dep)</td>
                  <td className="px-4 py-3">
                    <FormPills agg={match.away_last5_all} compact />
                  </td>
                  <td className="px-4 py-3 text-right font-mono text-[#ededed] tabular-nums">
                    {formatNum(match.away_power.elo_overall, 1)}
                  </td>
                  <td className="px-4 py-3 text-right font-mono text-[#a1a1a6] tabular-nums">
                    {formatNum(match.away_power.attack_rating, 1)}
                  </td>
                  <td className="px-4 py-3 text-right font-mono text-[#a1a1a6] tabular-nums">
                    {formatNum(match.away_power.defense_rating, 1)}
                  </td>
                  <td className="px-4 py-3 text-right font-mono text-[#a1a1a6] tabular-nums">
                    {formatNum(match.away_power.rest_days, 1)}
                  </td>
                  <td className="px-4 py-3 text-right font-mono text-[#a1a1a6] tabular-nums">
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
          <h2 className="text-sm font-medium text-[#ededed] tabular-nums">İddaa marketleri ({totalMarkets})</h2>
          <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="Market grupları">
            <button type="button" onClick={() => setSelectedTab('Tümü')} className={tabBtn(selectedTab === 'Tümü')}>
              Tümü
            </button>
            <button
              type="button"
              onClick={() => setSelectedTab('Popüler')}
              className={tabBtn(selectedTab === 'Popüler')}
            >
              Popüler
            </button>
            <button
              type="button"
              onClick={() => setSelectedTab('+EV Fırsat')}
              className={tabBtn(selectedTab === '+EV Fırsat')}
            >
              +EV Fırsat
            </button>
            {groupedMarkets.map(({ group, items }) => (
              <button
                key={group}
                type="button"
                onClick={() => setSelectedTab(group)}
                className={tabBtn(selectedTab === group)}
              >
                {group} ({items.length})
              </button>
            ))}
          </div>
        </div>

        <div className="space-y-4">
          {visibleGroups.length === 0 ? (
            <div className="rounded-xl border border-white/[0.08] bg-[#19191b] px-4 py-10 text-center text-xs text-[#a1a1a6]">
              Bu sekmede market bulunamadı.
            </div>
          ) : (
            visibleGroups.map(({ group, items }) => (
              <div key={group} className="rounded-xl border border-white/[0.08] bg-[#19191b]">
                <div className="border-b border-white/[0.08] bg-[#222225] px-4 py-3 text-xs font-medium text-[#d4d4d8] tabular-nums">
                  {group} ({items.length})
                </div>
                <div className="px-4">
                  {items.map((mk, idx) => (
                    <MarketRow key={`${mk.market_key}-${mk.line ?? ''}-${idx}`} market={mk} />
                  ))}
                </div>
              </div>
            ))
          )}
        </div>
      </section>
    </main>
  );
}
