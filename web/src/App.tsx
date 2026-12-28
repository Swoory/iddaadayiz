import { useEffect, useMemo, useRef, useState } from 'react';
import { HashRouter, Route, Routes } from 'react-router-dom';
import { MatchDrawer } from './components/MatchDrawer';
import { GraphiteSidebar, StatusBar } from './components/StatusBar';
import { loadAppData, type AppDataBundle } from './lib/snapshot';
import { AccuracyLog } from './pages/AccuracyLog';
import { BankrollCoupons } from './pages/BankrollCoupons';
import { MatchDetail } from './pages/MatchDetail';
import { MatchList } from './pages/MatchList';

const AUTO_REFRESH_INTERVAL_MS = 15 * 60 * 1000;

export function App() {
  const [data, setData] = useState<AppDataBundle | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [globalSearch, setGlobalSearch] = useState<string>('');
  const [drawerMatchId, setDrawerMatchId] = useState<string | null>(null);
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

  const drawerMatch = useMemo(() => {
    if (!drawerMatchId || !data) return null;
    return data.snapshot.matches.find((m) => m.id === drawerMatchId) ?? null;
  }, [drawerMatchId, data]);

  return (
    <HashRouter>
      <div className="min-h-screen bg-[#141415] text-[#ededed] lg:flex">
        <GraphiteSidebar
          status={data?.status ?? null}
          generatedAt={data?.snapshot.generated_at_utc}
          matchCount={data?.snapshot.match_count}
          readyCount={data?.snapshot.ready_count}
          gradedCount={data?.accuracy.graded_match_count}
          currentRoundId={data?.bankroll.current_round_id}
          openCouponsCount={data?.bankroll.open_coupons_count}
          activeCoupons={data?.bankroll.active_coupons}
          bankrollEquityTl={data?.bankroll.total_equity_tl ?? null}
          globalSearch={globalSearch}
          onGlobalSearch={setGlobalSearch}
        />

        <div className="min-w-0 flex-1">
          <StatusBar
            status={data?.status ?? null}
            generatedAt={data?.snapshot.generated_at_utc}
            matchCount={data?.snapshot.match_count}
            readyCount={data?.snapshot.ready_count}
            bankrollEquityTl={data?.bankroll.total_equity_tl ?? null}
          />

          {error ? (
            <main className="mx-auto max-w-6xl px-4 py-8 lg:px-8">
              <div role="alert" className="rounded-xl border border-[#e5484d]/40 bg-[#1c1012] p-4 text-sm text-[#f4b6b8]">
                Veri dosyaları yüklenemedi: {error}
              </div>
            </main>
          ) : !data ? (
            <main className="mx-auto max-w-6xl px-4 py-12 text-center text-xs text-[#85858b] lg:px-8">
              Doğrulanmış bülten verileri yükleniyor...
            </main>
          ) : (
            <Routes>
              <Route
                path="/"
                element={
                  <MatchList
                    snapshot={data.snapshot}
                    bankroll={data.bankroll}
                    globalSearch={globalSearch}
                    onGlobalSearch={setGlobalSearch}
                    onOpenDrawer={setDrawerMatchId}
                  />
                }
              />
              <Route path="/mac/:id" element={<MatchDetail snapshot={data.snapshot} />} />
              <Route path="/kuponlar" element={<BankrollCoupons bankroll={data.bankroll} />} />
              <Route path="/dogruluk" element={<AccuracyLog accuracy={data.accuracy} />} />
              <Route
                path="*"
                element={
                  <MatchList
                    snapshot={data.snapshot}
                    bankroll={data.bankroll}
                    globalSearch={globalSearch}
                    onGlobalSearch={setGlobalSearch}
                    onOpenDrawer={setDrawerMatchId}
                  />
                }
              />
            </Routes>
          )}
        </div>

        <MatchDrawer match={drawerMatch} onClose={() => setDrawerMatchId(null)} />
      </div>
    </HashRouter>
  );
}

export default App;
