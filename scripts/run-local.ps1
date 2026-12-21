<#
.SYNOPSIS
    Starts the full PPLS-CARE stack on the local machine for tester access:
    Postgres (Docker) -> three FastAPI services (:8000/:8001/:8002) -> Vite
    frontend (:5173). Each service runs in its own PowerShell window so logs
    are visible and any service can be stopped independently.

.DESCRIPTION
    Prerequisites (checked, not installed):
      - Docker Desktop running, postgres container seeded via infra/db/apply_seed.ps1
      - Python venv with the three services' requirements.txt installed
      - frontend/node_modules present (npm install)

    Azure dependencies are stubbed with dummy env values (Event Grid endpoint,
    blob connection string) - services only touch them when publishing events
    or uploading blobs, which never happens in a plain local test session.
    Auth uses the frontend credential login (docs/seed_test_credentials.md);
    no Entra tenant is needed.

.PARAMETER Python
    Path to the Python executable for the services. Defaults to the workspace
    .venv one level above the repo root; override with -Python if needed.

.PARAMETER NoFrontend
    Start only the database + services (skip the Vite dev server).

.EXAMPLE
    .\scripts\run-local.ps1
    .\scripts\run-local.ps1 -NoFrontend
    .\scripts\run-local.ps1 -Python "C:\path\to\venv\Scripts\python.exe"
#>
param(
    [string]$Python = '',
    [switch]$NoFrontend
)

$ErrorActionPreference = 'Stop'

# $PSScriptRoot is <repo>/scripts, so the repo root is one level up.
$RepoRoot = Split-Path $PSScriptRoot -Parent
$WorkspaceRoot = Split-Path $RepoRoot -Parent

# --- Resolve the Python interpreter ------------------------------------------
if (-not $Python) {
    $candidate = Join-Path $WorkspaceRoot '.venv\Scripts\python.exe'
    if (Test-Path $candidate) { $Python = $candidate }
    else { $Python = 'python' }
}
Write-Host "==> Python: $Python"
& $Python --version

# --- 1. Ensure Postgres is up and seeded --------------------------------------
$pg = docker ps --filter 'name=^ppls-postgres$' --format '{{.Names}}'
if (-not $pg) {
    Write-Host '==> Postgres container not running - starting + seeding via apply_seed.ps1'
    powershell -ExecutionPolicy Bypass -File (Join-Path $RepoRoot 'infra\db\apply_seed.ps1')
    if ($LASTEXITCODE -ne 0) { throw 'apply_seed.ps1 failed' }
}
else {
    Write-Host "==> Postgres container '$pg' already running"
}

# --- 2. Shared service environment (dummy Azure values are intentional) -------
$sharedEnv = @{
    PYTHONPATH               = Join-Path $RepoRoot 'shared'
    DATABASE_URL             = 'postgresql+asyncpg://ppls:ppls_dev_password@localhost:5432/ppls_care'
    EVENTGRID_TOPIC_ENDPOINT = 'https://events.invalid'
    EVENTGRID_TOPIC_KEY      = 'fake-eventgrid-key'
    BLOB_CONNECTION_STRING   = 'DefaultEndpointsProtocol=https;AccountName=local;AccountKey=aW52YWxpZC1rZXk='
    JWT_AUDIENCE             = 'ppls-care'
    CORS_ORIGINS             = 'http://localhost:5173'
}

# --- 2b. Work around slow OpenSSL CA loading from the Google Drive repo -------
# The repo and .venv live on G:\ (Google Drive, files-on-demand). OpenSSL's
# load_verify_locations() takes ~55 s per call when the CA bundle sits on that
# drive (raw file reads are fast - it is an OpenSSL/Cloud-Minifilter quirk),
# which stalls every httpx.AsyncClient() construction at service startup.
# httpx honours SSL_CERT_FILE (trust_env=True), so stage a copy of certifi's
# bundle on the local disk and point SSL_CERT_FILE at it.
$cacertLocal = Join-Path $env:LOCALAPPDATA 'ppls-care\cacert.pem'
try {
    $certifiPath = (& $Python -c "import certifi; print(certifi.where())" 2>$null | Select-Object -Last 1)
    if ($certifiPath -and (Test-Path $certifiPath)) {
        $cacertDir = Split-Path $cacertLocal -Parent
        if (-not (Test-Path $cacertDir)) { New-Item -ItemType Directory -Path $cacertDir -Force | Out-Null }
        Copy-Item $certifiPath $cacertLocal -Force
        $sharedEnv['SSL_CERT_FILE'] = $cacertLocal
        Write-Host "==> Staged local CA bundle for httpx: $cacertLocal"
    }
    else {
        Write-Host 'WARN: certifi not found in the venv; services may start very slowly (G: drive CA quirk)'
    }
}
catch {
    Write-Host "WARN: could not stage local CA bundle ($($_.Exception.Message)); services may start slowly"
}

