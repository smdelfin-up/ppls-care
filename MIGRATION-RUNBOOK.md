# PPLS-CARE — Azure Account Migration Runbook

Moving the whole stack from the exhausted trial/student subscription
(`50f54182-a965-42bf-babf-b74e2126c21a`) to a fresh **Azure for Students**
subscription ($100 credit / 12 months, renewable, no credit card).

Everything in `ppls-care-rg` is defined as code (`infra/main.bicep` + modules +
`infra/params/*.json`), container images live on GHCR (independent of Azure),
and CI/CD auth is GitHub OIDC (no long-lived secrets) — so the stack is fully
reproducible in a new account.

---

## Prerequisites

- [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli) logged in
  (you will log into **two** accounts during this migration).
- `psql` / `pg_dump` 16+ on PATH (for the optional data backup / reseed steps).
- Owner access to the GitHub repo `smdelfin-up/ppls-care` (to update vars/secrets).

Scripts live in `ppls-care/scripts/` and follow the existing `power.ps1`
conventions (comment-based help, `$ErrorActionPreference = "Stop"`,
`$LASTEXITCODE` checks).

---

## Phase 0 — Back up live data — **SKIPPED (not needed)**

> **Decision (2026-12-21):** the old deployment holds only **test data**
> (development stage — no real students, invoices, or photos). Schema + seed
> are reproducible from `infra/db/*.sql`, so there is nothing worth backing
> up. Go straight to Phase 1.

`scripts/backup-data.ps1` is kept in the repo for future migrations (e.g. if
the stack ever holds real data): it does `pg_dump` + blob download.

---

## Phase 1 — WIPE the old account

> ⚠️ **Irreversible.** Deleting stops all *future* charges; anything metered
> before deletion still appears on the next invoice.

```powershell
cd ppls-care
# 1. Dry run — list every RG and resource count:
.\scripts\wipe-account.ps1

# 2. Delete everything (asks for confirmation):
.\scripts\wipe-account.ps1 -Force

# 3. Wait ~5 minutes, re-run the dry run to confirm the list is empty.
```

The script deletes **every** resource group in the subscription — including
the auto-created Static Web App RG (`purple-cliff-0a8347400`), which is easy
to miss because it isn't `ppls-care-rg`.

**Verify billing stopped:** Azure portal → Cost Management + Billing →
Cost Analysis by resource, grouped by day. After ~24 h the daily spend should
be $0 for new meters.

> **✅ DONE 2026-12-21:** All 4 resource groups deleted (`ppls-care-rg` with
> its 17 resources, `NetworkWatcherRG`, `DefaultResourceGroup-SEA`,
> `DefaultResourceGroup-EA`). `az group list` returns `[]`. Consumption API
> shows 135 historical usage entries, **all with `pretaxCost = None`** (fully
> covered by the student credit — nothing was ever billed). The old
> subscription is clean; no further charges will accrue.

---

## Phase 2 — Sign up & RECREATE in the new account

1. Sign up at <https://azure.microsoft.com/en-us/free/students/> with your
   student status (no credit card required).
2. Note the **new subscription id** and **tenant id**:
   ```powershell
   az login
   az account show --query "{id:id, tenant:tenantId, name:name}" -o json
   ```
3. Recreate the resource group + full stack (10–20 min):
   ```powershell
   cd ppls-care
   .\scripts\recreate-infra.ps1 -SubscriptionId <new-sub-id>
   ```
   This deploys `infra/main.bicep` with all toggles ON using
   `infra/params/cd.parameters.json` as the base (the same file the CD
   pipeline uses) and saves outputs to `infra/deploy/recreate-outputs.json`.

   > **Name collisions:** storage account and Key Vault names derive from
   > `deploymentName` (`ppls-care` → `ppls-care…`), which is **globally
   > unique**. The old names are freed a few minutes after RG deletion, but
   > if the deployment fails on a name conflict, wait 15–30 minutes and
   > re-run, or change `deploymentName` in `infra/params/cd.parameters.json`.

---

## Phase 3 — Re-point GitHub (CI/CD + secrets)

### 3a. New OIDC federated app (no secrets needed for login)

```powershell
cd ppls-care
.\scripts\register-oidc-app.ps1 -GitHubRepo "smdelfin-up/ppls-care" -SubscriptionId <new-sub-id>
```

Then set these **repo Variables** (Settings → Secrets and variables →
Actions → Variables):

| Variable | Value |
|---|---|
| `AZURE_CLIENT_ID` | printed by the script |
| `AZURE_TENANT_ID` | new tenant id |
| `AZURE_SUBSCRIPTION_ID` | new subscription id |
| `RESOURCE_GROUP` | `ppls-care-rg` |

