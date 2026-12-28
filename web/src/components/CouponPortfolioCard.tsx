import { Link } from 'react-router-dom';
import { formatOdds, formatPct, formatTL } from '../lib/format';
import type { PublicBankroll } from '../lib/types';

export const STRATEGY_DOT_COLORS = ['#4cc38a', '#60a5fa', '#d4a45c', '#2dd4bf', '#f472b6'] as const;

interface CouponPortfolioCardProps {
  bankroll: PublicBankroll;
}

export function CouponPortfolioCard({ bankroll }: CouponPortfolioCardProps) {
  const activeCoupons = bankroll.active_coupons ?? [];
  const totalPotential = activeCoupons.reduce((s, c) => s + (c.potential_payout_tl || 0), 0);
  const totalStaked = bankroll.reserved_in_open_coupons_tl;

  const sortedPayouts = [...activeCoupons]
    .map((c) => c.potential_payout_tl || 0)
    .sort((a, b) => a - b);
  const minSingle = sortedPayouts[0] ?? 0;
  const maxSingle = sortedPayouts[sortedPayouts.length - 1] ?? 0;
  const twoSmallest = sortedPayouts.length >= 2 ? sortedPayouts[0] + sortedPayouts[1] : minSingle;

  return (
    <section
      aria-label="Aktif kombine portföyü"
      className="rounded-xl border border-white/[0.08] bg-[#19191b] p-5"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="text-xs text-[#a1a1a6]">Tur #{bankroll.current_round_id} kombine portföyü</div>
          <div className="mt-1 flex flex-wrap items-baseline gap-2 tabular-nums">
            <span className="font-mono text-2xl font-medium tracking-tight text-[#ededed]">
              {formatTL(totalPotential)}
            </span>
            <span className="text-xs text-[#85858b]">toplam olası ödeme</span>
          </div>
          <div className="mt-1 text-xs text-[#85858b] tabular-nums">
            Yatırılan {formatTL(totalStaked)} · {activeCoupons.length} aktif kupon · min. 100,00 TL
          </div>
        </div>

        <Link
          to="/kuponlar"
          className="inline-flex min-h-[44px] items-center rounded-lg border border-white/[0.10] bg-[#222225] px-3.5 text-xs font-medium text-[#ededed] hover:border-white/[0.22]"
        >
          {activeCoupons.length > 0 ? `${activeCoupons.length} kuponu aç →` : 'Kuponlara git →'}
        </Link>
      </div>

      {activeCoupons.length === 0 ? (
        <div className="mt-4 rounded-lg border border-white/[0.06] bg-[#141415] px-4 py-8 text-center text-xs text-[#a1a1a6]">
          Şu an açık kombine kupon yok. Yeni bültende yeterli doğrulanmış maç açıldığında sonraki tur otomatik başlar.
        </div>
      ) : (
        <>
          <div className="mt-4 divide-y divide-white/[0.06] border-t border-white/[0.08]">
            {activeCoupons.map((c, i) => {
              const dotColor = STRATEGY_DOT_COLORS[(c.slot - 1) % STRATEGY_DOT_COLORS.length] ?? STRATEGY_DOT_COLORS[i % 5];
              const shortTitle = c.title.replace(/^Kupon \d+ · /, '');
              const won = c.legs.filter((l) => l.status === 'WON').length;
              const lost = c.legs.filter((l) => l.status === 'LOST').length;
              const pending = c.legs.filter((l) => l.status === 'PENDING').length;
              const probPct = Math.max(4, Math.min(100, c.combined_prob * 100));

              return (
                <Link
                  key={c.coupon_id}
                  to={`/kuponlar?slot=${c.slot}`}
                  className="flex min-h-[56px] flex-col gap-2 py-3 hover:bg-white/[0.02] sm:flex-row sm:items-center sm:justify-between"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        className="inline-block h-2 w-2 shrink-0 rounded-full"
                        style={{ backgroundColor: dotColor }}
                        aria-hidden="true"
                      />
                      <span className="font-mono text-xs text-[#85858b] tabular-nums">K{c.slot}</span>
                      <span className="truncate text-sm font-medium text-[#ededed]">{shortTitle}</span>
                      <span className="rounded border border-white/[0.08] bg-[#141415] px-1.5 py-0.5 font-mono text-[11px] text-[#a1a1a6] tabular-nums">
                        {c.legs.length} maç
                      </span>
                    </div>

                    <div className="mt-1.5 flex flex-wrap items-center gap-3 text-xs text-[#85858b] tabular-nums">
                      <span className="inline-flex items-center gap-2">
                        <span className="inline-block h-1.5 w-20 overflow-hidden rounded-sm border border-white/[0.06] bg-[#141415]">
                          <span
                            className="block h-full"
                            style={{ width: `${probPct.toFixed(1)}%`, backgroundColor: dotColor }}
                          />
                        </span>
                        <span className="font-mono text-[#a1a1a6]">Model {formatPct(c.combined_prob)}</span>
                      </span>
                      <span className="font-mono text-[#ededed]">Oran {formatOdds(c.effective_total_odds)}</span>
                      <span className="inline-flex items-center gap-1.5 font-mono text-[11px]">
                        {c.legs.map((l, idx) => (
                          <span
                            key={`${l.match_id}-${idx}`}
                            title={`${l.home_team} — ${l.away_team}: ${l.pick}`}
                            className={`inline-block h-2 w-2 rounded-full ${
                              l.status === 'WON'
                                ? 'bg-[#4cc38a]'
                                : l.status === 'LOST'
                                  ? 'bg-[#e5484d]'
                                  : l.status === 'VOID'
                                    ? 'bg-[#85858b]'
                                    : 'bg-[#d4a45c]'
                            }`}
                          />
                        ))}
                        <span className="text-[#85858b]">
                          {won}T·{lost}Y·{pending}B
                        </span>
                      </span>
                    </div>
                  </div>

                  <div className="flex items-baseline justify-between gap-2 border-t border-white/[0.04] pt-2 text-right font-mono text-xs tabular-nums sm:block sm:border-t-0 sm:pt-0">
                    <div className="text-[#a1a1a6]">{formatTL(c.stake_tl)}</div>
                    <div className="text-sm font-medium text-[#4cc38a]">{formatTL(c.potential_payout_tl)}</div>
                  </div>
                </Link>
              );
            })}
          </div>

          <div className="mt-3 rounded-lg border border-white/[0.06] bg-[#141415] px-3.5 py-2.5 text-xs text-[#a1a1a6] tabular-nums">
            {maxSingle >= totalStaked ? (
              <span>
                Başabaş özeti: En yüksek tek kupon (<strong className="font-mono text-[#ededed]">{formatTL(maxSingle)}</strong>) veya
                herhangi 2 kupon (<strong className="font-mono text-[#4cc38a]">{formatTL(twoSmallest)}+</strong>) tuttuğunda tur net kârda kapanır.
              </span>
            ) : (
              <span>
                Başabaş özeti: Tek kupon dönüşü{' '}
                <strong className="font-mono text-[#ededed]">
                  {formatTL(minSingle)}–{formatTL(maxSingle)}
                </strong>{' '}
                · Herhangi 2 kupon tuttuğunda en az{' '}
                <strong className="font-mono text-[#4cc38a]">{formatTL(twoSmallest - totalStaked, true)}</strong> net kâr.
              </span>
            )}
          </div>
        </>
      )}
    </section>
  );
}
