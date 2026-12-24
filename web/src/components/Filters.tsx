export type DateFilter = 'today' | 'tomorrow' | 'all';
export type QuickFilter = 'all' | 'tier1' | 'derby' | 'ready';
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
    `inline-flex min-h-[44px] items-center justify-center border px-3 text-xs font-medium transition-colors ${
      active
        ? 'border-[#556075] bg-[#171b22] text-[#f4f6fa]'
        : 'border-[#1e222a] bg-[#0e1014] text-[#9aa3b2] hover:border-[#2d3340] hover:text-[#e6e9ef]'
    }`;

  return (
    <section className="border-b border-[#1e222a] bg-[#0c0e11] py-3" aria-label="Filtreler">
      <div className="mx-auto flex max-w-5xl flex-col gap-3 px-4">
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
            <button type="button" className={btnCls(quickFilter === 'tier1')} onClick={() => onQuickFilter('tier1')}>
              Tier 1
            </button>
            <button type="button" className={btnCls(quickFilter === 'derby')} onClick={() => onQuickFilter('derby')}>
              Derbi
            </button>
            <button type="button" className={btnCls(quickFilter === 'ready')} onClick={() => onQuickFilter('ready')}>
              Tahmin Hazır
            </button>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-2 sm:grid-cols-12">
          <label className="sm:col-span-5">
            <span className="sr-only">Takım ara</span>
            <input
              type="search"
              value={search}
              onChange={(e) => onSearch(e.target.value)}
              placeholder="Takım veya lig ara..."
              className="min-h-[44px] w-full border border-[#1e222a] bg-[#0a0b0d] px-3 text-sm text-[#e6e9ef] placeholder:text-[#6c7586] focus:border-[#556075] focus:outline-none"
            />
          </label>

          <label className="sm:col-span-4">
            <span className="sr-only">Lig seçimi</span>
            <select
              value={leagueFilter}
              onChange={(e) => onLeagueFilter(e.target.value)}
              className="min-h-[44px] w-full border border-[#1e222a] bg-[#0a0b0d] px-3 text-sm text-[#e6e9ef] focus:border-[#556075] focus:outline-none"
            >
              <option value="ALL">Tüm Ligler ({leagues.length})</option>
              {leagues.map((lg) => (
                <option key={lg} value={lg}>
                  {lg}
                </option>
              ))}
            </select>
          </label>

          <div className="flex items-center gap-1.5 sm:col-span-3" role="group" aria-label="Sıralama">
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

        <div className="flex items-center justify-between text-xs text-[#6c7586] tabular-nums">
          <span>{totalVisible} maç listeleniyor</span>
          <span>Sıralama: {sortMode === 'confidence' ? 'Çekirdek market güveni' : 'Başlama saati (TR)'}</span>
        </div>
      </div>
    </section>
  );
}
