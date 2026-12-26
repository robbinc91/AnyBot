# AnyBot frontend (PWA)

React 19 + TypeScript + Vite + Tailwind CSS + vite-plugin-pwa.

```bash
npm ci
npm run dev        # http://localhost:5173, proxies /api to http://localhost:8000
npm run typecheck
npm run lint
npm run build      # outputs dist/ including manifest.webmanifest and sw.js
```

The service worker precaches the app shell and static assets; everything under `/api/` is network-only (ADR-004).
