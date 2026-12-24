import type { AccuracySummary, PublicSnapshot, PublicStatus } from './types';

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
  status: PublicStatus;
}

export async function loadAppData(): Promise<AppDataBundle> {
  const [status, snapshot, accuracy] = await Promise.all([
    fetchJson<PublicStatus>('data/status.json'),
    fetchJson<PublicSnapshot>('data/snapshot.json'),
    fetchJson<AccuracySummary>('data/accuracy.json'),
  ]);
  return { status, snapshot, accuracy };
}
