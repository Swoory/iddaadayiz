import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { Filters, type DateFilter, type QuickFilter, type SortMode } from '../components/Filters';
import { formatOdds, formatPct, formatShortDateTR, formatTimeTR, getTodayAndTomorrowTR, trCalendarDay } from '../lib/format';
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

  const { today, tomorrow } = useMemo(() => getTodayAndTomorrowTR(), []);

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

      <main className="mx-auto max-w-5xl px-4 py-4">
        {filtered.length === 0 ? (
          <div className="border border-[#1e222a] bg-[#0d0f13] px-4 py-10 text-center text-sm text-[#9aa3b2]">
            Seçili filtrelerle eşleşen maç bulunamadı.
          </div>
        ) : (
          <div className="divide-y divide-[#1e222a] border border-[#1e222a] bg-[#0d0f13]" data-testid="match-list">
            {filtered.map((m) => {
              const picks = getTopCorePicks(m);
              const isReady = m.status === 'READY' || m.status === 'PARTIAL';

              return (
                <Link
                  key={m.id}
                  to={`/mac/${m.id}`}
                  data-testid="match-row"
                  data-status={m.status}
                  className="block min-h-[64px] px-4 py-3.5 transition-colors hover:bg-[#12151b]"
                >
                  <div className="flex flex-col gap-2.5 md:flex-row md:items-center md:justify-between">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-[#848e9f]">
                        <span className="font-mono text-[#c5ccd8] tabular-nums">
                          {formatShortDateTR(m.kickoff_utc)} {formatTimeTR(m.kickoff_utc)}
                        </span>
                        <span aria-hidden="true">·</span>
                        <span className="truncate">{m.league_name}</span>
                        {m.tier === 1 ? (
                          <span className="border border-[#343c4d] px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wider text-[#d4dce8]">
                            Tier 1
                          </span>
                        ) : null}
                        {m.derby_label ? (
                          <span className="border border-[#54462c] px-1.5 py-0.5 text-[10px] font-medium text-[#dfc088]">
                            {m.derby_label}
                          </span>
                        ) : null}
                        {m.is_neutral_venue ? (
                          <span className="border border-[#363d4a] px-1.5 py-0.5 text-[10px] text-[#b4bece]">
                            Tarafsız saha
                          </span>
                        ) : null}
                        {m.sample_badge ? (
                          <span className="border border-[#54462c] px-1.5 py-0.5 text-[10px] text-[#dfc088]">
                            {m.sample_badge}
                          </span>
                        ) : null}
                      </div>

                      <div className="mt-1 text-sm font-semibold text-[#f1f4f9] sm:text-base">
                        {m.home_team} <span className="font-normal text-[#6c7586]">—</span> {m.away_team}
                      </div>

                      {!isReady ? (
                        <p className="mt-1 text-xs text-[#6c7586]">
                          {m.status_note || 'Yetersiz doğrulanmış veri — tahmin üretilmedi'}
                        </p>
                      ) : null}
                    </div>

                    {isReady && picks.length > 0 ? (
                      <div className="flex flex-wrap items-center gap-2 md:justify-end">
                        {picks.map((pk) => (
                          <div
                            key={`${pk.market_key}-${pk.line ?? ''}`}
                            className="flex items-center gap-2 border border-[#1e222a] bg-[#0a0b0d] px-2.5 py-1.5 text-xs"
                          >
                            <span className="text-[#848e9f]">{pk.market_name}:</span>
                            <span className="font-semibold text-[#f4f6fa]">{pk.primary_pick}</span>
                            <span className="font-mono text-[#c5ccd8] tabular-nums">
                              {formatPct(pk.primary_prob)}
                            </span>
                            {pk.odds_iddaa != null ? (
                              <span className="font-mono text-[#848e9f] tabular-nums">
                                ({formatOdds(pk.odds_iddaa)})
                              </span>
                            ) : null}
                            <span className="border-l border-[#1e222a] pl-2 font-mono text-[11px] text-[#9aa3b2] tabular-nums">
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
