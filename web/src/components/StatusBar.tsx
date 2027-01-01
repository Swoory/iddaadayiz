import { useEffect, useRef } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { formatTL } from '../lib/format';
import { evaluateStatusBanner } from '../lib/staleness';
import type { CouponRecord, PublicStatus } from '../lib/types';
import { STRATEGY_DOT_COLORS } from './CouponPortfolioCard';

interface SidebarNavProps {
  status: PublicStatus | null;
  generatedAt?: string | null;
  matchCount?: number;
  readyCount?: number;
  gradedCount?: number;
  currentRoundId?: number;
  openCouponsCount?: number;
  activeCoupons?: CouponRecord[];
  bankrollEquityTl?: number | null;
  globalSearch: string;
  onGlobalSearch: (v: string) => void;
}

export function GraphiteSidebar({
  status,
  generatedAt,
  matchCount = 0,
  readyCount = 0,
  gradedCount = 0,
  currentRoundId = 0,
  openCouponsCount = 0,
  activeCoupons = [],
  globalSearch,
  onGlobalSearch,
}: SidebarNavProps) {
  const location = useLocation();
  const navigate = useNavigate();
  const searchRef = useRef<HTMLInputElement>(null);

  const banner = evaluateStatusBanner(status, generatedAt);
  const params = new URLSearchParams(location.search);
  const viewParam = params.get('view');
  const slotParam = params.get('slot');

  const isAccuracy = location.pathname.startsWith('/dogruluk');
  const isCoupons = location.pathname.startsWith('/kuponlar');
  const isHomeOverview = !isAccuracy && !isCoupons && viewParam !== 'ready';
  const isHomeReady = !isAccuracy && !isCoupons && viewParam === 'ready';

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key !== '/' || e.metaKey || e.ctrlKey || e.altKey) return;
      const tag = (document.activeElement?.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select') return;
      if (searchRef.current && searchRef.current.offsetParent !== null) {
        e.preventDefault();
        searchRef.current.focus();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  const navCls = (active: boolean) =>
    `flex min-h-[44px] w-full items-center justify-between gap-2 rounded-lg border px-3 text-xs font-medium ${
      active
        ? 'border-white/[0.12] bg-[#222225] text-[#ededed]'
        : 'border-transparent text-[#a1a1a6] hover:bg-white/[0.04] hover:text-[#ededed]'
    }`;

  const statusDotColor =
    banner.level === 'failed' ? 'bg-[#e5484d]' : banner.level === 'stale' ? 'bg-[#d4a45c]' : 'bg-[#4cc38a]';

  return (
    <aside
      aria-label="Yan menü"
      className="hidden lg:sticky lg:top-0 lg:flex lg:h-screen lg:w-[256px] lg:shrink-0 lg:flex-col lg:gap-5 lg:overflow-y-auto lg:border-r lg:border-white/[0.08] lg:bg-[#0f0f10] lg:p-4"
    >
      <div className="flex items-center justify-between px-1">
        <Link
          to="/"
          className="inline-flex min-h-[44px] items-center gap-2.5 text-sm font-semibold tracking-tight text-[#ededed]"
        >
          <span className="grid h-6 w-6 place-items-center rounded-md bg-[#ededed] font-mono text-xs font-bold text-[#0f0f10]">
            i
          </span>
          <span>iddaadayiz</span>
        </Link>
        <span
          className={`h-2 w-2 rounded-full ${statusDotColor}`}
          title={banner.headline}
          aria-label={banner.headline}
        />
      </div>

      <div className="relative">
        <label htmlFor="sidebar-search" className="sr-only">
          Takım veya lig ara
        </label>
        <input
          id="sidebar-search"
          ref={searchRef}
          type="search"
          value={globalSearch}
          onChange={(e) => {
            onGlobalSearch(e.target.value);
            if (location.pathname !== '/') {
              navigate('/');
            }
          }}
          placeholder="Ara..."
          className="min-h-[44px] w-full rounded-lg border border-white/[0.08] bg-[#19191b] px-3 pr-9 text-xs text-[#ededed] placeholder:text-[#85858b] focus:border-white/[0.22]"
        />
        <span
          aria-hidden="true"
          className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 rounded border border-white/[0.10] bg-[#141415] px-1.5 py-0.5 font-mono text-[10px] text-[#85858b]"
        >
          /
        </span>
      </div>

      <div>
        <div className="px-2 pb-1.5 text-[11px] font-medium text-[#85858b]">Gezinme</div>
        <nav className="flex flex-col gap-1" aria-label="Ana gezinme">
          <Link to="/" className={navCls(isHomeOverview)}>
            <span>Genel bakış</span>
            <span className="font-mono text-[11px] text-[#85858b] tabular-nums">{matchCount}</span>
          </Link>
          <Link to="/?view=ready" className={navCls(isHomeReady)}>
            <span>Analiz hazır</span>
            <span className="font-mono text-[11px] text-[#85858b] tabular-nums">{readyCount}</span>
          </Link>
          <Link to="/kuponlar" className={navCls(isCoupons && !slotParam)}>
            <span>Kasa & Kuponlar</span>
            <span className="font-mono text-[11px] text-[#85858b] tabular-nums">{openCouponsCount}</span>
          </Link>
          <Link to="/dogruluk" className={navCls(isAccuracy)}>
            <span>Doğruluk</span>
            <span className="font-mono text-[11px] text-[#85858b] tabular-nums">{gradedCount}</span>
          </Link>
        </nav>
      </div>

      {activeCoupons.length > 0 ? (
        <div>
          <div className="px-2 pb-1.5 text-[11px] font-medium text-[#85858b] tabular-nums">
            Kupon stratejileri (Tur #{currentRoundId})
          </div>
          <div className="flex flex-col gap-1">
            {activeCoupons.map((c, i) => {
              const isSlotActive = isCoupons && slotParam === String(c.slot);
              const shortName = c.title.replace(/^Kupon \d+ · /, '');
              return (
                <Link key={c.coupon_id} to={`/kuponlar?slot=${c.slot}`} className={navCls(isSlotActive)}>
                  <span className="flex min-w-0 items-center gap-2">
                    <span
                      className="h-2 w-2 shrink-0 rounded-full"
                      style={{ backgroundColor: STRATEGY_DOT_COLORS[(c.slot - 1) % 5] ?? STRATEGY_DOT_COLORS[i % 5] }}
                      aria-hidden="true"
                    />
                    <span className="truncate">{shortName}</span>
                  </span>
                  <span className="shrink-0 font-mono text-[11px] text-[#85858b] tabular-nums">
                    {c.stake_tl.toFixed(0)} TL
                  </span>
                </Link>
              );
            })}
          </div>
        </div>
      ) : null}

      <div>
        <div className="px-2 pb-1.5 text-[11px] font-medium text-[#85858b]">Canlı Bildirimler</div>
        <div className="flex flex-col gap-1">
          <a
            href="https://t.me/iddaadayiz_tr"
            target="_blank"
            rel="noopener noreferrer"
            className="flex min-h-[44px] w-full items-center justify-between gap-2 rounded-lg border border-transparent px-3 text-xs font-medium text-[#a1a1a6] hover:bg-white/[0.04] hover:text-[#ededed]"
          >
            <span>Telegram Kanalı</span>
            <span className="font-mono text-[11px] text-[#85858b]">@iddaadayiz_tr</span>
          </a>
          <a
            href="https://t.me/swoory_iddaadayiz_bot"
            target="_blank"
            rel="noopener noreferrer"
            className="flex min-h-[44px] w-full items-center justify-between gap-2 rounded-lg border border-transparent px-3 text-xs font-medium text-[#a1a1a6] hover:bg-white/[0.04] hover:text-[#ededed]"
          >
            <span>İnteraktif Bot</span>
            <span className="font-mono text-[11px] text-[#85858b]">/kupon · /bulten</span>
          </a>
        </div>
      </div>

      <div className="mt-auto border-t border-white/[0.08] pt-3 text-[11px] text-[#85858b] tabular-nums">
        <div>2026–27 Aktif Sezon</div>
        <div className="mt-0.5 truncate text-[#a1a1a6]">{banner.headline}</div>
      </div>
    </aside>
  );
}

interface StatusBarProps {
  status: PublicStatus | null;
  generatedAt?: string | null;
  matchCount?: number;
  readyCount?: number;
  bankrollEquityTl?: number | null;
}

export function StatusBar({ status, generatedAt, matchCount, readyCount, bankrollEquityTl }: StatusBarProps) {
  const location = useLocation();
  const banner = evaluateStatusBanner(status, generatedAt);
  const isAccuracy = location.pathname.startsWith('/dogruluk');
  const isCoupons = location.pathname.startsWith('/kuponlar');
  const isHome = !isAccuracy && !isCoupons;

  const mobileNavCls = (active: boolean) =>
    `inline-flex min-h-[44px] items-center rounded-lg border px-3 text-xs font-medium ${
      active
        ? 'border-white/[0.16] bg-[#222225] text-[#ededed]'
        : 'border-transparent text-[#a1a1a6] hover:border-white/[0.08] hover:text-[#ededed]'
    }`;

  return (
    <header className="sticky top-0 z-30 border-b border-white/[0.08] bg-[#0f0f10]">
      {/* Mobile Header (< lg) */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-2 lg:hidden">
        <Link
          to="/"
          className="inline-flex min-h-[44px] items-center gap-2 font-mono text-sm font-semibold text-[#ededed]"
        >
          <span className="grid h-6 w-6 place-items-center rounded-md bg-[#ededed] text-xs font-bold text-[#0f0f10]">
            i
          </span>
          <span>iddaadayiz</span>
        </Link>

        <nav className="flex flex-wrap items-center gap-1" aria-label="Mobil gezinme">
          <Link to="/" className={mobileNavCls(isHome)}>
            Bülten
          </Link>
          <Link to="/kuponlar" className={`${mobileNavCls(isCoupons)} tabular-nums`}>
            Kasa & Kuponlar
          </Link>
          <Link to="/dogruluk" className={mobileNavCls(isAccuracy)}>
            Doğruluk
          </Link>
        </nav>
      </div>

      {/* Shared Slim Status Strip */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-white/[0.06] px-4 py-2 text-xs text-[#a1a1a6] lg:border-t-0 lg:px-8">
        <p className="truncate tabular-nums" data-testid="last-updated-text">
          {banner.headline}
          {typeof matchCount === 'number' && typeof readyCount === 'number' ? (
            <span className="ml-2 hidden text-[#85858b] sm:inline">
              · {readyCount}/{matchCount} analiz hazır
            </span>
          ) : null}
        </p>

        <div className="flex items-center gap-3">
          <a
            href="https://t.me/iddaadayiz_tr"
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex min-h-[44px] items-center font-mono text-xs text-[#a1a1a6] hover:text-[#ededed]"
          >
            @iddaadayiz_tr
          </a>
          {typeof bankrollEquityTl === 'number' ? (
            <span className="font-mono text-xs text-[#ededed] tabular-nums">
              Kasa: {formatTL(bankrollEquityTl)}
            </span>
          ) : null}
        </div>
      </div>

      {banner.warningText ? (
        <div
          role="alert"
          data-testid="status-warning-banner"
          className={`border-t px-4 py-3 text-xs font-medium tabular-nums lg:px-8 ${
            banner.level === 'failed'
              ? 'border-[#e5484d]/40 bg-[#1c1012] text-[#f4b6b8]'
              : 'border-[#d4a45c]/40 bg-[#1a160f] text-[#ecd1a0]'
          }`}
        >
          {banner.warningText}
        </div>
      ) : null}
    </header>
  );
}
