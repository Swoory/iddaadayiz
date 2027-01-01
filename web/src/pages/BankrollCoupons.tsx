import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { STRATEGY_DOT_COLORS } from '../components/CouponPortfolioCard';
import { formatDateTimeTR, formatOdds, formatPct, formatShortDateTR, formatTL, formatTimeTR } from '../lib/format';
import type { CouponRecord, CouponStatus, LegStatus, PublicBankroll } from '../lib/types';

const STRATEGY_META: Array<{ slot: number; name: string }> = [
  { slot: 1, name: 'Güvenli Çekirdek' },
  { slot: 2, name: 'Dengeli Model' },
  { slot: 3, name: 'Değer Fırsatı (+EV)' },
  { slot: 4, name: 'Gol ve Tempo' },
  { slot: 5, name: 'Yüksek Oran Mantıklı Kombine' },
];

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

        <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-white/[0.08] pt-3.5">
          <a
            href="https://t.me/iddaadayiz_tr"
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex min-h-[44px] items-center gap-2 rounded-lg border border-white/[0.10] bg-[#141415] px-3 text-xs font-medium text-[#ededed] hover:border-white/[0.22]"
          >
            <span>Telegram Kanalı</span>
            <span className="font-mono text-[#85858b]">@iddaadayiz_tr</span>
          </a>
          <a
            href="https://t.me/swoory_iddaadayiz_bot"
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex min-h-[44px] items-center gap-2 rounded-lg border border-white/[0.10] bg-[#141415] px-3 text-xs font-medium text-[#a1a1a6] hover:border-white/[0.22] hover:text-[#ededed]"
          >
            <span>İnteraktif Bot</span>
            <span className="font-mono text-[#85858b]">/kupon · /bulten</span>
          </a>
        </div>
      </section>

      {/* 5-Strategy Performance Scorecard */}
      <section
        data-testid="strategy-scorecard"
        aria-label="5 strateji performans karnesi"
        className="mt-4 overflow-hidden rounded-xl border border-white/[0.08] bg-[#19191b]"
      >
        <div className="flex flex-wrap items-baseline justify-between gap-2 border-b border-white/[0.08] bg-[#222225] px-4 py-3">
          <h2 className="text-sm font-medium text-[#ededed]">Strateji karnesi</h2>
          <span className="text-xs text-[#85858b] tabular-nums">
            Sonuçlanan kuponlara göre 5 stratejinin net performansı
          </span>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-white/[0.08] text-xs text-[#85858b]">
                <th className="px-4 py-2.5 font-medium">Strateji</th>
                <th className="px-3 py-2.5 text-right font-medium">Skor</th>
                <th className="px-3 py-2.5 text-right font-medium">Yatırılan</th>
                <th className="px-3 py-2.5 text-right font-medium">Dönüş</th>
                <th className="px-3 py-2.5 text-right font-medium">Net</th>
                <th className="px-4 py-2.5 text-right font-medium">ROI</th>
              </tr>
            </thead>
            <tbody>
              {STRATEGY_META.map((st) => {
                const statRow = bankroll.strategy_stats?.find((r) => r.slot === st.slot);
                const sc = bankroll.settled_coupons.filter((c) => c.slot === st.slot);
                const acCount =
                  statRow?.open_count ??
                  bankroll.active_coupons.filter((c) => c.slot === st.slot && c.status === 'PENDING').length;
                const won = statRow?.won_count ?? sc.filter((c) => c.status === 'WON').length;
                const lost = statRow?.lost_count ?? sc.filter((c) => c.status === 'LOST').length;
                const voided = statRow?.void_count ?? sc.filter((c) => c.status === 'VOID').length;
                const totalSettled = won + lost + voided;
                const staked = statRow?.staked_tl ?? sc.reduce((sum, c) => sum + c.stake_tl, 0);
                const returned = statRow?.returned_tl ?? sc.reduce((sum, c) => sum + c.payout_tl, 0);
                const net = statRow?.net_profit_tl ?? returned - staked;
                const roi = statRow?.roi_pct ?? (staked > 0 ? (net / staked) * 100 : 0);
                const dotColor = STRATEGY_DOT_COLORS[(st.slot - 1) % STRATEGY_DOT_COLORS.length];
                const netCls =
                  net > 0 ? 'text-[#4cc38a]' : net < 0 ? 'text-[#f4b6b8]' : 'text-[#a1a1a6]';

                return (
                  <tr key={st.slot} className="border-b border-white/[0.06] last:border-b-0">
                    <td className="whitespace-nowrap px-4 py-2.5 text-[#ededed]">
                      <span className="inline-flex items-center gap-2">
                        <span
                          className="inline-block h-2 w-2 shrink-0 rounded-full"
                          style={{ backgroundColor: dotColor }}
                          aria-hidden="true"
                        />
                        <span className="font-mono text-[#85858b] tabular-nums">K{st.slot}</span>
                        <span>{st.name}</span>
                        {acCount > 0 ? (
                          <span className="rounded border border-white/[0.10] px-1.5 py-0.5 text-[10px] text-[#e4c287]">
                            {acCount} açık
                          </span>
                        ) : null}
                      </span>
                    </td>
                    <td className="whitespace-nowrap px-3 py-2.5 text-right font-mono text-[#a1a1a6] tabular-nums">
                      {totalSettled > 0 ? `${won}G · ${lost}M${voided > 0 ? ` · ${voided}İ` : ''}` : '—'}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2.5 text-right font-mono text-[#a1a1a6] tabular-nums">
                      {staked > 0 ? formatTL(staked) : '—'}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2.5 text-right font-mono text-[#ededed] tabular-nums">
                      {staked > 0 ? formatTL(returned) : '—'}
                    </td>
                    <td className={`whitespace-nowrap px-3 py-2.5 text-right font-mono font-medium tabular-nums ${netCls}`}>
                      {staked > 0 ? formatTL(net, true) : '—'}
                    </td>
                    <td className={`whitespace-nowrap px-4 py-2.5 text-right font-mono tabular-nums ${netCls}`}>
                      {staked > 0 ? `${roi >= 0 ? '+' : ''}${roi.toFixed(1)}%` : '—'}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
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
