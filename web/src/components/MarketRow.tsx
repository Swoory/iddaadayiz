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
      <div className="border-b border-[rgba(237,239,244,0.09)] py-4 last:border-b-0">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm font-medium text-[#edeff4]">{market.market_name}</span>
              <span className="rounded border border-[rgba(237,239,244,0.12)] px-2 py-0.5 text-xs text-[#858c9b]">
                {market.status === 'UNMAPPED' ? 'Modellenmedi' : 'Kilitli'}
              </span>
            </div>
            <p className="mt-1 text-xs text-[#858c9b]">
              {market.lock_reason || 'Bu market için doğrulanmış veri yok — tahmin üretilmedi'}
            </p>
          </div>

          {outcomes.length > 0 ? (
            <button
              type="button"
              onClick={() => setExpanded((v) => !v)}
              className="inline-flex min-h-[44px] items-center rounded border border-[rgba(237,239,244,0.09)] bg-[#0b0c0f] px-3 text-xs font-medium text-[#a4aab6] hover:border-[rgba(237,239,244,0.22)] hover:text-[#edeff4]"
            >
              {expanded ? 'Oranları gizle' : `Oranlar (${outcomes.length})`}
            </button>
          ) : null}
        </div>

        {expanded && outcomes.length > 0 ? (
          <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-3 md:grid-cols-4">
            {outcomes.map((o) => (
              <div
                key={o.name}
                className="flex items-center justify-between rounded border border-[rgba(237,239,244,0.09)] bg-[#0b0c0f] px-3 py-2 text-xs"
              >
                <span className="truncate text-[#a4aab6]">{o.name}</span>
                <span className="ml-2 font-mono text-[#edeff4] tabular-nums">
                  {o.is_tradable === false || o.odds_iddaa == null ? 'Kapalı' : formatOdds(o.odds_iddaa)}
                </span>
              </div>
            ))}
          </div>
        ) : null}
      </div>
    );
  }

  const confTone =
    market.confidence_label === 'Yüksek'
      ? 'border-[#4cc38a]/40 text-[#7fd4ab]'
      : market.confidence_label === 'Orta'
        ? 'border-[#d4a45c]/40 text-[#e4c287]'
        : 'border-[rgba(237,239,244,0.14)] text-[#a4aab6]';

  const evTone =
    market.ev !== null && market.ev !== undefined
      ? market.ev >= 0.03
        ? 'text-[#7fd4ab]'
        : market.ev <= -0.08
          ? 'text-[#ee8d90]'
          : 'text-[#edeff4]'
      : 'text-[#858c9b]';

  return (
    <div className="border-b border-[rgba(237,239,244,0.09)] py-4 last:border-b-0">
      <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm font-medium text-[#edeff4]">{market.market_name}</span>
            {market.is_core_market ? (
              <span className="rounded border border-[rgba(237,239,244,0.16)] px-2 py-0.5 text-xs text-[#a4aab6]">
                Çekirdek
              </span>
            ) : null}
            <span className={`rounded border px-2 py-0.5 text-xs tabular-nums ${confTone}`}>
              {market.confidence_label} · {market.confidence_score}
            </span>
            {market.divergence_note ? (
              <span className="rounded border border-[#d4a45c]/40 px-2 py-0.5 text-xs text-[#e4c287]">
                {market.divergence_note}
              </span>
            ) : null}
          </div>

          {market.rationale ? (
            <p className="mt-1 text-xs text-[#858c9b]">{market.rationale}</p>
          ) : null}

          {market.value_note ? (
            <p className="mt-1 text-xs font-medium text-[#7fd4ab] tabular-nums">{market.value_note}</p>
          ) : null}
        </div>

        <div className="flex flex-col gap-2 sm:flex-row sm:items-center lg:justify-end">
          <div className="grid grid-cols-5 gap-2 rounded border border-[rgba(237,239,244,0.09)] bg-[#0b0c0f] px-3 py-2 text-right">
            <div className="text-left">
              <div className="text-xs text-[#858c9b]">Seçim</div>
              <div className="mt-0.5 truncate text-xs font-medium text-[#edeff4]">{market.primary_pick}</div>
            </div>
            <div>
              <div className="text-xs text-[#858c9b]">Olasılık</div>
              <div className="mt-0.5 font-mono text-xs text-[#edeff4] tabular-nums">
                {formatPct(market.primary_prob)}
              </div>
            </div>
            <div>
              <div className="text-xs text-[#858c9b]">Adil</div>
              <div className="mt-0.5 font-mono text-xs text-[#a4aab6] tabular-nums">
                {formatOdds(market.fair_odds)}
              </div>
            </div>
            <div>
              <div className="text-xs text-[#858c9b]">İddaa</div>
              <div className="mt-0.5 font-mono text-xs text-[#edeff4] tabular-nums">
                {market.odds_iddaa != null ? formatOdds(market.odds_iddaa) : 'Kapalı'}
              </div>
            </div>
            <div>
              <div className="text-xs text-[#858c9b]">EV</div>
              <div className={`mt-0.5 font-mono text-xs tabular-nums ${evTone}`}>
                {formatEv(market.ev)}
              </div>
            </div>
          </div>

          {outcomes.length > 0 ? (
            <button
              type="button"
              onClick={() => setExpanded((v) => !v)}
              className="inline-flex min-h-[44px] items-center justify-center rounded border border-[rgba(237,239,244,0.09)] bg-[#0b0c0f] px-3 text-xs font-medium text-[#a4aab6] hover:border-[rgba(237,239,244,0.22)] hover:text-[#edeff4]"
            >
              {expanded ? 'Kapat' : `Tümü (${outcomes.length})`}
            </button>
          ) : null}
        </div>
      </div>

      {expanded && outcomes.length > 0 ? (
        <div className="mt-3 overflow-x-auto rounded border border-[rgba(237,239,244,0.09)] bg-[#0b0c0f]">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-[rgba(237,239,244,0.09)] text-xs text-[#858c9b]">
                <th className="px-3 py-2 font-medium">Seçenek</th>
                <th className="px-3 py-2 text-right font-medium">Model %</th>
                <th className="px-3 py-2 text-right font-medium">Adil oran</th>
                <th className="px-3 py-2 text-right font-medium">İddaa oranı</th>
                <th className="px-3 py-2 text-right font-medium">EV farkı</th>
              </tr>
            </thead>
            <tbody>
              {outcomes.map((o) => {
                const isPrimary = o.name === market.primary_pick;
                return (
                  <tr
                    key={o.name}
                    className={`border-b border-[rgba(237,239,244,0.06)] last:border-b-0 ${isPrimary ? 'bg-[#16191f]' : ''}`}
                  >
                    <td className="px-3 py-2 font-medium text-[#edeff4]">
                      {o.name}
                      {isPrimary ? <span className="ml-2 text-xs font-normal text-[#a4aab6]">Ana seçim</span> : null}
                    </td>
                    <td className="px-3 py-2 text-right font-mono text-[#edeff4] tabular-nums">
                      {formatPct(o.p_model)}
                    </td>
                    <td className="px-3 py-2 text-right font-mono text-[#a4aab6] tabular-nums">
                      {formatOdds(o.fair_odds)}
                    </td>
                    <td className="px-3 py-2 text-right font-mono text-[#edeff4] tabular-nums">
                      {o.is_tradable === false || o.odds_iddaa == null ? 'Oran kapalı' : formatOdds(o.odds_iddaa)}
                    </td>
                    <td className="px-3 py-2 text-right font-mono text-[#a4aab6] tabular-nums">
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
