import { useState } from 'react';
import { formatEv, formatOdds, formatPct } from '../lib/format';
import type { MarketPrediction } from '../lib/types';

interface MarketRowProps {
  market: MarketPrediction;
}

export function MarketRow({ market }: MarketRowProps) {
  const [expanded, setExpanded] = useState(false);
  const outcomes = market.outcomes ?? [];

  if (market.status !== 'PREDICTED') {
    return (
      <div className="border-b border-[#1e222a] py-3 last:border-b-0">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm font-medium text-[#c5ccd8]">{market.market_name}</span>
              <span className="border border-[#262b35] px-1.5 py-0.5 text-[11px] text-[#848e9f]">
                {market.status === 'UNMAPPED' ? 'Modellenmedi' : 'Kilitli'}
              </span>
            </div>
            <p className="mt-1 text-xs text-[#6c7586]">
              {market.lock_reason || 'Bu market için doğrulanmış veri yok — tahmin üretilmedi'}
            </p>
          </div>

          {outcomes.length > 0 ? (
            <button
              type="button"
              onClick={() => setExpanded((v) => !v)}
              className="inline-flex min-h-[44px] items-center border border-[#1e222a] px-3 text-xs text-[#9aa3b2] hover:border-[#2d3340] hover:text-[#e6e9ef]"
            >
              {expanded ? 'Oranları Gizle' : `Oranlar (${outcomes.length})`}
            </button>
          ) : null}
        </div>

        {expanded && outcomes.length > 0 ? (
          <div className="mt-2.5 grid grid-cols-2 gap-1.5 sm:grid-cols-3 md:grid-cols-4">
            {outcomes.map((o) => (
              <div
                key={o.name}
                className="flex items-center justify-between border border-[#1e222a] bg-[#0c0e11] px-2.5 py-1.5 text-xs"
              >
                <span className="truncate text-[#9aa3b2]">{o.name}</span>
                <span className="ml-2 font-mono text-[#e6e9ef] tabular-nums">
                  {o.is_tradable === false || o.odds_iddaa == null ? 'Kapalı' : formatOdds(o.odds_iddaa)}
                </span>
              </div>
            ))}
          </div>
        ) : null}
      </div>
    );
  }

  const confColor =
    market.confidence_label === 'Yüksek'
      ? 'border-[#395544] text-[#95cea9]'
      : market.confidence_label === 'Orta'
        ? 'border-[#54462c] text-[#dfc088]'
        : 'border-[#333845] text-[#9aa3b2]';

  const evColor =
    market.ev !== null && market.ev !== undefined
      ? market.ev >= 0.03
        ? 'text-[#89c49d]'
        : market.ev <= -0.08
          ? 'text-[#d98c8c]'
          : 'text-[#c5ccd8]'
      : 'text-[#6c7586]';

  return (
    <div className="border-b border-[#1e222a] py-3.5 last:border-b-0">
      <div className="flex flex-col gap-2 md:flex-row md:items-center md:justify-between">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm font-medium text-[#e6e9ef]">{market.market_name}</span>
            {market.is_core_market ? (
              <span className="border border-[#2d3340] px-1.5 py-0.5 text-[10px] uppercase tracking-wider text-[#9aa3b2]">
                Çekirdek
              </span>
            ) : null}
            <span className={`border px-1.5 py-0.5 text-[11px] tabular-nums ${confColor}`}>
              {market.confidence_label} ({market.confidence_score})
            </span>
            {market.divergence_note ? (
              <span className="border border-[#4c3e26] px-1.5 py-0.5 text-[11px] text-[#d4a45c]">
                {market.divergence_note}
              </span>
            ) : null}
          </div>

          {market.rationale ? (
            <p className="mt-1 text-xs text-[#848e9f]">{market.rationale}</p>
          ) : null}

          {market.value_note ? (
            <p className="mt-1 text-xs font-medium text-[#89c49d] tabular-nums">{market.value_note}</p>
          ) : null}
        </div>

        <div className="flex flex-wrap items-center gap-3 md:justify-end">
          <div className="grid grid-cols-5 gap-2 border border-[#1e222a] bg-[#0c0e11] px-3 py-2 text-right">
            <div className="text-left">
              <div className="text-[10px] uppercase tracking-wider text-[#6c7586]">Seçim</div>
              <div className="mt-0.5 text-xs font-semibold text-[#f4f6fa]">{market.primary_pick}</div>
            </div>
            <div>
              <div className="text-[10px] uppercase tracking-wider text-[#6c7586]">Olasılık</div>
              <div className="mt-0.5 font-mono text-xs text-[#e6e9ef] tabular-nums">
                {formatPct(market.primary_prob)}
              </div>
            </div>
            <div>
              <div className="text-[10px] uppercase tracking-wider text-[#6c7586]">Adil</div>
              <div className="mt-0.5 font-mono text-xs text-[#9aa3b2] tabular-nums">
                {formatOdds(market.fair_odds)}
              </div>
            </div>
            <div>
              <div className="text-[10px] uppercase tracking-wider text-[#6c7586]">İddaa</div>
              <div className="mt-0.5 font-mono text-xs text-[#e6e9ef] tabular-nums">
                {market.odds_iddaa != null ? formatOdds(market.odds_iddaa) : 'Kapalı'}
              </div>
            </div>
            <div>
              <div className="text-[10px] uppercase tracking-wider text-[#6c7586]">EV</div>
              <div className={`mt-0.5 font-mono text-xs tabular-nums ${evColor}`}>
                {formatEv(market.ev)}
              </div>
            </div>
          </div>

          {outcomes.length > 0 ? (
            <button
              type="button"
              onClick={() => setExpanded((v) => !v)}
              className="inline-flex min-h-[44px] items-center border border-[#1e222a] px-3 text-xs text-[#9aa3b2] hover:border-[#2d3340] hover:text-[#e6e9ef]"
            >
              {expanded ? 'Kapat' : `Tümü (${outcomes.length})`}
            </button>
          ) : null}
        </div>
      </div>

      {expanded && outcomes.length > 0 ? (
        <div className="mt-3 overflow-x-auto border border-[#1e222a] bg-[#0c0e11]">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-[#1e222a] text-[11px] text-[#6c7586]">
                <th className="px-3 py-2 font-medium">Seçenek</th>
                <th className="px-3 py-2 text-right font-medium">Model %</th>
                <th className="px-3 py-2 text-right font-medium">Adil Oran</th>
                <th className="px-3 py-2 text-right font-medium">İddaa Oran</th>
                <th className="px-3 py-2 text-right font-medium">EV Farkı</th>
              </tr>
            </thead>
            <tbody>
              {outcomes.map((o) => {
                const isPrimary = o.name === market.primary_pick;
                return (
                  <tr
                    key={o.name}
                    className={`border-b border-[#181b22] last:border-b-0 ${isPrimary ? 'bg-[#12161d]' : ''}`}
                  >
                    <td className="px-3 py-2 font-medium text-[#e6e9ef]">
                      {o.name}
                      {isPrimary ? (
                        <span className="ml-2 text-[10px] uppercase tracking-wider text-[#9aa3b2]">Ana</span>
                      ) : null}
                    </td>
                    <td className="px-3 py-2 text-right font-mono text-[#e6e9ef] tabular-nums">
                      {formatPct(o.p_model)}
                    </td>
                    <td className="px-3 py-2 text-right font-mono text-[#9aa3b2] tabular-nums">
                      {formatOdds(o.fair_odds)}
                    </td>
                    <td className="px-3 py-2 text-right font-mono text-[#e6e9ef] tabular-nums">
                      {o.is_tradable === false || o.odds_iddaa == null ? 'Oran kapalı' : formatOdds(o.odds_iddaa)}
                    </td>
                    <td className="px-3 py-2 text-right font-mono text-[#c5ccd8] tabular-nums">
                      {formatEv(o.ev)}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : null}
    </div>
  );
}
