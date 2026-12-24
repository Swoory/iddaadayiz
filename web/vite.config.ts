import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';
import { VitePWA } from 'vite-plugin-pwa';

const basePath = process.env.VITE_BASE_PATH || '/iddaadayiz/';

export default defineConfig({
  base: basePath,
  plugins: [
    react(),
    tailwindcss(),
    VitePWA({
      registerType: 'autoUpdate',
      includeAssets: ['robots.txt', 'icons/icon-192.png', 'icons/icon-512.png'],
      manifest: {
        name: 'iddaadayiz — Futbol Analiz Terminali',
        short_name: 'iddaadayiz',
        description: 'Sıfır sahte veri ve fail-closed doğrulamalı kişisel futbol analiz terminali.',
        lang: 'tr',
        start_url: basePath,
        scope: basePath,
        display: 'standalone',
        background_color: '#0a0b0d',
        theme_color: '#0a0b0d',
        icons: [
          {
            src: 'icons/icon-192.png',
            sizes: '192x192',
            type: 'image/png',
            purpose: 'any maskable',
          },
          {
            src: 'icons/icon-512.png',
            sizes: '512x512',
            type: 'image/png',
            purpose: 'any maskable',
          },
        ],
      },
      workbox: {
        // Exclude large dynamic JSON snapshots from static precache (2 MiB Workbox cap)
        globPatterns: ['**/*.{js,css,html,ico,png,svg,webmanifest}'],
        globIgnores: ['**/data/**'],
        runtimeCaching: [
          {
            urlPattern: /\/data\/.*\.json$/i,
            handler: 'NetworkFirst',
            options: {
              cacheName: 'iddaadayiz-data-cache',
              networkTimeoutSeconds: 5,
              expiration: {
                maxEntries: 10,
                maxAgeSeconds: 60 * 60 * 24 * 14,
              },
              cacheableResponse: {
                statuses: [0, 200],
              },
            },
          },
        ],
      },
    }),
  ],
});
