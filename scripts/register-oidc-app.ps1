<#
.SYNOPSIS
    Phase 3 — Re-create the GitHub OIDC federated app registration in the NEW
    tenant so .github/workflows/cd.yml can log in without secrets.

.DESCRIPTION
    Creates (or reuses) an Entra app registration named 'ppls-care-github-oidc',
    a federated identity credential scoped to the GitHub repo + 'refs/heads/main',
    and the Contributor role assignment on the resource group. Prints the three
    values to set as GitHub repo VARIABLES: AZURE_CLIENT_ID, AZURE_TENANT_ID,
    AZURE_SUBSCRIPTION_ID (plus RESOURCE_GROUP).

    Mirrors what the old account had (cd.yml uses vars.AZURE_CLIENT_ID /
    AZURE_TENANT_ID / AZURE_SUBSCRIPTION_ID with azure/login@v2 + id-token: write).

.USAGE
    .\scripts\register-oidc-app.ps1 -GitHubRepo "smdelfin-up/ppls-care"
    .\scripts\register-oidc-app.ps1 -GitHubRepo <owner/repo> -SubscriptionId <new-sub-id> -ResourceGroup ppls-care-rg

.NOTES
    Requires: az CLI logged into the NEW tenant with User Access Administrator
    (or Owner) + Application Administrator rights. Azure for Students accounts
    have Owner on their own subscription, so this works.
#>
param(
    [Parameter(Mandatory = $true)]
    [string] $GitHubRepo,          # e.g. "smdelfin-up/ppls-care"
    [string] $SubscriptionId,
    [string] $ResourceGroup = "ppls-care-rg",
    [string] $AppName = "ppls-care-github-oidc",
    [string] $Branch = "main"
)

$ErrorActionPreference = "Stop"

if ($SubscriptionId) { az account set --subscription $SubscriptionId }
if ($LASTEXITCODE -ne 0) { Write-Error "az account set failed — run 'az login' first."; exit 1 }

$subId  = az account show --query id -o tsv
$tenant = az account show --query tenantId -o tsv
Write-Host "Subscription: $subId" -ForegroundColor Cyan
Write-Host "Tenant:       $tenant" -ForegroundColor Cyan

# --- 1. App registration (reuse if it exists) --------------------------------
$app = az ad app list --display-name $AppName --query "[0].appId" -o tsv
if (-not $app) {
    Write-Host "Creating app registration '$AppName' ..." -ForegroundColor Cyan
    $app = az ad app create --display-name $AppName --query appId -o tsv
    if ($LASTEXITCODE -ne 0) { Write-Error "App creation failed"; exit 1 }
} else {
    Write-Host "Reusing existing app registration $app" -ForegroundColor Yellow
}

# --- 2. Service principal ----------------------------------------------------
$sp = az ad sp list --filter "appId eq '$app'" --query "[0].id" -o tsv
if (-not $sp) {
    $sp = az ad sp create --id $app --query id -o tsv
    if ($LASTEXITCODE -ne 0) { Write-Error "SP creation failed"; exit 1 }
}

# --- 3. Federated identity credential (GitHub OIDC) --------------------------
$subject = "repo:${GitHubRepo}:ref:refs/heads/$Branch"
Write-Host "Adding federated credential for subject '$subject' ..." -ForegroundColor Cyan
$fc = az ad app federated-credential create `
        --id $app `
        --parameters "{""name"":""github-$Branch"",""issuer"":""https://token.actions.githubusercontent.com"",""subject"":""$subject"",""audiences"":[""api://AzureADTokenExchange""]}" `
        --query name -o tsv 2>$null
# Non-fatal if it already exists — list to confirm.
$existing = az ad app federated-credential list --id $app --query "[].subject" -o tsv
if ($existing -notcontains $subject) {
    Write-Error "Federated credential not present. Create it manually (see runbook)."
    exit 1
}

# --- 4. Contributor role on the resource group -------------------------------
Write-Host "Granting Contributor on $ResourceGroup to the app ..." -ForegroundColor Cyan
az role assignment create `
    --assignee $app `
    --role Contributor `
    --scope "/subscriptions/$subId/resourceGroups/$ResourceGroup" -o none
if ($LASTEXITCODE -ne 0) { Write-Warning "Role assignment failed — assign manually if CD login fails." }

Write-Host @"

Done. Set these GitHub repo VARIABLES (Settings > Secrets and variables > Actions > Variables):
  AZURE_CLIENT_ID      = $app
  AZURE_TENANT_ID      = $tenant
  AZURE_SUBSCRIPTION_ID = $subId
  RESOURCE_GROUP       = $ResourceGroup
"@ -ForegroundColor Green