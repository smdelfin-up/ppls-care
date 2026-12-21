<#
.SYNOPSIS
    Phase 4 — Apply schema DDL + demo seed to the NEW Azure PostgreSQL server.

.DESCRIPTION
    Azure Flexible Server has no docker container, so this is the cloud
    counterpart of infra/db/apply_seed.ps1 (which targets the local container).
    It applies, in order:
      001_admissions.sql, 002_billing.sql, 003_engagement.sql,
      005_admissions_inquiry_nullable.sql, 007_guardian_home_address.sql,
      008_student_photos.sql, 009_receipt_photo_upload.sql,
      004_roles.sql (needs role passwords), 006_seed.sql
    then prints row counts.

    The DDL is idempotent (CREATE ... IF NOT EXISTS) and the seed uses
    deterministic UUIDs + ON CONFLICT DO NOTHING, so re-running is safe.

    Requires psql 16+ on PATH. If you restored a pg_dump backup instead, skip
    this script and restore the dump (see MIGRATION-RUNBOOK.md step 5b).

.USAGE
    .\scripts\reseed-db.ps1 -ServerFqdn ppls-care-pg.postgres.database.azure.com
    .\scripts\reseed-db.ps1 -ServerFqdn <fqdn> -AdminLogin pplsadmin -SkipRoles

.NOTES
    004_roles.sql expects env vars with the three service-role passwords
    (ADMISSIONS_ROLE_PASSWORD, BILLING_ROLE_PASSWORD, ENGAGEMENT_ROLE_PASSWORD);
    pass -RolePasswordsFromVault to read them from the new Key Vault, or
    -SkipRoles to defer role creation (the CD pipeline's DSN secrets still work
    because the services connect as the admin until roles exist).
#>
param(
    [Parameter(Mandatory = $true)]
    [string] $ServerFqdn,
    [string] $AdminLogin = "pplsadmin",
    [string] $Database = "ppls_care",
    [switch] $SkipRoles,
    [switch] $SeedOnly
)

$ErrorActionPreference = "Stop"
$OutputEncoding = [System.Text.Encoding]::UTF8
$RepoRoot = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$DbDir = Join-Path $RepoRoot "infra\db"

$psql = Get-Command psql -ErrorAction SilentlyContinue
if (-not $psql) { Write-Error "psql not found on PATH. Install PostgreSQL 16 client tools or run from a machine that has them."; exit 1 }

$pass = Read-Host "Password for $AdminLogin" -AsSecureString
$env:PGPASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringAuto(
    [Runtime.InteropServices.Marshal]::SecureStringToBSTR($pass))

function Invoke-PsqlFile {
    param([string]$Path)
    Write-Host "==> Applying $(Split-Path $Path -Leaf)"
    Get-Content -Raw -LiteralPath $Path |
        psql -h $ServerFqdn -p 5432 -U $AdminLogin -d $Database -v ON_ERROR_STOP=1
    if ($LASTEXITCODE -ne 0) { throw "psql failed on '$Path' (exit code $LASTEXITCODE)" }
}

# --- 1. Schema DDL (idempotent) ---------------------------------------------
if (-not $SeedOnly) {
    foreach ($ddl in '001_admissions.sql', '002_billing.sql', '003_engagement.sql',
                     '005_admissions_inquiry_nullable.sql', '007_guardian_home_address.sql',
                     '008_student_photos.sql', '009_receipt_photo_upload.sql') {
        Invoke-PsqlFile (Join-Path $DbDir $ddl)
    }
}

# --- 2. Service roles (optional) ---------------------------------------------
if (-not $SkipRoles -and -not $SeedOnly) {
    Write-Host "==> Applying 004_roles.sql (service LOGIN roles)"
    Get-Content -Raw -LiteralPath (Join-Path $DbDir '004_roles.sql') |
        psql -h $ServerFqdn -p 5432 -U $AdminLogin -d $Database -v ON_ERROR_STOP=1
    if ($LASTEXITCODE -ne 0) { Write-Warning "004_roles.sql failed — set role passwords and re-run, or the services fall back to the admin login." }
}

# --- 3. Demo seed (idempotent) ------------------------------------------------
Invoke-PsqlFile (Join-Path $DbDir '006_seed.sql')

# --- 4. Report row counts ------------------------------------------------------
Write-Host "==> Seeded row counts"
psql -h $ServerFqdn -p 5432 -U $AdminLogin -d $Database -c "SELECT
  (SELECT count(*) FROM admissions.guardians)        AS guardians,
  (SELECT count(*) FROM admissions.inquiry_leads)   AS leads,
  (SELECT count(*) FROM admissions.students)        AS students,
  (SELECT count(*) FROM billing.fee_schedules)      AS fee_schedules,
  (SELECT count(*) FROM billing.student_ledgers)    AS ledgers,
  (SELECT count(*) FROM billing.payments)           AS payments,
  (SELECT count(*) FROM engagement.announcements)   AS announcements"
if ($LASTEXITCODE -ne 0) { throw 'count query failed' }

Remove-Item Env:PGPASSWORD
Write-Host "==> Done. Next: update the three *_DATABASE_URL GitHub secrets with the new role DSNs." -ForegroundColor Green