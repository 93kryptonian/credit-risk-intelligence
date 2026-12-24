# CreditRisk Intelligence: web app

React, TypeScript, Vite, Tailwind CSS and shadcn/ui. It talks to the FastAPI backend
under `/api/v1`; in development Vite proxies `/api` to `http://localhost:8000`
(override with `VITE_API_PROXY`).

```bash
npm ci
npm run dev        # http://localhost:5173
npm run build      # type check and production build
npm run lint
```

End-to-end tests (Playwright) drive a running stack with the real API, database and
model bundles:

```bash
E2E_PASSWORD=<demonstration password> npx playwright test
# E2E_BASE_URL (default http://localhost:5173) and PW_CHROMIUM_PATH are optional
```

See the repository README for running the whole application with Docker Compose.