# --- 3. Launch each service in its own window ----------------------------------
$services = @(
    @{ Name = 'admissions'; Port = 8000 },
    @{ Name = 'billing';    Port = 8001 },
    @{ Name = 'engagement'; Port = 8002 }
)

# Apply the shared env to THIS session - Start-Process children inherit it.
# (Direct child processes avoid the nested powershell -Command quoting pitfalls
# with the space-containing repo path.)
foreach ($key in $sharedEnv.Keys) { Set-Item -Path "Env:$key" -Value $sharedEnv[$key] }

$logDir = Join-Path $RepoRoot 'logs'
if (-not (Test-Path $logDir)) { New-Item -ItemType Directory -Path $logDir | Out-Null }

foreach ($svc in $services) {
    $svcDir = Join-Path $RepoRoot "services\$($svc.Name)-svc"
    $logFile = Join-Path $logDir "$($svc.Name)-svc.log"
    $errFile = Join-Path $logDir "$($svc.Name)-svc.err.log"

    # Skip if the port is already serving (idempotent re-runs).
    $already = Get-NetTCPConnection -State Listen -LocalPort $svc.Port -ErrorAction SilentlyContinue
    if ($already) {
        Write-Host "==> $($svc.Name)-svc already listening on :$($svc.Port) - skipping"
        continue
    }

    Write-Host "==> Starting $($svc.Name)-svc on :$($svc.Port) (log: $logFile)"
    Start-Process -FilePath $Python `
        -ArgumentList @('-m', 'uvicorn', 'main:app', '--host', '127.0.0.1', '--port', [string]$svc.Port) `
        -WorkingDirectory $svcDir `
        -RedirectStandardOutput $logFile `
        -RedirectStandardError $errFile `
        -WindowStyle Hidden
}

# --- 4. Wait for health checks --------------------------------------------------
Write-Host '==> Waiting for services to become healthy'
$deadline = (Get-Date).AddSeconds(60)
$pending = @($services)
while ($pending -and (Get-Date) -lt $deadline) {
    Start-Sleep -Seconds 2
    $pending = @($pending | Where-Object {
        try {
            (Invoke-WebRequest -UseBasicParsing -TimeoutSec 3 "http://127.0.0.1:$($_.Port)/healthz").StatusCode -eq 200
        }
        catch { $false }
    })
}
if ($pending) { throw "Services did not become healthy: $($pending.Name -join ', ') - check logs\*.log" }
Write-Host '==> All three services healthy'

# --- 5. Frontend ------------------------------------------------------------------
if (-not $NoFrontend) {
    $frontendDir = Join-Path $RepoRoot 'frontend'
    if (-not (Test-Path (Join-Path $frontendDir 'node_modules'))) {
        Write-Host '==> Installing frontend dependencies (npm install)'
        Push-Location $frontendDir; npm install; Pop-Location
        if ($LASTEXITCODE -ne 0) { throw 'npm install failed' }
    }
    $feListening = Get-NetTCPConnection -State Listen -LocalPort 5173 -ErrorAction SilentlyContinue
    if ($feListening) {
        Write-Host '==> Frontend already listening on :5173 - skipping'
    }
    else {
        Write-Host '==> Starting Vite dev server on http://localhost:5173'
        Start-Process -FilePath 'cmd.exe' `
            -ArgumentList @('/c', 'npm run dev') `
            -WorkingDirectory $frontendDir `
            -RedirectStandardOutput (Join-Path $logDir 'frontend.log') `
            -RedirectStandardError (Join-Path $logDir 'frontend.err.log') `
            -WindowStyle Hidden
    }
}

Write-Host ''
Write-Host 'PPLS-CARE local stack is up:'
Write-Host '  Frontend (testers):  http://localhost:5173   (staff/parent app at /app)'
Write-Host '  admissions-svc:     http://127.0.0.1:8000/healthz'
Write-Host '  billing-svc:        http://127.0.0.1:8001/healthz'
Write-Host '  engagement-svc:     http://127.0.0.1:8002/healthz'
Write-Host '  Sign in with ID + password PPLS2026 (principal / finance / teacher / parent / parent2 / parent3 / applicant)'
Write-Host '  Logs: logs\*.log (+ *.err.log)   Stop: Stop-Process on the python/node PIDs listening on :8000-:8002/:5173'