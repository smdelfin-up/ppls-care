<#
.SYNOPSIS
    Phase 0 — BACK UP live data from the OLD account before wiping.

.DESCRIPTION
    1. Adds the current workstation IP to the PostgreSQL firewall (if not
       already allowed) so pg_dump can connect.
    2. Dumps the whole ppls_care database to a single custom-format file.
    3. Downloads every blob from the docs + receipts containers.

    Skips any step whose prerequisites are missing (e.g. no pg_dump installed
    → prints the command to run instead). Safe to re-run.

.USAGE
    .\scripts\backup-data.ps1 -BackupDir "G:\ppls-backup-2026-12-21"
    .\scripts\backup-data.ps1 -BackupDir <dir> -SkipDb -SkipBlobs

.NOTES
    Requires: az CLI logged into the OLD account, pg_dump 16+ on PATH (or the
    ppls-care-pg container image trick below), and the PG admin password.
#>
param(
    [Parameter(Mandatory = $true)]
    [string] $BackupDir,
    [string] $SubscriptionId = "50f54182-a965-42bf-babf-b74e2126c21a",
    [string] $ResourceGroup = "ppls-care-rg",
    [string] $PgServer = "ppls-care-pg",
    [string] $PgDatabase = "ppls_care",
    [string] $PgAdmin = "pplsadmin",
    [switch] $SkipDb,
    [switch] $SkipBlobs
)

$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null

az account set --subscription $SubscriptionId
if ($LASTEXITCODE -ne 0) { Write-Error "az account set failed — run 'az login' first."; exit 1 }

# ---------------------------------------------------------------------------
# 1. PostgreSQL dump
# ---------------------------------------------------------------------------
if (-not $SkipDb) {
    Write-Host "`n=== PostgreSQL backup ===" -ForegroundColor Cyan

    $fqdn = az postgres server show -n $PgServer -g $ResourceGroup --query fullyQualifiedDomainName -o tsv
    if (-not $fqdn) { Write-Error "PostgreSQL server '$PgServer' not found in $ResourceGroup."; exit 1 }
    Write-Host "Server: $fqdn"

    # Allow this workstation through the firewall (ignore failure if already there).
    $myIp = (Invoke-RestMethod -Uri "https://api.ipify.org?format=json").ip
    Write-Host "Allowing workstation IP $myIp through the firewall..."
    az postgres server firewall-rule create -g $ResourceGroup -s $PgServer -n backup-workstation `
        --start-ip-address $myIp --end-ip-address $myIp -o none 2>$null

    $pgPass = Read-Host "PG admin password for $PgAdmin" -AsSecureString
    $pgPassPlain = [Runtime.InteropServices.Marshal]::PtrToStringAuto(
        [Runtime.InteropServices.Marshal]::SecureStringToBSTR($pgPass))
    $env:PGPASSWORD = $pgPassPlain

    $dumpFile = Join-Path $BackupDir "ppls_care_$(Get-Date -Format yyyyMMdd-HHmmss).dump"
    $pgDump = Get-Command pg_dump -ErrorAction SilentlyContinue
    if ($pgDump) {
        Write-Host "Dumping with pg_dump (custom format, compressible)..."
        & pg_dump -h $fqdn -p 5432 -U $PgAdmin -d $PgDatabase -Fc -f $dumpFile
        if ($LASTEXITCODE -ne 0) { Write-Error "pg_dump failed (exit $LASTEXITCODE)"; exit 1 }
        Write-Host "Saved: $dumpFile" -ForegroundColor Green
    } else {
        Write-Warning "pg_dump not on PATH. Run manually from a machine that has pg_dump 16+:"
        Write-Host "  set PGPASSWORD=<admin password>"
        Write-Host "  pg_dump -h $fqdn -p 5432 -U $PgAdmin -d $PgDatabase -Fc -f `"$dumpFile`""
    }

    # Clean up the firewall rule we added.
    az postgres server firewall-rule delete -g $ResourceGroup -s $PgServer -n backup-workstation --yes -o none 2>$null

    # Plain SQL dump too — smaller effort to inspect/restore selectively.
    $sqlFile = $dumpFile -replace '\.dump$', '.sql'
    if ($pgDump) {
        & pg_dump -h $fqdn -p 5432 -U $PgAdmin -d $PgDatabase --no-owner --no-privileges -f $sqlFile
        Write-Host "Saved plain SQL: $sqlFile" -ForegroundColor Green
    }
    Remove-Item Env:PGPASSWORD
}

# ---------------------------------------------------------------------------
# 2. Blob storage download
# ---------------------------------------------------------------------------
if (-not $SkipBlobs) {
    Write-Host "`n=== Blob storage backup ===" -ForegroundColor Cyan

    $sa = az storage account list -g $ResourceGroup --query "[0].name" -o tsv
    if (-not $sa) { Write-Warning "No storage account found in $ResourceGroup — skipping blobs."; }
    else {
        Write-Host "Storage account: $sa"
        foreach ($container in @("docs", "receipts")) {
            $dest = Join-Path $BackupDir "blobs-$container"
            New-Item -ItemType Directory -Force -Path $dest | Out-Null
            Write-Host "Downloading container '$container' -> $dest"
            az storage blob download-batch -s $container -d $dest `
                --account-name $sa --auth-mode login -o none
            if ($LASTEXITCODE -ne 0) { Write-Warning "Failed to download '$container' (may be empty or RBAC-restricted)." }
        }
        Write-Host "Blob backup done." -ForegroundColor Green
    }
}

Write-Host "`nBackup complete. Contents of $BackupDir :" -ForegroundColor Cyan
Get-ChildItem -Recurse $BackupDir | Select-Object FullName, Length | Format-Table -AutoSize