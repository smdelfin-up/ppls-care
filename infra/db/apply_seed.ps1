<#
.SYNOPSIS
    Applies the PPLS-CARE schema DDL (001-005) and the demo seed (006) to the
    local Postgres container defined in docker/docker-compose.yml.

.DESCRIPTION
    Idempotent: the DDL files use CREATE ... IF NOT EXISTS and the seed uses
    deterministic UUIDs + ON CONFLICT DO NOTHING, so this script is safe to run
    repeatedly. Starts the postgres container (docker compose) if not running.

    004_roles.sql is intentionally NOT applied — it needs role password env vars
    and is optional for demo testing (see docs/db-roles.md).

    After seeding, see docs/seed_test_credentials.md for the per-role test
    matrix and prebuilt parent JWTs.

.EXAMPLE
    powershell -File infra/db/apply_seed.ps1
    powershell -File infra/db/apply_seed.ps1 -SeedOnly    # seed only, skip DDL
#>
param(
    [switch]$SeedOnly,
    [switch]$SkipComposeUp,
    [string]$Container = 'ppls-postgres',
    [string]$DbUser = 'ppls',
    [string]$DbName = 'ppls_care'
)

$ErrorActionPreference = 'Stop'
$OutputEncoding = [System.Text.Encoding]::UTF8
# $PSScriptRoot is <repo>/infra/db, so the repo root is two levels up.
$RepoRoot = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$ComposeFile = Join-Path $RepoRoot 'docker/docker-compose.yml'

function Invoke-PsqlFile {
    param([string]$Path)
    Write-Host "==> Applying $(Split-Path $Path -Leaf)"
    Get-Content -Raw -LiteralPath $Path |
        docker exec -i $Container psql -v ON_ERROR_STOP=1 -U $DbUser -d $DbName
    if ($LASTEXITCODE -ne 0) { throw "psql failed on '$Path' (exit code $LASTEXITCODE)" }
}

# --- 1. Ensure the postgres container is running -----------------------------
$running = docker ps --filter "name=^${Container}$" --format '{{.Names}}'
if (-not $running) {
    if ($SkipComposeUp) {
        throw "Container '$Container' is not running and -SkipComposeUp was passed."
    }
    Write-Host "==> Starting postgres container via docker compose"
    docker compose -f $ComposeFile up -d postgres
    if ($LASTEXITCODE -ne 0) { throw 'docker compose up failed' }
    Write-Host '==> Waiting for postgres to become ready'
    $ready = $false
    for ($i = 0; $i -lt 30; $i++) {
        docker exec $Container pg_isready -U $DbUser -d $DbName 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) { $ready = $true; break }
        Start-Sleep -Seconds 2
    }
    if (-not $ready) { throw 'postgres did not become ready within 60s' }
}
else {
    Write-Host "==> Container '$Container' is already running"
}

# --- 2. Schema DDL (idempotent) ---------------------------------------------
if (-not $SeedOnly) {
    foreach ($ddl in '001_admissions.sql', '002_billing.sql', '003_engagement.sql', '005_admissions_inquiry_nullable.sql', '007_guardian_home_address.sql', '008_student_photos.sql', '009_receipt_photo_upload.sql') {
        Invoke-PsqlFile (Join-Path $PSScriptRoot $ddl)
    }
    Write-Host '==> Skipped 004_roles.sql (optional; needs role passwords - see docs/db-roles.md)'
}

# --- 3. Demo seed (idempotent) ----------------------------------------------
Invoke-PsqlFile (Join-Path $PSScriptRoot '006_seed.sql')

# --- 4. Report row counts ----------------------------------------------------
Write-Host '==> Seeded row counts'
docker exec $Container psql -U $DbUser -d $DbName -c "SELECT
  (SELECT count(*) FROM admissions.guardians)        AS guardians,
  (SELECT count(*) FROM admissions.inquiry_leads)   AS leads,
  (SELECT count(*) FROM admissions.students)        AS students,
  (SELECT count(*) FROM admissions.student_docs)    AS student_docs,
  (SELECT count(*) FROM admissions.documents)       AS documents,
  (SELECT count(*) FROM billing.fee_schedules)      AS fee_schedules,
  (SELECT count(*) FROM billing.student_ledgers)    AS ledgers,
  (SELECT count(*) FROM billing.payments)           AS payments,
  (SELECT count(*) FROM billing.expenses)           AS expenses,
  (SELECT count(*) FROM engagement.announcements)   AS announcements,
  (SELECT count(*) FROM engagement.parent_feedback) AS feedback"
if ($LASTEXITCODE -ne 0) { throw 'count query failed' }

# --- 5. Consistency check: ledger balance = total_due - verified payments ---
# Scoped to the seeded ledgers (deterministic ids ...401/...402/...403) so this
# validates the seed itself. Pre-existing rows in a reused dev volume are out of
# scope here; use docs/seed_test_credentials.md's reset snippet for a pristine DB.
Write-Host '==> Ledger consistency check for seeded ledgers (expect 0 rows)'
docker exec $Container psql -U $DbUser -d $DbName -c "SELECT l.ledger_id, l.ledger_status,
       l.balance AS stored_balance,
       l.total_due - COALESCE(SUM(p.amount_paid) FILTER (WHERE p.verification_sts = 'Verified'), 0) AS expected_balance
FROM billing.student_ledgers l
LEFT JOIN billing.payments p ON p.ledger_id = l.ledger_id
WHERE l.ledger_id IN ('00000000-0000-4000-8000-000000000401',
                      '00000000-0000-4000-8000-000000000402',
                      '00000000-0000-4000-8000-000000000403')
GROUP BY l.ledger_id, l.ledger_status, l.balance, l.total_due
HAVING l.balance <> l.total_due - COALESCE(SUM(p.amount_paid) FILTER (WHERE p.verification_sts = 'Verified'), 0)"
if ($LASTEXITCODE -ne 0) { throw 'consistency check failed' }

Write-Host '==> Seed applied. See docs/seed_test_credentials.md for per-role test credentials.'