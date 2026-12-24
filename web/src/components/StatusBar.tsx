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
    <header className="sticky top-0 z-30 border-b border-[#1e222a] bg-[#0a0b0d]">
      <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-3 px-4 py-3">
        <div className="flex min-w-0 items-center gap-3">
          <Link
            to="/"
            className="inline-flex min-h-[44px] items-center font-mono text-sm font-semibold tracking-tight text-[#e6e9ef] hover:text-white"
          >
            iddaadayiz
          </Link>
          <span className="hidden h-3.5 w-px bg-[#2d3340] sm:inline-block" aria-hidden="true" />
          <p className="truncate text-xs text-[#9aa3b2] tabular-nums" data-testid="last-updated-text">
            {banner.headline}
            {typeof matchCount === 'number' && typeof readyCount === 'number' ? (
              <span className="ml-2 hidden text-[#6c7586] md:inline">
                · {readyCount}/{matchCount} analiz hazır
              </span>
            ) : null}
          </p>
        </div>

        <nav className="flex items-center gap-1" aria-label="Ana gezinme">
          <Link
            to="/"
            className={`inline-flex min-h-[44px] items-center border px-3 text-xs font-medium transition-colors ${
              !isAccuracy
                ? 'border-[#3a4252] bg-[#14171d] text-[#f4f6fa]'
                : 'border-transparent text-[#9aa3b2] hover:border-[#1e222a] hover:text-[#e6e9ef]'
            }`}
          >
            Maç Bülteni
          </Link>
          <Link
            to="/dogruluk"
            className={`inline-flex min-h-[44px] items-center border px-3 text-xs font-medium transition-colors ${
              isAccuracy
                ? 'border-[#3a4252] bg-[#14171d] text-[#f4f6fa]'
                : 'border-transparent text-[#9aa3b2] hover:border-[#1e222a] hover:text-[#e6e9ef]'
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
          className={`border-t px-4 py-2.5 text-xs font-medium tabular-nums ${
            banner.level === 'failed'
              ? 'border-[#5a2b2b] bg-[#1a0f10] text-[#f0a8a8]'
              : 'border-[#544224] bg-[#17140d] text-[#e6c48a]'
          }`}
        >
          <div className="mx-auto max-w-5xl">{banner.warningText}</div>
        </div>
      ) : null}
    </header>
  );
}
