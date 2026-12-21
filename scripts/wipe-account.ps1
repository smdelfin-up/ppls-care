<#
.SYNOPSIS
    Phase 1 — WIPE the old Azure account (subscription 50f54182-…c21a).

.DESCRIPTION
    Lists every resource group in the current subscription, shows the resource
    count in each, and deletes them all (with --force, or interactively).
    Deletion is asynchronous: run again after a few minutes to confirm the
    list is empty.

    Also deletes the auto-created Static Web App RG (purple-cliff-…) if it
    still exists — SWA resource groups are not always removed with their
    parent RG.

.USAGE
    .\scripts\wipe-account.ps1              # dry run: list only
    .\scripts\wipe-account.ps1 -Force       # delete everything
    .\scripts\wipe-account.ps1 -SubscriptionId <old-sub-id> -Force

.NOTES
    Run this BEFORE signing out of the old account. Deleting stops all
    future charges; anything metered before deletion still bills.
#>
param(
    [string] $SubscriptionId = "50f54182-a965-42bf-babf-b74e2126c21a",
    [switch] $Force
)

$ErrorActionPreference = "Stop"

az account set --subscription $SubscriptionId
if ($LASTEXITCODE -ne 0) { Write-Error "az account set failed — run 'az login' first."; exit 1 }

$subName = az account show --query name -o tsv
Write-Host "Subscription: $subName ($SubscriptionId)" -ForegroundColor Cyan

$rgs = az group list --query "[].name" -o json | ConvertFrom-Json
if (-not $rgs) { $rgs = @() }

if ($rgs.Count -eq 0) {
    Write-Host "No resource groups found — subscription is already clean." -ForegroundColor Green
    exit 0
}

Write-Host "`nResource groups ($($rgs.Count)):" -ForegroundColor Cyan
foreach ($rg in $rgs) {
    # No @() wrapper: PowerShell 5.1's az.exe cmd shim returns ONE pre-parsed
    # object per line, and @() would collapse the pipeline to a single element.
    $resources = az resource list -g $rg -o json | ConvertFrom-Json
    if (-not $resources) { $resources = @() }
    Write-Host ("  {0,-40} {1} resources" -f $rg, @($resources).Count)
    foreach ($res in ($resources | Group-Object type | Sort-Object Count -Descending | Select-Object -First 5)) {
        Write-Host ("      {0,3} x {1}" -f $res.Count, $res.Name)
    }
}

if (-not $Force) {
    Write-Host "`nDry run only. Re-run with -Force to delete all of the above." -ForegroundColor Yellow
    exit 0
}

$answer = Read-Host "Type 'delete' to permanently remove ALL resource groups and their resources"
if ($answer -ne "delete") { Write-Host "Aborted."; exit 1 }

foreach ($rg in $rgs) {
    Write-Host "Deleting $rg ..." -ForegroundColor Yellow
    az group delete -n $rg --yes --no-wait
    if ($LASTEXITCODE -ne 0) { Write-Error "Failed to delete $rg" }
}

Write-Host "`nDeletions queued. Wait ~5 minutes, then re-run this script to verify." -ForegroundColor Green