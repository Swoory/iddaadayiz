import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { Filters, type DateFilter, type QuickFilter, type SortMode } from '../components/Filters';
import {
  formatOdds,
  formatPct,
  formatShortDateTR,
  formatTimeTR,
  getTodayAndTomorrowTR,
  trCalendarDay,
} from '../lib/format';
import type { MatchPredictionRecord, PublicSnapshot } from '../lib/types';

interface MatchListProps {
  snapshot: PublicSnapshot;
}

function getTopCorePicks(match: MatchPredictionRecord) {
  const core = (match.markets ?? []).filter(
    (mk) => mk.is_core_market && mk.status === 'PREDICTED' && mk.primary_pick != null,
  );
  core.sort((a, b) => (b.confidence_score ?? 0) - (a.confidence_score ?? 0));
  return core.slice(0, 2);
}

export function MatchList({ snapshot }: MatchListProps) {
  const [dateFilter, setDateFilter] = useState<DateFilter>('all');
  const [quickFilter, setQuickFilter] = useState<QuickFilter>('all');
  const [leagueFilter, setLeagueFilter] = useState<string>('ALL');
  const [search, setSearch] = useState<string>('');
  const [sortMode, setSortMode] = useState<SortMode>('time');

  const leagues = useMemo(() => {
    const set = new Set<string>();
    for (const m of snapshot.matches) set.add(m.league_name);
    return Array.from(set).sort((a, b) => a.localeCompare(b, 'tr'));
  }, [snapshot.matches]);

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

  const filtered = useMemo(() => {
    const q = search.trim().toLocaleLowerCase('tr');
    const list = snapshot.matches.filter((m) => {
      if (dateFilter === 'today' && trCalendarDay(m.kickoff_utc) !== today) return false;
      if (dateFilter === 'tomorrow' && trCalendarDay(m.kickoff_utc) !== tomorrow) return false;

      if (quickFilter === 'tier1' && m.tier !== 1) return false;
      if (quickFilter === 'derby' && !m.derby_label) return false;
      if (quickFilter === 'ready' && m.status !== 'READY' && m.status !== 'PARTIAL') return false;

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
  }, [snapshot.matches, dateFilter, quickFilter, leagueFilter, search, sortMode, today, tomorrow]);

  return (
    <div>
      <Filters
        dateFilter={dateFilter}
        onDateFilter={setDateFilter}
        quickFilter={quickFilter}
        onQuickFilter={setQuickFilter}
        leagueFilter={leagueFilter}
        onLeagueFilter={setLeagueFilter}
        leagues={leagues}
        search={search}
        onSearch={setSearch}
        sortMode={sortMode}
        onSortMode={setSortMode}
        totalVisible={filtered.length}
      />

      <main className="mx-auto max-w-6xl px-4 py-4 sm:px-6">
        {filtered.length === 0 ? (
          <div className="rounded-lg border border-[rgba(237,239,244,0.09)] bg-[#101216] px-4 py-12 text-center text-sm text-[#a4aab6]">
            Seçili filtrelerle eşleşen maç bulunamadı
          </div>
        ) : (
          <div
            className="divide-y divide-[rgba(237,239,244,0.09)] rounded-lg border border-[rgba(237,239,244,0.09)] bg-[#101216]"
            data-testid="match-list"
          >
            {filtered.map((m) => {
              const picks = getTopCorePicks(m);
              const isReady = m.status === 'READY' || m.status === 'PARTIAL';

              return (
                <Link
                  key={m.id}
                  to={`/mac/${m.id}`}
                  data-testid="match-row"
                  data-status={m.status}
                  className="block min-h-[68px] px-4 py-4 hover:bg-[#16191f]"
                >
                  <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-[#858c9b]">
                        <span className="font-mono text-[#d4dbe6] tabular-nums">
                          {formatShortDateTR(m.kickoff_utc)} {formatTimeTR(m.kickoff_utc)}
                        </span>
                        <span aria-hidden="true">·</span>
                        <span className="truncate text-[#a4aab6]">{m.league_name}</span>
                        {m.tier === 1 ? (
                          <span className="rounded border border-[rgba(237,239,244,0.18)] px-1.5 py-0.5 text-xs text-[#edeff4]">
                            Tier 1
                          </span>
                        ) : null}
                        {m.derby_label ? (
                          <span className="rounded border border-[#d4a45c]/40 px-1.5 py-0.5 text-xs text-[#e4c287]">
                            {m.derby_label}
                          </span>
                        ) : null}
                        {m.is_neutral_venue ? (
                          <span className="rounded border border-[rgba(237,239,244,0.14)] px-1.5 py-0.5 text-xs text-[#a4aab6]">
                            Tarafsız saha
                          </span>
                        ) : null}
                        {m.sample_badge ? (
                          <span className="rounded border border-[#d4a45c]/40 px-1.5 py-0.5 text-xs text-[#e4c287]">
                            {m.sample_badge}
                          </span>
                        ) : null}
                      </div>

                      <div className="mt-1 text-base font-medium text-[#edeff4]">
                        {m.home_team} <span className="font-normal text-[#858c9b]">—</span> {m.away_team}
                      </div>

                      {!isReady ? (
                        <p className="mt-1 text-xs text-[#858c9b]">
                          {m.status_note || 'Yetersiz doğrulanmış veri — tahmin üretilmedi'}
                        </p>
                      ) : null}
                    </div>

                    {isReady && picks.length > 0 ? (
                      <div className="flex flex-wrap items-center gap-2 md:justify-end">
                        {picks.map((pk) => (
                          <div
                            key={`${pk.market_key}-${pk.line ?? ''}`}
                            className="flex flex-wrap items-center gap-2 rounded border border-[rgba(237,239,244,0.09)] bg-[#0b0c0f] px-3 py-2 text-xs"
                          >
                            <span className="text-[#858c9b]">{pk.market_name}:</span>
                            <span className="font-medium text-[#edeff4]">{pk.primary_pick}</span>
                            <span className="font-mono text-[#d4dbe6] tabular-nums">
                              {formatPct(pk.primary_prob)}
                            </span>
                            {pk.odds_iddaa != null ? (
                              <span className="font-mono text-[#a4aab6] tabular-nums">
                                ({formatOdds(pk.odds_iddaa)})
                              </span>
                            ) : null}
                            <span className="border-l border-[rgba(237,239,244,0.09)] pl-2 font-mono text-xs text-[#a4aab6] tabular-nums">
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
      </main>
    </div>
  );
}
