const TR_TZ = 'Europe/Istanbul';

function pad2(n: number): string {
  return String(n).padStart(2, '0');
}

function getTrParts(iso: string): Record<string, string> {
  const d = new Date(iso);
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone: TR_TZ,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).formatToParts(d);
  const out: Record<string, string> = {};
  for (const p of parts) {
    if (p.type !== 'literal') out[p.type] = p.value;
  }
  return out;
}

/** Format UTC ISO string as GG.AA.YYYY SS:DD TR */
export function formatDateTimeTR(iso?: string | null): string {
  if (!iso) return '—';
  const p = getTrParts(iso);
  return `${p.day}.${p.month}.${p.year} ${p.hour}:${p.minute} TR`;
}

/** Format UTC ISO string as SS:DD */
export function formatTimeTR(iso: string): string {
  const p = getTrParts(iso);
  return `${p.hour}:${p.minute}`;
}

/** Format UTC ISO string as GG.AA */
export function formatShortDateTR(iso: string): string {
  const p = getTrParts(iso);
  return `${p.day}.${p.month}`;
}

/** Return YYYY-MM-DD calendar date in Europe/Istanbul */
export function trCalendarDay(dateOrIso: Date | string): string {
  const iso = typeof dateOrIso === 'string' ? dateOrIso : dateOrIso.toISOString();
  const p = getTrParts(iso);
  return `${p.year}-${p.month}-${p.day}`;
}

export function getTodayAndTomorrowTR(now: Date = new Date()): { today: string; tomorrow: string } {
  const today = trCalendarDay(now);
  const tomorrowDate = new Date(now.getTime() + 24 * 60 * 60 * 1000);
  const tomorrow = trCalendarDay(tomorrowDate);
  return { today, tomorrow };
}

export function formatPct(p?: number | null): string {
  if (p === null || p === undefined || Number.isNaN(p)) return '—';
  return `%${(p * 100).toFixed(1)}`;
}

export function formatOdds(o?: number | null): string {
  if (o === null || o === undefined || Number.isNaN(o)) return '—';
  return o.toFixed(2);
}

export function formatEv(ev?: number | null): string {
  if (ev === null || ev === undefined || Number.isNaN(ev)) return '—';
  const pct = ev * 100;
  return `${pct >= 0 ? '+' : ''}%${pct.toFixed(1)}`;
}

export function formatNum(v?: number | null, digits = 1): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '—';
  return v.toFixed(digits);
}

export function formatDayMonthYear(iso: string): string {
  const p = getTrParts(iso);
  return `${pad2(Number(p.day))}.${pad2(Number(p.month))}.${p.year}`;
}

export function formatLongDateTR(iso?: string | null): string {
  const d = iso ? new Date(iso) : new Date();
  return new Intl.DateTimeFormat('tr-TR', {
    timeZone: TR_TZ,
    day: 'numeric',
    month: 'long',
    year: 'numeric',
  }).format(d);
}

export function formatTL(amount?: number | null, signed = false): string {
  if (amount === null || amount === undefined || Number.isNaN(amount)) return '—';
  const absFormatted = new Intl.NumberFormat('tr-TR', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(Math.abs(amount));
  if (amount < 0) return `-${absFormatted} TL`;
  if (signed && amount > 0) return `+${absFormatted} TL`;
  return `${absFormatted} TL`;
}
