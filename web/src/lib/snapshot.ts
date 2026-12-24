import type { AccuracySummary, PublicBankroll, PublicSnapshot, PublicStatus } from './types';

const BASE = import.meta.env.BASE_URL || '/';

async function fetchJson<T>(relativePath: string): Promise<T> {
  const url = `${BASE}${relativePath}`;
  const resp = await fetch(url, { cache: 'no-cache' });
  if (!resp.ok) {
    throw new Error(`HTTP ${resp.status} while loading ${relativePath}`);
  }
  return (await resp.json()) as T;
}

export interface AppDataBundle {
  snapshot: PublicSnapshot;
  accuracy: AccuracySummary;
  bankroll: PublicBankroll;
  status: PublicStatus;
}

export async function loadAppData(): Promise<AppDataBundle> {
  const [status, snapshot, accuracy, bankroll] = await Promise.all([
    fetchJson<PublicStatus>('data/status.json'),
    fetchJson<PublicSnapshot>('data/snapshot.json'),
    fetchJson<AccuracySummary>('data/accuracy.json'),
    fetchJson<PublicBankroll>('data/bankroll.json'),
  ]);
  return { status, snapshot, accuracy, bankroll };
}
