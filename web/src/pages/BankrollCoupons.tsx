import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { STRATEGY_DOT_COLORS } from '../components/CouponPortfolioCard';
import { formatDateTimeTR, formatOdds, formatPct, formatShortDateTR, formatTL, formatTimeTR } from '../lib/format';
import type { CouponRecord, CouponStatus, LegStatus, PublicBankroll } from '../lib/types';

interface BankrollCouponsProps {
  bankroll: PublicBankroll;
}

function couponStatusBadge(status: CouponStatus) {
  if (status === 'WON') {
    return { label: 'Kazandı', cls: 'border-[#4cc38a]/40 bg-[#4cc38a]/10 text-[#4cc38a]' };
  }
  if (status === 'LOST') {
    return { label: 'Kaybetti', cls: 'border-[#e5484d]/40 bg-[#e5484d]/10 text-[#f4b6b8]' };
  }
  if (status === 'VOID') {
    return { label: 'İade (1.00)', cls: 'border-white/[0.16] text-[#a1a1a6]' };
  }
  return { label: 'Bekliyor', cls: 'border-[#d4a45c]/40 bg-[#d4a45c]/10 text-[#e4c287]' };
}

function legStatusBadge(status: LegStatus) {
  if (status === 'WON') {
    return { label: 'Tuttu', cls: 'border-[#4cc38a]/40 text-[#4cc38a]' };
  }
  if (status === 'LOST') {
    return { label: 'Yattı', cls: 'border-[#e5484d]/40 text-[#f4b6b8]' };
  }
  if (status === 'VOID') {
    return { label: 'İade', cls: 'border-white/[0.16] text-[#a1a1a6]' };
  }
  return { label: 'Bekliyor', cls: 'border-white/[0.14] text-[#a1a1a6]' };
}