### 3b. Regenerate secrets

After the infra deployment, collect the new values and set them as **repo
Secrets**:

| Secret | Where to get it |
|---|---|
| `PG_ADMIN_PASSWORD` | the password you entered in Phase 2 |
| `EVENTGRID_TOPIC_KEY` | `az eventgrid topic key list -n ppls-care-events -g ppls-care-rg` |
| `BLOB_CONNECTION_STRING` | `az storage account show-connection-string -n <storageAccountName> -g ppls-care-rg` |
| `ADMISSIONS_DATABASE_URL` | compose from `004_roles.sql` output + new server FQDN (see below) |
| `BILLING_DATABASE_URL` | same |
| `ENGAGEMENT_DATABASE_URL` | same |

DSN format (async, matches `postgresql+asyncpg://` used by the services):
```
postgresql+asyncpg://<role>:<password>@<new-pg-fqdn>:5432/ppls_care?sslmode=require
```

### 3c. Trigger a redeploy

Push any commit to `main` (or re-run the last workflow). The CD pipeline
injects the secrets into `main.bicep` and reconciles the Container Apps env /
Event Grid endpoints. Note `cd.parameters.json` still contains **old-account**
endpoint values (`whitemoss-…`, `ppls-care-events`); the deployment overwrites
the resources, but if ARM rejects a stale endpoint, clear those parameter
values in `infra/params/cd.parameters.json` and let the outputs drive them.

---

## Phase 4 — Database schema + seed

Two options:

**4a. Fresh schema + demo seed** (if you skipped the Phase 0 backup):
```powershell
cd ppls-care
.\scripts\reseed-db.ps1 -ServerFqdn <new-pg-fqdn>
```
Applies `001–009` DDL (idempotent) + `006_seed.sql`, prints row counts.

**4b. Restore the backup** (if you ran Phase 0):
```powershell
psql -h <new-pg-fqdn> -U pplsadmin -d ppls_care -f G:\ppls-backup-…\ppls_care_….sql
```
(Or restore the `-Fc` custom dump with `pg_restore` if available.)
Then re-upload the blob backups:
```powershell
az storage blob upload-batch -s G:\ppls-backup-…\blobs-docs     -d docs     --account-name <new-sa> --auth-mode login
az storage blob upload-batch -s G:\ppls-backup-…\blobs-receipts -d receipts --account-name <new-sa> --auth-mode login
```

---

## Phase 5 — Frontend + bookkeeping

1. **Static Web App:** the Bicep module creates the SWA resource, but the Vite
   bundle is deployed separately with the SWA CLI (per
   `References/MODULE_PROMPTS_AZURE_DEPLOY.md`):
   ```powershell
   cd ppls-care\frontend
   npm run build
   $TOKEN = az staticwebapp secrets list -n <new-swa-name> -g ppls-care-rg --query properties.apiKey -o tsv
   npx @azure/static-web-apps-cli deploy ./dist --deployment-token $TOKEN --env production
   ```
   Record the new `*.azurestaticapps.net` hostname.
2. **Update `deploy-state.json`** with the new FQDNs, SWA URL, and storage
   account name (keep the changelog history; add a new entry).
3. **Update `References/TESTER_GUIDE.md`** with the new frontend URL.
4. **Cost guardrails** (your `COST-ESTIMATE.md`: ~$45/mo idle, up to ~$198
   active — the $100 student credit will not last long under active use):
   - Run `.\scripts\power.ps1` to stop PostgreSQL (~$27/mo) when not demoing.
   - Container Apps already scale to zero (`minReplicas = 0`).
   - Watch Log Analytics ingestion in Cost Analysis weekly.

---

## Rollback / troubleshooting

- **Name conflict on storage/KV:** wait for the old name to be released
  (15–30 min after RG deletion) and re-run `recreate-infra.ps1`, or change
  `deploymentName`.
- **CD login fails (AADSTS70025 / invalid issuer):** the federated credential
  subject must exactly match `repo:<owner>/<repo>:ref:heads/main` — check
  `az ad app federated-credential list --id <appId>`.
- **Services can't reach Postgres:** the Flexible Server firewall currently
  allows all (`0.0.0.0`, per `References/MODULE_PROMPTS_AZURE_DEPLOY.md`
  known-issue #4) — confirm `publicNetworkAccess = Enabled` and that the
  server finished creating (~10 min).
- **Old account still billing:** re-run `wipe-account.ps1` dry-run; any RG
  left (especially SWA auto-created ones) delete manually with
  `az group delete -n <rg> --yes`.