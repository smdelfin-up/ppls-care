// P-7.6 — Azure Static Web Apps (the frontend host).
//
// Creates:
//   - Static Web App `<prefix>-web` hosting the Vite SPA from `frontend/`.
//     The build command is `npm run build` (runs `tsc --noEmit && vite
//     build` and emits `dist/`). The SPA fallback is provided by
//     `frontend/public/staticwebapp.config.json` (copied to the root of
//     `dist/` by Vite) — all non-file routes rewrite to `/index.html` so
//     react-router deep links such as `/dashboard/ledger` survive a hard
//     refresh.
//   - No SWA Functions (`api_location`) — the backend services are separate
//     containers fronted by the P-7.6 API Management gateway. The API base
//     URL is baked in at build time via `VITE_API_BASE_URL` (set as a
//     Static Web Apps environment variable to the gateway's public URL).
//
// The `VITE_API_BASE_URL` environment variable is set to the gateway URL
// (from the P-7.6 APIM module output) so the frontend calls the gateway,
// never the internal Container Apps directly.
//
// Build: az bicep build --file infra/modules/staticwebapp.bicep

@description('Deployment name prefix (Static Web App becomes <prefix>-web).')
param deploymentName string = 'ppls-care'

@description('Azure region for the Static Web App.')
param location string = resourceGroup().location

@description('GitHub repo full name (owner/repo).')
param repoFullName string = 'ppls-care/ppls-care'

@description('Branch to deploy from.')
param branch string = 'main'

@description('App artifact location (Vite output dir, relative to repo root).')
param appArtifactLocation string = 'frontend/dist'

@description('Build command (Vite build with type-check).')
param buildCommand string = 'npm run build'

@description('API base URL (the P-7.6 APIM gateway public URL). Set as a build-time env var so Vite inlines it.')
param apiBaseUrl string = ''

@description('Custom domain (optional; empty = use the default *.azurestaticapps.net domain).')
param customDomain string = ''

resource swa 'Microsoft.Web/staticSites@2022-09-01' = {
  name: '${deploymentName}-web'
  location: location
  properties: {
    repositoryUrl: 'https://github.com/${repoFullName}'
    branch: branch
    repositoryToken: '' // set via the CD pipeline (GitHub App / PAT)
    buildCommand: buildCommand
    appArtifactLocation: appArtifactLocation
    // No apiLocation — no SWA Functions; the backend is the APIM gateway.
    environment: {
      VITE_API_BASE_URL: apiBaseUrl
    }
    // SPA fallback is provided by frontend/public/staticwebapp.config.json
    // (copied to dist/ root by Vite). No additional routing rules needed.
  }
  // Custom domain (optional). When empty, the default *.azurestaticapps.net
  // domain is used (assigned automatically by the platform).
  // The custom domain binding is a separate resource; omitted here to keep
  // the module deployable without a domain. Set via `az staticwebapp
  // domain` or the portal after the domain is provisioned.
}

output staticWebAppName string = swa.name
output defaultDomain string = '${swa.name}.azurestaticapps.net'
output customDomain string = customDomain