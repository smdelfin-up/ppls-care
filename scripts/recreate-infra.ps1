<#
.SYNOPSIS
    Phase 2 — RECREATE the stack in the NEW Azure for Students subscription.

.DESCRIPTION
    1. Verifies you are logged into the new subscription (refuses the old one).
    2. Creates the resource group.
    3. Deploys infra/main.bicep with all toggles ON, using cd.parameters.json
       as the base (same file the CD pipeline uses) plus runtime overrides:
         - pgAdminPassword  (prompted, or -PgAdminPassword)
         - imageTag         (defaults to 'latest' — the CD pipeline will pin
                             the SHA on its next run)
       The DSN/topic-key/blob-connection-string parameters are left empty here;
       the CD pipeline injects them from GitHub secrets on its next run.
    4. Prints the deployment outputs you must copy into GitHub vars/secrets
       and deploy-state.json.

    NOTE: cd.parameters.json contains OLD-account endpoints (whitemoss-…
    Container Apps env, ppls-care-events topic). Redeploying overwrites the
    resources those parameters feed, but the *names* of the Container Apps
    environment / Event Grid topic are derived from deploymentName, so the
    new FQDNs will differ — update the endpoint parameters afterwards if the
    deployment rejects stale values, or simply let the next CD run reconcile.

.USAGE
    .\scripts\recreate-infra.ps1 -SubscriptionId <new-sub-id>
    .\scripts\recreate-infra.ps1 -SubscriptionId <new-sub-id> -ResourceGroup ppls-care-rg -ImageTag latest

.NOTES
    Azure for Students: verify the subscription is of type 'Azure for Students'
    (az account show --query subscriptionPolicies) before spending credits.
#>
param(
    [Parameter(Mandatory = $true)]
    [string] $SubscriptionId,
    [string] $ResourceGroup = "ppls-care-rg",
    [string] $Location = "eastasia",
    [string] $ImageTag = "latest",
    [string] $PgAdminPassword
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent

# --- 0. Guard against the OLD subscription ----------------------------------
az account set --subscription $SubscriptionId
if ($LASTEXITCODE -ne 0) { Write-Error "az account set failed — run 'az login' first."; exit 1 }

$acct = az account show -o json | ConvertFrom-Json
Write-Host "Subscription: $($acct.name) ($($acct.id))" -ForegroundColor Cyan
if ($acct.id -eq "50f54182-a965-42bf-babf-b74e2126c21a") {
    Write-Error "This is the OLD subscription — wipe it first (wipe-account.ps1), then use the new subscription id."
    exit 1
}

# --- 1. Resource group -------------------------------------------------------
Write-Host "`nCreating resource group $ResourceGroup in $Location ..." -ForegroundColor Cyan
az group create -n $ResourceGroup -l $Location -o none
if ($LASTEXITCODE -ne 0) { Write-Error "az group create failed"; exit 1 }

# --- 2. Deploy main.bicep ----------------------------------------------------
if (-not $PgAdminPassword) {
    $secure = Read-Host "PostgreSQL admin password (pgAdminPassword)" -AsSecureString
    $PgAdminPassword = [Runtime.InteropServices.Marshal]::PtrToStringAuto(
        [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure))
}

$paramFile = Join-Path $RepoRoot "infra\params\cd.parameters.json"
if (-not (Test-Path $paramFile)) { Write-Error "Missing $paramFile"; exit 1 }

Write-Host "`nDeploying infra/main.bicep (this takes 10-20 minutes)..." -ForegroundColor Cyan
az deployment group create `
    --resource-group $ResourceGroup `
    --template-file (Join-Path $RepoRoot "infra\main.bicep") `
    --parameters "@$paramFile" `
    --parameters "pgAdminPassword=$PgAdminPassword" `
    --parameters "imageTag=$ImageTag" `
    --output json | Out-File (Join-Path $RepoRoot "infra\deploy\recreate-outputs.json")
if ($LASTEXITCODE -ne 0) { Write-Error "Deployment failed — see output above."; exit 1 }

# --- 3. Show outputs to re-point GitHub at -----------------------------------
Write-Host "`nDeployment complete. Outputs saved to infra\deploy\recreate-outputs.json" -ForegroundColor Green
az deployment group show -g $ResourceGroup -n main --query properties.outputs --output json |
    ConvertFrom-Json |
    ForEach-Object {
        $_.PSObject.Properties | ForEach-Object {
            Write-Host ("  {0,-38} = {1}" -f $_.Name, $_.Value.value)
        }
    }

Write-Host @"

Next steps (see MIGRATION-RUNBOOK.md):
  1. Update GitHub repo VARIABLES: AZURE_SUBSCRIPTION_ID, AZURE_TENANT_ID,
     AZURE_CLIENT_ID (re-create the OIDC federated app), RESOURCE_GROUP.
  2. Update GitHub repo SECRETS: PG_ADMIN_PASSWORD, EVENTGRID_TOPIC_KEY,
     BLOB_CONNECTION_STRING, ADMISSIONS/BILLING/ENGAGEMENT_DATABASE_URL.
  3. Re-apply DB schema + seed:  .\scripts\reseed-db.ps1
  4. Update deploy-state.json with the new FQDNs.
"@ -ForegroundColor Yellow