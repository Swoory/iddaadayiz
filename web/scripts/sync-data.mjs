import { copyFileSync, existsSync, mkdirSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = dirname(fileURLToPath(import.meta.url));
const rootDir = resolve(__dirname, '..', '..');
const srcDir = resolve(rootDir, 'data', 'public');
const dstDir = resolve(__dirname, '..', 'public', 'data');

mkdirSync(dstDir, { recursive: true });

for (const file of ['snapshot.json', 'accuracy.json', 'bankroll.json', 'status.json']) {
  const from = resolve(srcDir, file);
  const to = resolve(dstDir, file);
  if (!existsSync(from)) {
    console.error(`[sync-data] Missing required public file: ${from}`);
    process.exit(1);
  }
  copyFileSync(from, to);
}

console.log(`[sync-data] Synced snapshot.json, accuracy.json, bankroll.json, status.json -> ${dstDir}`);
