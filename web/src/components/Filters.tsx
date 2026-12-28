export type DateFilter = 'today' | 'tomorrow' | 'all';
export type QuickFilter = 'all' | 'ready' | 'tier1' | 'coupons' | 'ev' | 'derby';
export type SortMode = 'time' | 'confidence';

interface FiltersProps {
  dateFilter: DateFilter;
  onDateFilter: (v: DateFilter) => void;
  quickFilter: QuickFilter;
  onQuickFilter: (v: QuickFilter) => void;
  leagueFilter: string;
  onLeagueFilter: (v: string) => void;
  leagues: string[];
  search: string;
  onSearch: (v: string) => void;
  sortMode: SortMode;
  onSortMode: (v: SortMode) => void;
  totalVisible: number;
}

export function Filters({
  dateFilter,
  onDateFilter,
  quickFilter,
  onQuickFilter,
  leagueFilter,
  onLeagueFilter,
  leagues,
  search,
  onSearch,
  sortMode,
  onSortMode,
  totalVisible,
}: FiltersProps) {
  const btnCls = (active: boolean) =>
    `inline-flex min-h-[44px] items-center justify-center rounded-lg border px-3 text-xs font-medium ${
      active
        ? 'border-white/[0.22] bg-[#222225] text-[#ededed]'
        : 'border-white/[0.08] bg-[#141415] text-[#a1a1a6] hover:border-white/[0.16] hover:text-[#ededed]'
    }`;

  return (
    <section
      className="rounded-xl border border-white/[0.08] bg-[#19191b] p-4"
      aria-label="Filtreler"
    >
      <div className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Tarih filtresi">
            <button type="button" className={btnCls(dateFilter === 'today')} onClick={() => onDateFilter('today')}>
              Bugün
            </button>
            <button type="button" className={btnCls(dateFilter === 'tomorrow')} onClick={() => onDateFilter('tomorrow')}>
              Yarın
            </button>
            <button type="button" className={btnCls(dateFilter === 'all')} onClick={() => onDateFilter('all')}>
              Tümü
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Hızlı filtre">
            <button type="button" className={btnCls(quickFilter === 'all')} onClick={() => onQuickFilter('all')}>
              Tümü
            </button>
            <button type="button" className={btnCls(quickFilter === 'ready')} onClick={() => onQuickFilter('ready')}>
              Tahmin Hazır
            </button>
            <button type="button" className={btnCls(quickFilter === 'tier1')} onClick={() => onQuickFilter('tier1')}>
              Tier 1
            </button>
            <button type="button" className={btnCls(quickFilter === 'coupons')} onClick={() => onQuickFilter('coupons')}>
              Kuponda
            </button>
            <button type="button" className={btnCls(quickFilter === 'ev')} onClick={() => onQuickFilter('ev')}>
              +EV Fırsat
            </button>
            <button type="button" className={btnCls(quickFilter === 'derby')} onClick={() => onQuickFilter('derby')}>
              Derbi
            </button>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-2 sm:grid-cols-12">
          <label className="sm:col-span-5">
            <span className="sr-only">Takım veya lig ara</span>
            <input
              type="search"
              value={search}
              onChange={(e) => onSearch(e.target.value)}
              placeholder="Takım veya lig ara"
              className="min-h-[44px] w-full rounded-lg border border-white/[0.08] bg-[#141415] px-3 text-sm text-[#ededed] placeholder:text-[#85858b] focus:border-white/[0.24]"
            />
          </label>

          <label className="sm:col-span-4">
            <span className="sr-only">Lig seçimi</span>
            <select
              value={leagueFilter}
              onChange={(e) => onLeagueFilter(e.target.value)}
              className="min-h-[44px] w-full rounded-lg border border-white/[0.08] bg-[#141415] px-3 text-sm text-[#ededed] focus:border-white/[0.24]"
            >
              <option value="ALL">Tüm ligler ({leagues.length})</option>
              {leagues.map((lg) => (
                <option key={lg} value={lg}>
                  {lg}
                </option>
              ))}
            </select>
          </label>

          <div className="flex items-center gap-2 sm:col-span-3" role="group" aria-label="Sıralama">
            <button
              type="button"
              className={`${btnCls(sortMode === 'time')} flex-1`}
              onClick={() => onSortMode('time')}
            >
              Saat
            </button>
            <button
              type="button"
              className={`${btnCls(sortMode === 'confidence')} flex-1`}
              onClick={() => onSortMode('confidence')}
            >
              Yüksek Güven
            </button>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-[#85858b] tabular-nums">
          <span>{totalVisible} maç listeleniyor</span>
          <span>Sıralama: {sortMode === 'confidence' ? 'Çekirdek market güveni' : 'Başlama saati (TR)'}</span>
        </div>
      </div>
    </section>
  );
}
