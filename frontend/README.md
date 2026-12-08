# InsightFlow AI frontend

React 18 + Vite + TypeScript + Tailwind 3 + Recharts. Bilingual (EN/AR, RTL).

- `npm install`, `npm run dev` (port 5173). The dev server proxies `/api/*` to `http://127.0.0.1:8000 (or VITE_PROXY_TARGET)` and strips the `/api` prefix.
- `npm run build` type-checks and outputs `dist/`.
- **Production:** set `VITE_API_URL` to the deployed FastAPI URL (for example `https://api.example.com`) at build time. Vercel: add it as an environment variable (`vercel.json` provides the SPA rewrite). Docker: `docker build --build-arg VITE_API_URL=https://api.example.com -t insightflow-web .` (nginx serves `dist/` with SPA fallback). The backend must allow the frontend origin via CORS.
