// P-7.6 — Azure Functions timer (InvoiceDue job trigger).
//
// Creates:
//   - A Consumption-plan (Linux Python 3.11) Azure Functions app
//     `<prefix>-invoice-due` with a timer trigger (default: every 30 minutes).
//     On each tick it POSTs to
//     the billing-svc endpoint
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

@description('Billing-svc public FQDN (from P-7.3, e.g. <prefix>-billing.<env-suffix>.<region>.azurecontainerapps.io). Empty = derived from deploymentName (legacy internal-FQDN shape).')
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
// JWT from the External ID app and POSTs to the billing-svc public
// endpoint (APIM gateway or the app's direct FQDN). The `now` field is
// null (today UTC); `upcoming_days` is set from the module parameter.
// Reference only — the authoritative source is
// infra/functions/invoice-due-timer/function_app.py (zip-deployed by CD).
// Kept in sync: stdlib-only (urllib.request), v2 programming model.
var functionCode = '''
import json
import logging
import os
import urllib.error
import urllib.parse
import urllib.request

import azure.functions as func

logger = logging.getLogger(__name__)

BILLING_ENDPOINT = os.environ.get("BILLING_ENDPOINT", "")
ENTRA_CLIENT_ID = os.environ.get("ENTRA_CLIENT_ID", "")
ENTRA_TENANT_ID = os.environ.get("ENTRA_TENANT_ID", "")
ENTRA_CLIENT_SECRET = os.environ.get("ENTRA_CLIENT_SECRET", "")
ENTRA_API_AUDIENCE = os.environ.get("ENTRA_API_AUDIENCE", "ppls-care")
UPCOMING_DAYS = int(os.environ.get("UPCOMING_DAYS", "30"))
TOKEN_URL = f"https://login.microsoftonline.com/{ENTRA_TENANT_ID}/oauth2/v2.0/token"
SCOPE = f"{ENTRA_API_AUDIENCE}/.default"

app = func.FunctionApp()


@app.timer_trigger(schedule="0 */30 * * * *", arg_name="mytimer", run_once=False)
def invoice_due_timer(mytimer: func.TimerRequest) -> None:
    if not BILLING_ENDPOINT:
        logger.warning("BILLING_ENDPOINT not set; skipping invoice-due run.")
        return
    if not (ENTRA_CLIENT_ID and ENTRA_TENANT_ID and ENTRA_CLIENT_SECRET):
        logger.warning("Entra settings incomplete; skipping invoice-due run.")
        return
    # ... obtains a client-credentials JWT and POSTs
    # {BILLING_ENDPOINT}/v1/billing/jobs/invoice-due/run with
    # {"now": null, "upcoming_days": UPCOMING_DAYS} (see function_app.py).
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
  kind: 'functionapp'
  sku: {
    name: 'Y1'
    tier: 'Dynamic'
  }
  // reserved: true makes this a Linux-capable Consumption plan. Without it the
  // plan defaults to Windows (reserved: false) and cannot host the Linux app.
  properties: {
    reserved: true
  }
}

resource functionApp 'Microsoft.Web/sites@2022-03-01' = {
  name: '${deploymentName}-invoice-due'
  location: location
  // Linux Functions app: kind must include ',linux', properties.reserved must
  // be true, and the runtime is declared via siteConfig.linuxFxVersion
  // (pythonVersion is Windows-only and stays empty on Linux).
  kind: 'functionapp,linux'
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    serverFarmId: appPlan.id
    reserved: true
    siteConfig: {
      linuxFxVersion: 'PYTHON|3.11'
      alwaysOn: false
      minTlsVersion: '1.2'
      appSettings: [
        // FUNCTIONS_EXTENSION_VERSION is required for the Functions host to
        // start; without it the host runtime fails and creating the timer
        // function returns "InternalServerError from host runtime".
        { name: 'FUNCTIONS_EXTENSION_VERSION', value: '~4' }
        { name: 'FUNCTIONS_WORKER_RUNTIME', value: 'python' }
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

// Grant the Functions managed identity "Key Vault Secrets User" so the
// ENTRA_CLIENT_SECRET Key Vault reference (above) resolves. Scoped to the
// resource group (the vault lives in a sibling module, and a role-assignment
// `scope` needs a resource symbol, not an id string); RBAC must be enabled on
// the vault (keyvault.bicep sets enableRbacAuthorization: true). Only deployed
// when a vault name is provided.
resource kvSecretsUserRoleAssignment 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (keyVaultName != '') {
  name: guid(functionApp.id, 'kv-secrets-user')
  scope: resourceGroup()
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '4633458b-17de-408a-b874-0445c86b69e6') // Key Vault Secrets User
    principalId: functionApp.identity.principalId
    principalType: 'ServicePrincipal'
    description: 'Invoice-due timer MI reads the Entra client secret from Key Vault'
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
// The timer is stdlib-only (urllib.request): requirements.txt has no packages.
output requirementsText string = ''