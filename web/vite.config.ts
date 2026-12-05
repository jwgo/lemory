import react from '@vitejs/plugin-react';
import {fileURLToPath} from 'node:url';
import {defineConfig} from 'vitest/config';

const API = process.env.LEMORY_API ?? 'http://127.0.0.1:8391';

// Every server path the console talks to. Keys are regexes anchored at the
// path start so `/index` does not also capture `/index.html` in dev.
const PROXIED = [
  '^/api/',
  '^/status$',
  '^/health$',
  '^/index$',
  '^/search',
  '^/ask$',
  '^/context',
  '^/memory',
  '^/append$',
  '^/v1/',
];

const proxy = Object.fromEntries(
  PROXIED.map((key) => [
    key,
    {
      target: API,
      changeOrigin: true,
      // the server's CSRF guard accepts same-origin writes: present the
      // browser's write as coming from the API's own origin
      configure: (p: {on: (ev: string, cb: (req: {setHeader: (k: string, v: string) => void; getHeader: (k: string) => unknown}) => void) => void}) => {
        p.on('proxyReq', (req) => {
          if (req.getHeader('origin')) req.setHeader('origin', API);
        });
      },
    },
  ]),
);

export default defineConfig({
  base: './',
  plugins: [react()],
  build: {
    outDir: fileURLToPath(new URL('../src/lemory/interfaces/console/dist', import.meta.url)),
    emptyOutDir: true,
    sourcemap: false,
    target: 'es2023',
    // Astryx tokens use native light-dark(); targets that support it keep the
    // CSS minifier from lowering it (which would break mode switching)
    cssTarget: ['chrome123', 'edge123', 'firefox120', 'safari17.5'],
    chunkSizeWarningLimit: 900,
    assetsInlineLimit: 0,
  },
  server: {port: 5173, strictPort: true, proxy},
  test: {environment: 'node', include: ['src/**/*.test.ts']},
});
