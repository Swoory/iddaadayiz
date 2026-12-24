import { Link, useLocation } from 'react-router-dom';
import { evaluateStatusBanner } from '../lib/staleness';
import type { PublicStatus } from '../lib/types';

interface StatusBarProps {
  status: PublicStatus | null;
  generatedAt?: string | null;
  matchCount?: number;
  readyCount?: number;
}

export function StatusBar({ status, generatedAt, matchCount, readyCount }: StatusBarProps) {
  const location = useLocation();
  const banner = evaluateStatusBanner(status, generatedAt);
  const isAccuracy = location.pathname.startsWith('/dogruluk');

  return (
    <header className="sticky top-0 z-30 border-b border-[rgba(237,239,244,0.09)] bg-[#0b0c0f]">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-4 py-2 sm:px-6">
        <div className="flex min-w-0 items-center gap-3">
          <Link
            to="/"
            className="inline-flex min-h-[44px] items-center font-mono text-base font-medium text-[#edeff4] hover:text-white"
          >
            iddaadayiz
          </Link>
          <span className="hidden h-4 w-px bg-[rgba(237,239,244,0.14)] sm:inline-block" aria-hidden="true" />
          <p className="truncate text-xs text-[#a4aab6] tabular-nums" data-testid="last-updated-text">
            {banner.headline}
            {typeof matchCount === 'number' && typeof readyCount === 'number' ? (
              <span className="ml-2 hidden text-[#858c9b] md:inline">
                · {readyCount}/{matchCount} analiz hazır
              </span>
            ) : null}
          </p>
        </div>

        <nav className="flex items-center gap-2" aria-label="Ana gezinme">
          <Link
            to="/"
            className={`inline-flex min-h-[44px] items-center rounded border px-3 text-sm font-medium ${
              !isAccuracy
                ? 'border-[rgba(237,239,244,0.22)] bg-[#16191f] text-[#edeff4]'
                : 'border-transparent text-[#a4aab6] hover:border-[rgba(237,239,244,0.09)] hover:text-[#edeff4]'
            }`}
          >
            Maç Bülteni
          </Link>
          <Link
            to="/dogruluk"
            className={`inline-flex min-h-[44px] items-center rounded border px-3 text-sm font-medium ${
              isAccuracy
                ? 'border-[rgba(237,239,244,0.22)] bg-[#16191f] text-[#edeff4]'
                : 'border-transparent text-[#a4aab6] hover:border-[rgba(237,239,244,0.09)] hover:text-[#edeff4]'
            }`}
          >
            Doğruluk Kaydı
          </Link>
        </nav>
      </div>

      {banner.warningText ? (
        <div
          role="alert"
          data-testid="status-warning-banner"
          className={`border-t px-4 py-3 text-xs font-medium tabular-nums sm:px-6 ${
            banner.level === 'failed'
              ? 'border-[#e5484d]/40 bg-[#191012] text-[#f4b6b8]'
              : 'border-[#d4a45c]/40 bg-[#17140e] text-[#ecd1a0]'
          }`}
        >
          <div className="mx-auto max-w-6xl">{banner.warningText}</div>
        </div>
      ) : null}
    </header>
  );
}
