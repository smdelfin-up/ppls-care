// P-7.6 — Azure Static Web Apps (the frontend host).
//
// The frontend is a Vite SPA: `npm run build` in `frontend/` emits `dist/`,
// which is deployed to an Azure Static Web App with the SPA fallback defined
// in `frontend/public/staticwebapp.config.json` (all non-file routes rewrite
// to /index.html so react-router deep links such as /dashboard/ledger work).
//
// The API base URL is baked in at build time via VITE_API_BASE_URL
// (see `frontend/.env.example`); in production it points at the Azure API
// Management gateway (P-7.6, `infra/modules/apimgw.bicep`). No SWA Functions
// (`api_location`) are needed — the backend services are separate containers
// fronted by the gateway.
//
// The real Bicep module is `infra/modules/staticwebapp.bicep` (P-7.6).
// This file is kept as a documented pointer; the module is wired into
// `infra/main.bicep` behind the `deployStaticWebApp` gate (default false).
