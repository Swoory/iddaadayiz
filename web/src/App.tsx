import { useEffect, useRef, useState } from 'react';
import { HashRouter, Route, Routes } from 'react-router-dom';
import { StatusBar } from './components/StatusBar';
import { loadAppData, type AppDataBundle } from './lib/snapshot';
import { AccuracyLog } from './pages/AccuracyLog';
import { BankrollCoupons } from './pages/BankrollCoupons';
import { MatchDetail } from './pages/MatchDetail';
import { MatchList } from './pages/MatchList';

const AUTO_REFRESH_INTERVAL_MS = 15 * 60 * 1000;

export function App() {
  const [data, setData] = useState<AppDataBundle | null>(null);
  const [error, setError] = useState<string | null>(null);
  const lastLoadedAtRef = useRef<number>(0);

  useEffect(() => {
    let cancelled = false;
    loadAppData()
      .then((bundle) => {
        if (!cancelled) {
          lastLoadedAtRef.current = Date.now();
          setData(bundle);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : 'Veri yüklenemedi');
        }
      });

    const onVisibilityChange = () => {
      if (document.visibilityState !== 'visible') return;
      if (Date.now() - lastLoadedAtRef.current < AUTO_REFRESH_INTERVAL_MS) return;
      loadAppData()
        .then((bundle) => {
          if (!cancelled) {
            lastLoadedAtRef.current = Date.now();
            setData(bundle);
            setError(null);
          }
        })
        .catch(() => {
          // Preserve currently displayed verified data on transient background refresh failure
        });
    };

    document.addEventListener('visibilitychange', onVisibilityChange);
    return () => {
      cancelled = true;
      document.removeEventListener('visibilitychange', onVisibilityChange);
    };
  }, []);

  return (
    <HashRouter>
      <div className="min-h-screen bg-[#0a0b0d] text-[#e6e9ef]">
        <StatusBar
          status={data?.status ?? null}
          generatedAt={data?.snapshot.generated_at_utc}
          matchCount={data?.snapshot.match_count}
          readyCount={data?.snapshot.ready_count}
          bankrollEquityTl={data?.bankroll.total_equity_tl ?? null}
        />

        {error ? (
          <main className="mx-auto max-w-5xl px-4 py-8">
            <div role="alert" className="border border-[#5a2b2b] bg-[#1a0f10] p-4 text-sm text-[#f0a8a8]">
              Veri dosyaları yüklenemedi: {error}
            </div>
          </main>
        ) : !data ? (
          <main className="mx-auto max-w-5xl px-4 py-12 text-center text-xs text-[#6c7586]">
            Doğrulanmış bülten verileri yükleniyor...
          </main>
        ) : (
          <Routes>
            <Route path="/" element={<MatchList snapshot={data.snapshot} />} />
            <Route path="/mac/:id" element={<MatchDetail snapshot={data.snapshot} />} />
            <Route path="/kuponlar" element={<BankrollCoupons bankroll={data.bankroll} />} />
            <Route path="/dogruluk" element={<AccuracyLog accuracy={data.accuracy} />} />
            <Route path="*" element={<MatchList snapshot={data.snapshot} />} />
          </Routes>
        )}
      </div>
    </HashRouter>
  );
}

export default App;
