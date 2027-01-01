import { useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { CouponPortfolioCard } from '../components/CouponPortfolioCard';
import { Filters, type DateFilter, type QuickFilter, type SortMode } from '../components/Filters';
import { FormPills } from '../components/FormPills';
import {
  formatLongDateTR,
  formatOdds,
  formatPct,
  formatShortDateTR,
  formatTL,
  formatTimeTR,
  getTodayAndTomorrowTR,
  trCalendarDay,
} from '../lib/format';
import type { MatchPredictionRecord, PublicBankroll, PublicSnapshot } from '../lib/types';

interface MatchListProps {
  snapshot: PublicSnapshot;
  bankroll: PublicBankroll;
  globalSearch: string;
  onGlobalSearch: (v: string) => void;
  onOpenDrawer: (matchId: string) => void;
}

function getTopCorePicks(match: MatchPredictionRecord) {
  const core = (match.markets ?? []).filter(
    (mk) => mk.is_core_market && mk.status === 'PREDICTED' && mk.primary_pick != null,
  );
  core.sort((a, b) => (b.confidence_score ?? 0) - (a.confidence_score ?? 0));
  return core.slice(0, 2);
}

function hasPositiveEv(match: MatchPredictionRecord): boolean {
  return (match.markets ?? []).some(
    (mk) =>
      mk.status === 'PREDICTED' &&
      (mk.outcomes ?? []).some((o) => o.is_tradable !== false && (o.ev ?? -1) >= 0.03),
  );
}

export function MatchList({
  snapshot,
  bankroll,
  globalSearch,
  onGlobalSearch,
  onOpenDrawer,
}: MatchListProps) {
  const [searchParams, setSearchParams] = useSearchParams();
  const viewParam = searchParams.get('view');

  const [dateFilter, setDateFilter] = useState<DateFilter>('all');
  const [quickFilter, setQuickFilter] = useState<QuickFilter>(viewParam === 'ready' ? 'ready' : 'all');
  const [leagueFilter, setLeagueFilter] = useState<string>('ALL');
  const [sortMode, setSortMode] = useState<SortMode>('time');

  const handleQuickFilter = (next: QuickFilter) => {
    setQuickFilter(next);
    if (viewParam === 'ready' && next !== 'ready') {
      const nextParams = new URLSearchParams(searchParams);
      nextParams.delete('view');
      setSearchParams(nextParams, { replace: true });
    }
  };

  useEffect(() => {
    if (viewParam === 'ready') {
      setQuickFilter('ready');
    } else if (viewParam === null && quickFilter === 'ready') {
      setQuickFilter('all');
    }
  }, [viewParam]);

  const [{ today, tomorrow }, setTrDays] = useState(() => getTodayAndTomorrowTR());

  useEffect(() => {
    const refreshDays = () => {
      const next = getTodayAndTomorrowTR();
      setTrDays((prev) => (prev.today === next.today && prev.tomorrow === next.tomorrow ? prev : next));
    };
    const timer = window.setInterval(refreshDays, 60_000);
    const onVisibility = () => {
      if (document.visibilityState === 'visible') refreshDays();
    };
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', onVisibility);
    };
  }, []);

  const matchToCouponSlots = useMemo(() => {
    const map = new Map<string, number[]>();
    for (const c of bankroll.active_coupons ?? []) {
      for (const l of c.legs ?? []) {
        const arr = map.get(l.match_id) ?? [];
        if (!arr.includes(c.slot)) arr.push(c.slot);
        map.set(l.match_id, arr);
      }
    }
    return map;
  }, [bankroll.active_coupons]);

  const leagues = useMemo(() => {
    const set = new Set<string>();
    for (const m of snapshot.matches) set.add(m.league_name);
    return Array.from(set).sort((a, b) => a.localeCompare(b, 'tr'));
  }, [snapshot.matches]);

  const topSpotlightMatches = useMemo(() => {
    return snapshot.matches
      .filter((m) => m.status === 'READY' || m.status === 'PARTIAL')
      .sort((a, b) => (b.core_max_confidence ?? 0) - (a.core_max_confidence ?? 0))
      .slice(0, 5);
  }, [snapshot.matches]);

  const filtered = useMemo(() => {
    const q = globalSearch.trim().toLocaleLowerCase('tr');
    const list = snapshot.matches.filter((m) => {
      if (dateFilter === 'today' && trCalendarDay(m.kickoff_utc) !== today) return false;
      if (dateFilter === 'tomorrow' && trCalendarDay(m.kickoff_utc) !== tomorrow) return false;

      if (quickFilter === 'tier1' && m.tier !== 1) return false;
      if (quickFilter === 'derby' && !m.derby_label) return false;
      if (quickFilter === 'ready' && m.status !== 'READY' && m.status !== 'PARTIAL') return false;
      if (quickFilter === 'coupons' && !matchToCouponSlots.has(m.id)) return false;
      if (quickFilter === 'ev' && !hasPositiveEv(m)) return false;

      if (leagueFilter !== 'ALL' && m.league_name !== leagueFilter) return false;

      if (q) {
        const hay = `${m.home_team} ${m.away_team} ${m.league_name}`.toLocaleLowerCase('tr');
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    list.sort((a, b) => {
      if (sortMode === 'confidence') {
        const diff = (b.core_max_confidence ?? 0) - (a.core_max_confidence ?? 0);
        if (diff !== 0) return diff;
      }
      return Date.parse(a.kickoff_utc) - Date.parse(b.kickoff_utc);
    });
    return list;
  }, [snapshot.matches, dateFilter, quickFilter, leagueFilter, globalSearch, sortMode, today, tomorrow, matchToCouponSlots]);

  const totalPotential = (bankroll.active_coupons ?? []).reduce((s, c) => s + (c.potential_payout_tl || 0), 0);
  const riskPct =
    bankroll.total_equity_tl > 0
      ? Math.round((bankroll.reserved_in_open_coupons_tl / bankroll.total_equity_tl) * 100)
      : 0;

  return (
    <main className="mx-auto flex max-w-[1260px] flex-col gap-6 px-4 py-6 lg:px-8 lg:py-7">
      {/* Prototip 1 Page Heading */}
      <div>
        <div className="text-xs text-[#85858b]">
          {viewParam === 'ready' ? 'Analiz hazır maçlar' : 'Genel bakış'}
        </div>
        <h1 className="mt-1 flex flex-wrap items-baseline gap-x-2.5 gap-y-1 text-2xl font-medium tracking-tight text-[#ededed] sm:text-3xl">
          <span>{formatLongDateTR(snapshot.generated_at_utc)}</span>
          <span className="text-base font-normal text-[#85858b] sm:text-lg tabular-nums">
            {snapshot.active_season} Sezonu · Tur #{bankroll.current_round_id}
          </span>
        </h1>
      </div>

      {/* Prototip 1 Top 3 Stat Cards */}
      {viewParam !== 'ready' ? (
        <>
          <section className="grid grid-cols-1 gap-4 md:grid-cols-12" aria-label="Özet göstergeler">
            <div className="flex flex-col justify-between gap-4 rounded-xl border border-white/[0.08] bg-[#19191b] p-5 sm:flex-row sm:items-center md:col-span-6">
              <div className="min-w-0">
                <div className="text-xs text-[#a1a1a6]">Otonom sanal kasa</div>
                <div className="mt-2 font-mono text-2xl font-medium tracking-tight text-[#ededed] tabular-nums sm:text-3xl">
                  {formatTL(bankroll.total_equity_tl)}
                </div>
                <div className="mt-1.5 text-xs text-[#85858b] tabular-nums">
                  <strong className="font-medium text-[#4cc38a]">{formatTL(bankroll.available_balance_tl)} nakit</strong>{' '}
                  · {formatTL(bankroll.reserved_in_open_coupons_tl)} açık kuponda
                </div>
              </div>

              {/* Flat Matte Graphite Kasa Badge (Zero Gradient, Zero Shadow) */}
              <div className="flex w-full shrink-0 flex-col justify-between rounded-xl border border-white/[0.12] bg-[#222225] p-3.5 sm:h-[104px] sm:w-[186px]">
                <div className="flex items-center justify-between">
                  <span
                    className="h-4 w-6 rounded border border-white/[0.20] bg-[#19191b]"
                    aria-hidden="true"
                  />
                  <span className="font-mono text-[10px] text-[#a1a1a6] tabular-nums">
                    TUR #{String(bankroll.current_round_id).padStart(2, '0')}
                  </span>
                </div>
                <div className="mt-3 sm:mt-0">
                  <div className="font-mono text-[11px] font-medium text-[#ededed] tabular-nums">
                    {bankroll.open_coupons_count} KOMBİNE · %{riskPct} RİSK
                  </div>
                  <div className="mt-0.5 font-mono text-[10px] text-[#85858b] tabular-nums">
                    MİN 100 TL · ROI {bankroll.roi_pct >= 0 ? '+' : ''}
                    {bankroll.roi_pct.toFixed(1)}%
                  </div>
                </div>
              </div>
            </div>

            <div className="rounded-xl border border-white/[0.08] bg-[#19191b] p-5 md:col-span-3">
              <div className="text-xs text-[#a1a1a6]">Aktif kombine</div>
              <div className="mt-2 font-mono text-2xl font-medium tracking-tight text-[#ededed] tabular-nums sm:text-3xl">
                {String(bankroll.open_coupons_count).padStart(2, '0')}
              </div>
              <div className="mt-1.5 text-xs text-[#85858b] tabular-nums">
                <strong className="font-medium text-[#4cc38a]">{formatTL(totalPotential)}</strong> olası dönüş
              </div>
            </div>

            <div className="rounded-xl border border-white/[0.08] bg-[#19191b] p-5 md:col-span-3">
              <div className="text-xs text-[#a1a1a6]">Analiz hazır</div>
              <div className="mt-2 font-mono text-2xl font-medium tracking-tight text-[#ededed] tabular-nums sm:text-3xl">
                {snapshot.ready_count}
              </div>
              <div className="mt-1.5 text-xs text-[#85858b] tabular-nums">
                {snapshot.tier1_count} Tier 1 · {snapshot.match_count} bülten
              </div>
            </div>
          </section>

          {/* Prototip 1 Center 2-Column Grid: Logical Coupon Portfolio Matrix + Top Spotlight Predictions */}
          <div className="grid grid-cols-1 items-start gap-4 xl:grid-cols-12">
            <div className="xl:col-span-7">
              <CouponPortfolioCard bankroll={bankroll} />
            </div>

            <section
              aria-label="Öne çıkan model tahminleri"
              className="rounded-xl border border-white/[0.08] bg-[#19191b] p-5 xl:col-span-5"
            >
              <div className="flex items-center justify-between gap-2 pb-2">
                <div className="text-xs text-[#a1a1a6]">Öne çıkan model tahminleri</div>
                <button
                  type="button"
                  onClick={() => setQuickFilter('ready')}
                  className="inline-flex min-h-[44px] items-center rounded-lg border border-white/[0.10] bg-[#222225] px-3 text-xs font-medium text-[#ededed] hover:border-white/[0.22]"
                >
                  Tümü ({snapshot.ready_count})
                </button>
              </div>

              {topSpotlightMatches.length === 0 ? (
                <div className="py-8 text-center text-xs text-[#85858b]">Analiz hazır maç bulunmuyor.</div>
              ) : (
                <div className="divide-y divide-white/[0.06] border-t border-white/[0.08]">
                  {topSpotlightMatches.map((m) => {
                    const pk = getTopCorePicks(m)[0];
                    const slots = matchToCouponSlots.get(m.id) ?? [];
                    return (
                      <button
                        key={m.id}
                        type="button"
                        onClick={() => onOpenDrawer(m.id)}
                        className="flex min-h-[56px] w-full items-center justify-between gap-3 py-3 text-left hover:bg-white/[0.02]"
                      >
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-1.5 font-mono text-[11px] text-[#85858b] tabular-nums">
                            <span>
                              {formatShortDateTR(m.kickoff_utc)} · {formatTimeTR(m.kickoff_utc)}
                            </span>
                            <span>·</span>
                            <span className="truncate">{m.league_name}</span>
                            {slots.length > 0 ? (
                              <span className="rounded border border-[#d4a45c]/35 bg-[#d4a45c]/10 px-1.5 py-0.5 text-[10px] text-[#e4c287]">
                                K{slots.join(', K')}
                              </span>
                            ) : null}
                          </div>
                          <div className="mt-1 truncate text-sm font-medium text-[#ededed]">
                            {m.home_team} — {m.away_team}
                          </div>
                        </div>

                        {pk ? (
                          <span className="shrink-0 rounded-lg border border-[#4cc38a]/35 bg-[#4cc38a]/10 px-2.5 py-1.5 font-mono text-xs text-[#4cc38a] tabular-nums">
                            {pk.primary_pick} · {formatOdds(pk.odds_iddaa)}
                          </span>
                        ) : null}
                      </button>
                    );
                  })}
                </div>
              )}
            </section>
          </div>
        </>
      ) : null}

      {/* Full Filterable Match Bulletin */}
      <div className="space-y-4">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="text-base font-medium text-[#ededed]">Maç bülteni</h2>
          <span className="font-mono text-xs text-[#85858b] tabular-nums">
            {filtered.length}/{snapshot.match_count} maç
          </span>
        </div>

        <Filters
          dateFilter={dateFilter}
          onDateFilter={setDateFilter}
          quickFilter={quickFilter}
          onQuickFilter={handleQuickFilter}
          leagueFilter={leagueFilter}
          onLeagueFilter={setLeagueFilter}
          leagues={leagues}
          search={globalSearch}
          onSearch={onGlobalSearch}
          sortMode={sortMode}
          onSortMode={setSortMode}
          totalVisible={filtered.length}
        />

        {filtered.length === 0 ? (
          <div className="rounded-xl border border-white/[0.08] bg-[#19191b] px-4 py-12 text-center text-sm text-[#a1a1a6]">
            Seçili filtrelerle eşleşen maç bulunamadı
          </div>
        ) : (
          <div
            className="divide-y divide-white/[0.06] rounded-xl border border-white/[0.08] bg-[#19191b]"
            data-testid="match-list"
          >
            {filtered.map((m) => {
              const picks = getTopCorePicks(m);
              const isReady = m.status === 'READY' || m.status === 'PARTIAL';
              const slots = matchToCouponSlots.get(m.id) ?? [];

              return (
                <Link
                  key={m.id}
                  to={`/mac/${m.id}`}
                  data-testid="match-row"
                  data-status={m.status}
                  className="block min-h-[68px] px-4 py-4 hover:bg-white/[0.03]"
                >
                  <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-[#85858b]">
                        <span className="font-mono text-[#d4d4d8] tabular-nums">
                          {formatShortDateTR(m.kickoff_utc)} {formatTimeTR(m.kickoff_utc)}
                        </span>
                        <span aria-hidden="true">·</span>
                        <span className="truncate text-[#a1a1a6]">{m.league_name}</span>
                        {m.tier === 1 ? (
                          <span className="rounded border border-white/[0.16] px-1.5 py-0.5 text-[11px] text-[#ededed]">
                            Tier 1
                          </span>
                        ) : null}
                        {slots.length > 0 ? (
                          <span className="rounded border border-[#4cc38a]/35 bg-[#4cc38a]/10 px-1.5 py-0.5 font-mono text-[11px] text-[#4cc38a]">
                            Kupon K{slots.join(', K')}
                          </span>
                        ) : null}
                        {m.derby_label ? (
                          <span className="rounded border border-[#d4a45c]/40 px-1.5 py-0.5 text-[11px] text-[#e4c287]">
                            {m.derby_label}
                          </span>
                        ) : null}
                        {m.is_neutral_venue ? (
                          <span className="rounded border border-white/[0.14] px-1.5 py-0.5 text-[11px] text-[#a1a1a6]">
                            Tarafsız saha
                          </span>
                        ) : null}
                        {m.sample_badge ? (
                          <span className="rounded border border-[#d4a45c]/40 px-1.5 py-0.5 text-[11px] text-[#e4c287]">
                            {m.sample_badge}
                          </span>
                        ) : null}
                      </div>

                      <div className="mt-1.5 flex flex-wrap items-center gap-3">
                        <span className="text-base font-medium text-[#ededed]">
                          {m.home_team} <span className="font-normal text-[#85858b]">—</span> {m.away_team}
                        </span>
                        {isReady && m.home_last5_all?.matches?.length ? (
                          <span className="hidden items-center gap-1.5 sm:inline-flex">
                            <FormPills agg={m.home_last5_all} compact />
                          </span>
                        ) : null}
                      </div>

                      {!isReady ? (
                        <p className="mt-1 text-xs text-[#85858b]">
                          {m.status_note || 'Yetersiz doğrulanmış veri — tahmin üretilmedi'}
                        </p>
                      ) : null}
                    </div>

                    {isReady && picks.length > 0 ? (
                      <div className="flex flex-wrap items-center gap-2 md:justify-end">
                        {picks.map((pk) => (
                          <div
                            key={`${pk.market_key}-${pk.line ?? ''}`}
                            className="flex flex-wrap items-center gap-2 rounded-lg border border-white/[0.08] bg-[#141415] px-3 py-2 text-xs"
                          >
                            <span className="text-[#85858b]">{pk.market_name}:</span>
                            <span className="font-medium text-[#ededed]">{pk.primary_pick}</span>
                            <span className="font-mono text-[#4cc38a] tabular-nums">
                              {formatPct(pk.primary_prob)}
                            </span>
                            {pk.odds_iddaa != null ? (
                              <span className="font-mono text-[#a1a1a6] tabular-nums">
                                ({formatOdds(pk.odds_iddaa)})
                              </span>
                            ) : null}
                            <span className="border-l border-white/[0.08] pl-2 font-mono text-xs text-[#a1a1a6] tabular-nums">
                              G:{pk.confidence_score}
                            </span>
                          </div>
                        ))}
                      </div>
                    ) : null}
                  </div>
                </Link>
              );
            })}
          </div>
        )}
      </div>
    </main>
  );
}
