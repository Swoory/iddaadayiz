import { formatDateTimeTR } from './format';
import type { PublicStatus } from './types';

export const STALENESS_THRESHOLD_MS = 14 * 60 * 60 * 1000; // 14 hours per plan.md Section 5.2

export interface StatusBannerState {
  level: 'ok' | 'stale' | 'failed';
  headline: string;
  warningText: string | null;
}

export function evaluateStatusBanner(
  status: PublicStatus | null,
  fallbackGeneratedAt?: string | null,
  nowMs: number = Date.now(),
): StatusBannerState {
  const validIso = status?.last_valid_snapshot_at ?? fallbackGeneratedAt ?? null;
  const formattedValid = formatDateTimeTR(validIso);

  if (status && status.status === 'failed') {
    const reason = status.reason?.trim() || 'Doğrulama kapısı hatası';
    return {
      level: 'failed',
      headline: `Son güncelleme: ${formattedValid}`,
      warningText: `Güncelleme başarısız (${reason}) — son geçerli veri: ${formattedValid}`,
    };
  }

  if (validIso) {
    const validMs = Date.parse(validIso);
    if (!Number.isNaN(validMs) && nowMs - validMs > STALENESS_THRESHOLD_MS) {
      return {
        level: 'stale',
        headline: `Son güncelleme: ${formattedValid}`,
        warningText: `Veri bayatlamış olabilir — son geçerli veri: ${formattedValid}`,
      };
    }
  }

  return {
    level: 'ok',
    headline: `Son güncelleme: ${formattedValid}`,
    warningText: null,
  };
}