function CouponCard({ coupon }: { coupon: CouponRecord }) {
  const badge = couponStatusBadge(coupon.status);
  const wonLegs = coupon.legs.filter((l) => l.status === 'WON').length;
  const lostLegs = coupon.legs.filter((l) => l.status === 'LOST').length;
  const dotColor = STRATEGY_DOT_COLORS[(coupon.slot - 1) % STRATEGY_DOT_COLORS.length];

  return (
    <article
      data-testid="coupon-card"
      className="rounded-xl border border-white/[0.08] bg-[#19191b]"
    >
      <div className="flex flex-col gap-3 border-b border-white/[0.08] bg-[#222225] px-4 py-3.5 sm:flex-row sm:items-center sm:justify-between">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span
              className="inline-block h-2 w-2 shrink-0 rounded-full"
              style={{ backgroundColor: dotColor }}
              aria-hidden="true"
            />
            <h3 className="text-sm font-medium text-[#ededed]">{coupon.title}</h3>
            <span className="font-mono text-xs text-[#85858b] tabular-nums">{coupon.coupon_id}</span>
            <span className={`rounded border px-2 py-0.5 text-xs ${badge.cls}`}>{badge.label}</span>
          </div>
          <p className="mt-1 text-xs text-[#a1a1a6]">{coupon.description}</p>
        </div>

        <div className="grid grid-cols-4 gap-3 text-right text-xs tabular-nums">
          <div>
            <div className="text-[#85858b]">Tutar</div>
            <div className="mt-0.5 font-mono font-medium text-[#ededed]">{formatTL(coupon.stake_tl)}</div>
          </div>
          <div>
            <div className="text-[#85858b]">Oran</div>
            <div className="mt-0.5 font-mono font-medium text-[#ededed]">
              {formatOdds(coupon.effective_total_odds)}
            </div>
          </div>
          <div>
            <div className="text-[#85858b]">Model</div>
            <div className="mt-0.5 font-mono text-[#a1a1a6]">{formatPct(coupon.combined_prob)}</div>
          </div>
          <div>
            <div className="text-[#85858b]">{coupon.status === 'PENDING' ? 'Olası kazanç' : 'Ödeme'}</div>
            <div
              className={`mt-0.5 font-mono font-medium ${
                coupon.status === 'WON'
                  ? 'text-[#4cc38a]'
                  : coupon.status === 'LOST'
                    ? 'text-[#f4b6b8]'
                    : 'text-[#4cc38a]'
              }`}
            >
              {formatTL(coupon.status === 'PENDING' ? coupon.potential_payout_tl : coupon.payout_tl)}
            </div>
          </div>
        </div>
      </div>

      <div className="divide-y divide-white/[0.06]">
        {coupon.legs.map((leg, i) => {
          const lb = legStatusBadge(leg.status);
          return (
            <div
              key={`${leg.match_id}-${leg.market_key}-${i}`}
              className="flex flex-col gap-2 px-4 py-3 sm:flex-row sm:items-center sm:justify-between"
            >
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-[#85858b]">
                  <span className="font-mono text-[#d4d4d8] tabular-nums">
                    {formatShortDateTR(leg.kickoff_utc)} {formatTimeTR(leg.kickoff_utc)}
                  </span>
                  <span aria-hidden="true">·</span>
                  <span className="truncate text-[#a1a1a6]">{leg.league_name}</span>
                  {leg.ft_score ? (
                    <span className="rounded border border-white/[0.14] px-1.5 py-0.5 font-mono text-xs text-[#ededed] tabular-nums">
                      90dk: {leg.ft_score}
                    </span>
                  ) : null}
                </div>
                <Link
                  to={`/mac/${leg.match_id}`}
                  className="mt-1 inline-flex min-h-[44px] items-center text-sm font-medium text-[#ededed] hover:underline"
                >
                  {leg.home_team} — {leg.away_team}
                </Link>
              </div>

              <div className="flex flex-wrap items-center gap-2 sm:justify-end">
                <div className="rounded-lg border border-white/[0.08] bg-[#141415] px-3 py-2 text-xs">
                  <span className="text-[#85858b]">{leg.market_name}: </span>
                  <span className="font-medium text-[#ededed]">{leg.pick}</span>
                </div>
                <div className="flex items-center gap-2 font-mono text-xs tabular-nums">
                  <span className="text-[#ededed]">{formatOdds(leg.odds_iddaa)}</span>
                  <span className="text-[#85858b]">{formatPct(leg.p_model)}</span>
                </div>
                <span className={`rounded border px-2 py-1 text-xs ${lb.cls}`}>{lb.label}</span>
              </div>
            </div>
          );
        })}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-white/[0.08] px-4 py-2.5 text-xs text-[#85858b] tabular-nums">
        <span>
          Oynanma: {formatDateTimeTR(coupon.created_at_utc)}
          {coupon.settled_at_utc ? ` · Sonuçlanma: ${formatDateTimeTR(coupon.settled_at_utc)}` : ''}
        </span>
        <span>
          Ayaklar: {wonLegs} tuttu · {lostLegs} yattı · {coupon.legs.length} toplam
        </span>
      </div>
    </article>
  );
}

export function BankrollCoupons({ bankroll }: BankrollCouponsProps) {
  const [searchParams, setSearchParams] = useSearchParams();
  const [tab, setTab] = useState<'active' | 'settled' | 'ledger'>('active');

  const slotParam = searchParams.get('slot');
  const selectedSlot = slotParam ? Number(slotParam) : null;

  useEffect(() => {
    if (selectedSlot) setTab('active');
  }, [selectedSlot]);

  const displayedActive =
    selectedSlot && !Number.isNaN(selectedSlot)
      ? bankroll.active_coupons.filter((c) => c.slot === selectedSlot)
      : bankroll.active_coupons;

  const pnlTone =
    bankroll.realized_pnl_tl > 0
      ? 'text-[#4cc38a]'
      : bankroll.realized_pnl_tl < 0
        ? 'text-[#f4b6b8]'
        : 'text-[#ededed]';

  const tabBtn = (active: boolean) =>
    `inline-flex min-h-[44px] items-center rounded-lg border px-3 text-xs font-medium tabular-nums ${
      active
        ? 'border-white/[0.22] bg-[#222225] text-[#ededed]'
        : 'border-white/[0.08] bg-[#19191b] text-[#a1a1a6] hover:border-white/[0.16] hover:text-[#ededed]'
    }`;

  return (
    <main className="mx-auto max-w-[1260px] px-4 py-6 lg:px-8 lg:py-7">
      {/* Bankroll & ROI Summary */}
      <section className="rounded-xl border border-white/[0.08] bg-[#19191b] p-5">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <div>
            <h1 className="text-xl font-medium tracking-tight text-[#ededed] sm:text-2xl">
              Otonom kasa ve kombine kuponlar
            </h1>
            <p className="mt-1 text-xs text-[#85858b]">
              Başlangıç kasası {formatTL(bankroll.initial_bankroll_tl)} · Min. 100,00 TL kupon alt sınırı · 90 dk resmi
              skora göre otomatik sonuçlandırma
            </p>
          </div>
          <span className="font-mono text-xs text-[#85858b] tabular-nums">
            Tur #{bankroll.current_round_id} · {formatDateTimeTR(bankroll.updated_at_utc)}
          </span>
        </div>

        <div className="mt-4 grid grid-cols-2 gap-3 border-t border-white/[0.08] pt-4 lg:grid-cols-5">
          <div className="rounded-lg border border-white/[0.08] bg-[#141415] p-3">
            <div className="text-xs text-[#85858b]">Toplam varlık</div>
            <div
              data-testid="bankroll-equity"
              className="mt-1 font-mono text-lg font-medium text-[#ededed] tabular-nums"
            >
              {formatTL(bankroll.total_equity_tl)}
            </div>
          </div>

          <div className="rounded-lg border border-white/[0.08] bg-[#141415] p-3">
            <div className="text-xs text-[#85858b]">Kullanılabilir kasa</div>
            <div className="mt-1 font-mono text-lg font-medium text-[#ededed] tabular-nums">
              {formatTL(bankroll.available_balance_tl)}
            </div>
          </div>

          <div className="rounded-lg border border-white/[0.08] bg-[#141415] p-3">
            <div className="text-xs text-[#85858b]">Açık kuponlarda</div>
            <div className="mt-1 font-mono text-lg font-medium text-[#e4c287] tabular-nums">
              {formatTL(bankroll.reserved_in_open_coupons_tl)}
            </div>
          </div>

          <div className="rounded-lg border border-white/[0.08] bg-[#141415] p-3">
            <div className="text-xs text-[#85858b]">Net fark / ROI</div>
            <div className={`mt-1 font-mono text-lg font-medium tabular-nums ${pnlTone}`}>
              {formatTL(bankroll.realized_pnl_tl, true)}
            </div>
            <div className="mt-0.5 font-mono text-xs text-[#85858b] tabular-nums">
              ROI: {bankroll.roi_pct >= 0 ? '+' : ''}
              {bankroll.roi_pct.toFixed(1)}%
            </div>
          </div>

          <div className="col-span-2 rounded-lg border border-white/[0.08] bg-[#141415] p-3 lg:col-span-1">
            <div className="text-xs text-[#85858b]">Kupon özeti</div>
            <div className="mt-1 font-mono text-sm font-medium text-[#ededed] tabular-nums">
              {bankroll.won_coupons_count}G · {bankroll.lost_coupons_count}M · {bankroll.void_coupons_count}İ
            </div>
            <div className="mt-0.5 text-xs text-[#85858b] tabular-nums">
              {bankroll.open_coupons_count} açık · {bankroll.settled_coupons_count} sonuçlanan
            </div>
          </div>
        </div>

        {bankroll.status_note ? <p className="mt-3 text-xs text-[#a1a1a6]">{bankroll.status_note}</p> : null}
      </section>

      {/* View Switcher + Optional Slot Filter */}
      <div className="mt-6 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2" role="tablist" aria-label="Kupon görünümleri">
          <button
            type="button"
            className={tabBtn(tab === 'active')}
            onClick={() => {
              setTab('active');
            }}
          >
            Aktif kuponlar ({bankroll.active_coupons.length})
          </button>
          <button type="button" className={tabBtn(tab === 'settled')} onClick={() => setTab('settled')}>
            Sonuçlanan kuponlar ({bankroll.settled_coupons.length})
          </button>
          <button type="button" className={tabBtn(tab === 'ledger')} onClick={() => setTab('ledger')}>
            Kasa hareketleri ({bankroll.transactions.length})
          </button>
        </div>

        {tab === 'active' && selectedSlot ? (
          <button type="button" className={tabBtn(false)} onClick={() => setSearchParams({})}>
            Tüm 5 kuponu göster
          </button>
        ) : null}
      </div>

      {/* Active Coupons */}
      {tab === 'active' ? (
        <section className="mt-4 space-y-4" aria-label="Aktif kombine kuponlar">
          {displayedActive.length === 0 ? (
            <div className="rounded-xl border border-white/[0.08] bg-[#19191b] px-4 py-12 text-center text-sm text-[#a1a1a6]">
              Şu an açık kombine kupon yok. Yeni bültende en az 2 doğrulanmış maç açıldığında sonraki tur otomatik
              oynanır.
            </div>
          ) : (
            displayedActive.map((c) => <CouponCard key={c.coupon_id} coupon={c} />)
          )}
        </section>
      ) : null}

      {/* Settled Coupons */}
      {tab === 'settled' ? (
        <section className="mt-4 space-y-4" aria-label="Sonuçlanan kuponlar">
          {bankroll.settled_coupons.length === 0 ? (
            <div className="rounded-xl border border-white/[0.08] bg-[#19191b] px-4 py-12 text-center text-sm text-[#a1a1a6]">
              Henüz sonuçlanmış kupon yok. Aktif kuponlardaki maçlar 90 dk tamamlandığında otomatik olarak burada
              listelenir ve kazanç/kayıp kasaya işlenir.
            </div>
          ) : (
            bankroll.settled_coupons.map((c) => <CouponCard key={c.coupon_id} coupon={c} />)
          )}
        </section>
      ) : null}

      {/* Bankroll Ledger Transactions */}
      {tab === 'ledger' ? (
        <section className="mt-4" aria-label="Kasa hareketleri">
          <div className="overflow-x-auto rounded-xl border border-white/[0.08] bg-[#19191b]">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-white/[0.08] text-xs text-[#85858b]">
                  <th className="px-4 py-3 font-medium">Tarih (TR)</th>
                  <th className="px-4 py-3 font-medium">Açıklama</th>
                  <th className="px-4 py-3 text-right font-medium">Tutar</th>
                  <th className="px-4 py-3 text-right font-medium">Kalan kasa</th>
                </tr>
              </thead>
              <tbody>
                {bankroll.transactions.map((tx) => (
                  <tr key={tx.tx_id} className="border-b border-white/[0.06] last:border-b-0">
                    <td className="whitespace-nowrap px-4 py-3 font-mono text-[#85858b] tabular-nums">
                      {formatDateTimeTR(tx.timestamp_utc)}
                    </td>
                    <td className="px-4 py-3 text-[#ededed]">{tx.note}</td>
                    <td
                      className={`whitespace-nowrap px-4 py-3 text-right font-mono tabular-nums ${
                        tx.amount_tl > 0
                          ? 'text-[#4cc38a]'
                          : tx.amount_tl < 0
                            ? 'text-[#e4c287]'
                            : 'text-[#85858b]'
                      }`}
                    >
                      {formatTL(tx.amount_tl, true)}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 text-right font-mono text-[#ededed] tabular-nums">
                      {formatTL(tx.balance_after_tl)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}
    </main>
  );
}
