// P-7.6 — Azure Functions timer (InvoiceDue job trigger).
//
// Creates:
//   - A Consumption-plan Azure Functions app `<prefix>-invoice-due` with a
//     timer trigger (default: every 30 minutes). On each tick it POSTs to
//     the billing-svc internal endpoint
//     `POST /v1/billing/jobs/invoice-due/run` (P-4.9) with a body of
//     `{ "now": null, "upcoming_days": 30 }` (null = today UTC).
//   - The function authenticates with a client-credentials JWT from the
//     P-7.5 External ID app (audience `ppls-care`, `roles` claim = the
//     app's assigned role). The billing-svc `get_current_user` dependency
//     decodes the JWT and the `require_role(Principal/Admin, Admin/Finance)`
//     gate passes.
//   - The client secret is never stored in app settings: when
//     `keyVaultName` is set, `ENTRA_CLIENT_SECRET` is a Key Vault reference
//     to secret `<prefix>-entra-client-secret` (P-7.5 vault, created by the
//     CD pipeline). The app's system-assigned managed identity needs
//     `Secret User` on that vault.
//
// The function source lives in the repo under infra/functions/invoice-due-timer/
// and is zip-deployed by the CD pipeline (Bicep cannot inline function source
// code). The `functionCode` output below is kept for reference only.
//
// Build: az bicep build --file infra/modules/invoice_due_timer.bicep

@description('Deployment name prefix (Functions app becomes <prefix>-invoice-due).')
param deploymentName string = 'ppls-care'

@description('Azure region for the Functions app.')
param location string = resourceGroup().location

@description('Billing-svc internal FQDN (from P-7.3, e.g. <prefix>-billing.<prefix>-cae.internal). Empty = derived from deploymentName.')
param billingEndpoint string = ''

@description('Timer schedule (NCRONTAB, 6 fields). Default: every 30 minutes.')
param schedule string = '0 */30 * * * *'

@description('Entra External ID app client ID (from P-7.5). Empty until the app exists.')
param entraAppClientId string = ''

@description('Entra tenant ID (from P-7.5).')
param entraTenantId string = ''

@description('API audience (aud) for the client-credentials token. Must match the services JWT_AUDIENCE.')
param entraApiAudience string = 'ppls-care'

@description('Upcoming window (days) for the InvoiceDue scan.')
param upcomingDays int = 30

@description('Key Vault name (P-7.5) holding the Entra client secret. Empty = ENTRA_CLIENT_SECRET left blank (set it manually).')
param keyVaultName string = ''

@description('Key Vault secret name for the Entra client secret.')
param clientSecretName string = '${deploymentName}-entra-client-secret'

var billingUrl = billingEndpoint == '' ? 'https://${deploymentName}-billing.${deploymentName}-cae.internal' : billingEndpoint

// Storage account names: 3-24 chars, lowercase alphanumeric only (no hyphens).
var storageName = '${toLower(replace(deploymentName, '-', ''))}invdue'

// The timer function code (single-file Python). Obtains a client-credentials
// JWT from the External ID app and POSTs to the billing-svc internal
// endpoint. The `now` field is null (today UTC); `upcoming_days` is set
// from the module parameter.
var functionCode = '''
import logging
import os

import requests

BILLING_ENDPOINT = os.environ.get("BILLING_ENDPOINT", "")
ENTRA_CLIENT_ID = os.environ.get("ENTRA_CLIENT_ID", "")
ENTRA_TENANT_ID = os.environ.get("ENTRA_TENANT_ID", "")
ENTRA_CLIENT_SECRET = os.environ.get("ENTRA_CLIENT_SECRET", "")
ENTRA_API_AUDIENCE = os.environ.get("ENTRA_API_AUDIENCE", "ppls-care")
UPCOMING_DAYS = int(os.environ.get("UPCOMING_DAYS", "30"))
TOKEN_URL = f"https://login.microsoftonline.com/{ENTRA_TENANT_ID}/oauth2/v2.0/token"
SCOPE = f"{ENTRA_API_AUDIENCE}/.default"


def get_token() -> str:
    """Obtain a client-credentials JWT from the P-7.5 External ID app."""
    if not ENTRA_CLIENT_ID or not ENTRA_TENANT_ID or not ENTRA_CLIENT_SECRET:
        raise RuntimeError("ENTRA_CLIENT_ID/ENTRA_TENANT_ID/ENTRA_CLIENT_SECRET not all set")
    resp = requests.post(
        TOKEN_URL,
        data={
            "grant_type": "client_credentials",
            "client_id": ENTRA_CLIENT_ID,
            "client_secret": ENTRA_CLIENT_SECRET,
            "scope": SCOPE,
        },
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()["access_token"]


def main(mytimer) -> dict:
    if not BILLING_ENDPOINT:
        logging.warning("BILLING_ENDPOINT not set; skipping invoice-due run.")
        return {"status": "skipped", "reason": "BILLING_ENDPOINT not set"}
    try:
        token = get_token()
        resp = requests.post(
            f"{BILLING_ENDPOINT}/v1/billing/jobs/invoice-due/run",
            headers={"Authorization": f"Bearer {token}"},
            json={"now": None, "upcoming_days": UPCOMING_DAYS},
            timeout=60,
        )
        resp.raise_for_status()
        logging.info("invoice-due run: %s", resp.text)
        return {"status": "ok", "response": resp.json()}
    except Exception as exc:
        logging.error("invoice-due run failed: %s", exc)
        return {"status": "error", "error": str(exc)}
'''

