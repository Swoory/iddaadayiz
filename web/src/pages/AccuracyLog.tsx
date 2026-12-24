import { formatDateTimeTR, formatEv, formatNum, formatPct } from '../lib/format';
import type { AccuracySummary } from '../lib/types';

interface AccuracyLogProps {
  accuracy: AccuracySummary;
}

export function AccuracyLog({ accuracy }: AccuracyLogProps) {
  return (
    <main className="mx-auto max-w-5xl px-4 py-6">
      <div className="border border-[#1e222a] bg-[#0d0f13] p-4 sm:p-5">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h1 className="text-lg font-semibold tracking-tight text-[#f4f6fa]">Doğruluk Kaydı (90 dk FT)</h1>
          <span className="font-mono text-xs text-[#6c7586] tabular-nums">
            Güncelleme: {formatDateTimeTR(accuracy.updated_at_utc)}
          </span>
        </div>

        <div className="mt-4 grid grid-cols-2 gap-3 border-t border-[#1e222a] pt-4 sm:grid-cols-3">
          <div className="border border-[#1e222a] bg-[#0a0b0d] p-3">
            <div className="text-[11px] uppercase tracking-wider text-[#6c7586]">Sonuçlanmış Geçerli Maç</div>
            <div className="mt-1 font-mono text-xl font-semibold text-[#f4f6fa] tabular-nums">
              {accuracy.graded_match_count}
            </div>
          </div>
          <div className="border border-[#1e222a] bg-[#0a0b0d] p-3">
            <div className="text-[11px] uppercase tracking-wider text-[#6c7586]">VOID (Ertelenen / İptal)</div>
            <div className="mt-1 font-mono text-xl font-semibold text-[#9aa3b2] tabular-nums">
              {accuracy.void_match_count}
            </div>
          </div>
          <div className="col-span-2 border border-[#1e222a] bg-[#0a0b0d] p-3 sm:col-span-1">
            <div className="text-[11px] uppercase tracking-wider text-[#6c7586]">Kalibrasyon Kapısı</div>
            <div className="mt-1 text-xs text-[#c5ccd8]">
              {accuracy.calibrator_note || (accuracy.calibrator_active ? 'Aktif' : 'Pasif')}
            </div>
          </div>
        </div>
      </div>

      <section className="mt-5" aria-label="Market bazlı doğruluk tablosu">
        {accuracy.graded_match_count === 0 || accuracy.markets.length === 0 ? (
          <div
            className="border border-[#1e222a] bg-[#0d0f13] px-4 py-10 text-center text-sm text-[#9aa3b2]"
            data-testid="accuracy-empty"
          >
            Henüz sonuçlanmış kayıt yok (0 maç). Arşivlenen maç öncesi tahminler ertesi sabah 08:00 TR çalıştırmasında
            90 dk resmi skora göre otomatik puanlanır.
          </div>
        ) : (
          <div className="overflow-x-auto border border-[#1e222a] bg-[#0d0f13]">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-[#1e222a] text-[11px] text-[#6c7586]">
                  <th className="px-4 py-3 font-medium">Market</th>
                  <th className="px-4 py-3 text-right font-medium">Örneklem</th>
                  <th className="px-4 py-3 text-right font-medium">İsabet</th>
                  <th className="px-4 py-3 text-right font-medium">Brier Skoru</th>
                  <th className="px-4 py-3 text-right font-medium">Log-Loss</th>
                  <th className="px-4 py-3 text-right font-medium">Ort. Gerçekleşen EV</th>
                </tr>
              </thead>
              <tbody>
                {accuracy.markets.map((row) => (
                  <tr key={row.market_key} className="border-b border-[#181b22] last:border-b-0">
                    <td className="px-4 py-3 font-medium text-[#e6e9ef]">{row.market_name}</td>
                    <td className="px-4 py-3 text-right font-mono text-[#c5ccd8] tabular-nums">
                      {row.hit_count}/{row.sample_count}
                    </td>
                    <td className="px-4 py-3 text-right font-mono font-semibold text-[#e6e9ef] tabular-nums">
                      {formatPct(row.hit_rate)}
                    </td>
                    <td className="px-4 py-3 text-right font-mono text-[#c5ccd8] tabular-nums">
                      {formatNum(row.brier_score, 4)}
                    </td>
                    <td className="px-4 py-3 text-right font-mono text-[#c5ccd8] tabular-nums">
                      {formatNum(row.log_loss, 4)}
                    </td>
                    <td className="px-4 py-3 text-right font-mono text-[#9aa3b2] tabular-nums">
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
