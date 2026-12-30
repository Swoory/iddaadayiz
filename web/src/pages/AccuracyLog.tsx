import { formatDateTimeTR, formatEv, formatNum, formatPct } from '../lib/format';
import type { AccuracySummary } from '../lib/types';

interface AccuracyLogProps {
  accuracy: AccuracySummary;
}

export function AccuracyLog({ accuracy }: AccuracyLogProps) {
  return (
    <main className="mx-auto max-w-[1260px] px-4 py-6 lg:px-8 lg:py-7">
      <div className="rounded-xl border border-white/[0.08] bg-[#19191b] p-5">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h1 className="text-xl font-medium tracking-tight text-[#ededed] sm:text-2xl">
            Doğruluk kaydı (90 dk FT)
          </h1>
          <span className="font-mono text-xs text-[#85858b] tabular-nums">
            Güncelleme: {formatDateTimeTR(accuracy.updated_at_utc)}
          </span>
        </div>

        <div className="mt-4 grid grid-cols-1 gap-3 border-t border-white/[0.08] pt-4 sm:grid-cols-3">
          <div className="rounded-lg border border-white/[0.08] bg-[#141415] p-4">
            <div className="text-xs text-[#85858b]">Sonuçlanmış geçerli maç</div>
            <div className="mt-2 font-mono text-2xl font-medium text-[#ededed] tabular-nums">
              {accuracy.graded_match_count}
            </div>
          </div>
          <div className="rounded-lg border border-white/[0.08] bg-[#141415] p-4">
            <div className="text-xs text-[#85858b]">VOID (Ertelenen / İptal)</div>
            <div className="mt-2 font-mono text-2xl font-medium text-[#a1a1a6] tabular-nums">
              {accuracy.void_match_count}
            </div>
          </div>
          <div className="rounded-lg border border-white/[0.08] bg-[#141415] p-4">
            <div className="text-xs text-[#85858b]">Kalibrasyon kapısı</div>
            <div className="mt-2 text-xs text-[#ededed]">
              {accuracy.calibrator_note || (accuracy.calibrator_active ? 'Aktif' : 'Pasif')}
            </div>
          </div>
        </div>
      </div>

      <section className="mt-6" aria-label="Market bazlı doğruluk tablosu">
        {accuracy.graded_match_count === 0 || accuracy.markets.length === 0 ? (
          <div
            className="rounded-xl border border-white/[0.08] bg-[#19191b] px-4 py-12 text-center text-sm text-[#a1a1a6]"
            data-testid="accuracy-empty"
          >
            Henüz sonuçlanmış kayıt yok (0 maç). Arşivlenen maç öncesi tahminler ertesi sabah 08:30 TR çalıştırmasında
            90 dk resmi skora göre otomatik puanlanır.
          </div>
        ) : (
          <div className="overflow-x-auto rounded-xl border border-white/[0.08] bg-[#19191b]">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-white/[0.08] text-xs text-[#85858b]">
                  <th className="px-4 py-3 font-medium">Market</th>
                  <th className="px-4 py-3 text-right font-medium">Örneklem</th>
                  <th className="px-4 py-3 text-right font-medium">İsabet</th>
                  <th className="px-4 py-3 text-right font-medium">Brier skoru</th>
                  <th className="px-4 py-3 text-right font-medium">Log-loss</th>
                  <th className="px-4 py-3 text-right font-medium">Ort. gerçekleşen EV</th>
                </tr>
              </thead>
              <tbody>
                {accuracy.markets.map((row) => (
                  <tr key={row.market_key} className="border-b border-white/[0.06] last:border-b-0">
                    <td className="px-4 py-3 font-medium text-[#ededed]">{row.market_name}</td>
                    <td className="px-4 py-3 text-right font-mono text-[#a1a1a6] tabular-nums">
                      {row.hit_count}/{row.sample_count}
                    </td>
                    <td className="px-4 py-3 text-right font-mono font-medium text-[#4cc38a] tabular-nums">
                      {formatPct(row.hit_rate)}
                    </td>
                    <td className="px-4 py-3 text-right font-mono text-[#a1a1a6] tabular-nums">
                      {formatNum(row.brier_score, 4)}
                    </td>
                    <td className="px-4 py-3 text-right font-mono text-[#a1a1a6] tabular-nums">
                      {formatNum(row.log_loss, 4)}
                    </td>
                    <td className="px-4 py-3 text-right font-mono text-[#a1a1a6] tabular-nums">
                      {formatEv(row.avg_realized_ev)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </main>
  );
}