resource storage 'Microsoft.Storage/storageAccounts@2023-01-01' = {
  name: storageName
  location: location
  sku: { name: 'Standard_LRS' }
  kind: 'StorageV2'
  properties: {
    allowBlobPublicAccess: false
    minimumTlsVersion: 'TLS1_2'
  }
}

resource appPlan 'Microsoft.Web/serverfarms@2022-03-01' = {
  name: '${deploymentName}-invdue-plan'
  location: location
  kind: 'consumption'
  sku: {
    name: 'Y1'
    tier: 'Dynamic'
  }
  properties: {}
}

resource functionApp 'Microsoft.Web/sites@2022-03-01' = {
  name: '${deploymentName}-invoice-due'
  location: location
  kind: 'functionapp,linux'
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    serverFarmId: appPlan.id
    siteConfig: {
      linuxFxVersion: 'PYTHON|3.11'
      appSettings: [
        // FUNCTIONS_EXTENSION_VERSION is required for the Functions host to
        // start; without it the host runtime fails and creating the timer
        // function returns "InternalServerError from host runtime".
        { name: 'FUNCTIONS_EXTENSION_VERSION', value: '~4' }
        { name: 'FUNCTIONS_RUNTIME', value: 'python' }
        { name: 'FUNCTIONS_WORKER_RUNTIME', value: 'python' }
        // Let Oryx install requirements.txt (requests) during zip deploy.
        { name: 'SCM_DO_BUILD_DURING_DEPLOYMENT', value: 'true' }
        { name: 'BILLING_ENDPOINT', value: billingUrl }
        { name: 'ENTRA_CLIENT_ID', value: entraAppClientId }
        { name: 'ENTRA_TENANT_ID', value: entraTenantId }
        { name: 'ENTRA_API_AUDIENCE', value: entraApiAudience }
        { name: 'UPCOMING_DAYS', value: string(upcomingDays) }
        // Key Vault reference (never a literal secret); blank until the
        // P-7.5 vault + secret exist.
        { name: 'ENTRA_CLIENT_SECRET', value: keyVaultName != '' ? format('@Microsoft.KeyVault(SecretUri=https://{0}.vault.azure.net/secrets/{1}/latest)', keyVaultName, clientSecretName) : '' }
        { name: 'AzureWebJobsStorage', value: 'DefaultEndpointsProtocol=https;AccountName=${storage.name};AccountKey=${storage.listKeys().keys[0].value};EndpointSuffix=core.windows.net' }
      ]
    }
  }
}

// NOTE: The InvoiceDueTimer function is intentionally NOT created here as a
// Microsoft.Web/sites/functions ARM resource. Creating function resources via
// ARM on a Consumption plan is fragile (the host runtime rejects them until the
// app is fully provisioned, returning "InternalServerError from host runtime"),
// and the function needs its Python code deployed anyway. The function source
// (function_app.py + host.json + requirements.txt) lives in the repo under
// infra/functions/invoice-due-timer/ and is zip-deployed by the CD pipeline
// (see .github/workflows/cd.yml) after this module provisions the app.

output functionAppName string = functionApp.name
output functionAppId string = functionApp.id
output billingEndpoint string = billingUrl
output schedule string = schedule
// Reference only — the CD pipeline (P-8.3) zip-deploys the function source
// from infra/functions/invoice-due-timer/ instead (Bicep cannot inline code).
output functionCode string = functionCode
output requirementsText string = 'requests\n'