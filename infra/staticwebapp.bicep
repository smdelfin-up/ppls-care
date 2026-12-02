// Placeholder for the Azure Static Web Apps module (P-6.9).
//
// The frontend is a Vite SPA: `npm run build` in `frontend/` emits `dist/`,
// which is deployed to an Azure Static Web App with the SPA fallback defined
// in `frontend/staticwebapp.config.json` (all non-file routes rewrite to
// /index.html so react-router deep links such as /dashboard/ledger work).
//
// The API base URL is baked in at build time via VITE_API_BASE_URL
// (see `frontend/.env.example`); in production it points at the Azure API
// Management gateway. No SWA Functions (`api_location`) are needed — the
// backend services are separate containers fronted by the gateway.
//
// The real Bicep module (resource group, networking, hosting, API
// Management, and the Static Web App resource) lands in Phase 7 (P-7.x)
// under `infra/`.
