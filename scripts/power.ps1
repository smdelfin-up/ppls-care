<#
.SYNOPSIS
    Power management for the PPLS-CARE Azure stack (East Asia).

.DESCRIPTION
    Starts or stops the resources that incur compute charges when idle:
      - ppls-care-pg (PostgreSQL Flexible Server, Standard_B1ms)  -> stop/start
      - ppls-admissions / ppls-billing / ppls-engagement (Container Apps) -> scale replicas to 0

    Everything else in ppls-care-rg is consumption-based or free and has NO
    stop/start concept (they cost $0 when idle):
      - ppls-care-apim        (APIM Consumption)      - pay per call
      - ppls-care-invoice-due (Functions Y1/Dynamic)  - pay per execution
      - ppls-care-web         (Static Web Free)      - $0
      - ppls-care-cae         (Container Apps Env, Consumption workload profile) - no base fee
      - storage accounts, Key Vault, Event Grid, Log Analytics, VNet/NSG - pay per use/storage

    NOTE: Even fully powered off, you still pay a small floor (~$9-10/mo):
      - PostgreSQL storage + backup (~$6.32/mo, continues while stopped)
      - Blob storage (~$2.40/mo at ~100 GB)
      - Log Analytics retention of previously ingested data ($0.18/GB-mo)

.PARAMETER Action
    Start  - start PostgreSQL and wait until Ready (container apps scale up on traffic)
    Stop   - stop PostgreSQL and force container apps to 0 replicas
    Status - show current power state of everything

.EXAMPLE
    .\power.ps1 -Action Stop
    .\power.ps1 -Action Start
    .\power.ps1 -Action Status
    .\power.ps1 -Action Start -WarmReplicas 1   # keep 1 warm replica per app after start

.NOTES
    - A stopped PostgreSQL Flexible Server is AUTOMATICALLY RESTARTED by Azure
      after 7 days (Microsoft policy). Re-run -Action Stop weekly if you leave
      it off longer.
    - Requires: Azure CLI logged in (az login) with Contributor on the RG.
#>

[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('Start', 'Stop', 'Status')]
    [string]$Action,

    [string]$ResourceGroup = 'ppls-care-rg',

    # Only used with -Action Start: min replicas to keep per container app (0 = pure scale-to-zero)
    [ValidateRange(0, 10)]
    [int]$WarmReplicas = 0
)

$ErrorActionPreference = 'Stop'

# --- Resource inventory (verified 2026-12-14) --------------------------------
$PgServer      = 'ppls-care-pg'
$ContainerApps = @('ppls-admissions', 'ppls-billing', 'ppls-engagement')

function Invoke-Az {
    # Runs an az command via `cmd /c`, returning ONLY stdout.
    # WHY cmd /c: in some environments the Azure CLI prints a one-time
    # "Welcome to the cool new Azure CLI!" banner to STDOUT on its first
    # invocation of the day, which can pollute -- or even swallow -- the
    # captured value when invoked directly from PowerShell. Routing the call
    # through `cmd /c` (with stderr sent to NUL) sidesteps that quirk and
    # yields clean, single-line output every time.
    param([string[]]$AzArgs)
    $quoted = $AzArgs | ForEach-Object {
        if ($_ -match '[\s"]') { '"' + ($_ -replace '"', '\"') + '"' } else { $_ }
    }
    $cmdLine = 'az ' + ($quoted -join ' ') + ' 2>nul'
    $out = & cmd /c $cmdLine
    $exit = $LASTEXITCODE
    if ($exit -ne 0) {
        throw "az $($AzArgs -join ' ') failed (exit $exit)."
    }
    return $out
}

function Get-AzQueryValue {
    # Runs an `az rest` GET and returns the first stdout line matching $Pattern.
    # WHY az rest: the extension/resource commands (az postgres / az containerapp)
    # intermittently print a one-time "Welcome to the cool new Azure CLI!" banner
    # to STDOUT that can pollute -- or even swallow -- the captured value. `az rest`
    # is a CORE command (like `az account`) and does not emit that banner. Pattern
    # matching plus a short retry makes this robust even if a stray notice appears.
    param(
        [string]$Url,
        [string]$Query,
        [string]$Pattern,
        [int]$MaxAttempts = 5
    )
    $out = $null
    for ($i = 1; $i -le $MaxAttempts; $i++) {
        $out = Invoke-Az -AzArgs @('rest', '--method', 'GET', '--url', $Url, '--query', $Query, '-o', 'tsv')
        $match = @($out | ForEach-Object { "$_".Trim() } | Where-Object { $_ -match $Pattern })
        if ($match.Count -ge 1) { return $match[0] }
        Start-Sleep -Milliseconds 750
    }
    throw "az rest query (pattern '$Pattern') found no match after $MaxAttempts attempts.`nLast output:`n$($out | Out-String)"
}

function Get-PgState {
    # Raw ARM response keeps state under properties.state (the high-level CLI
    # flattens it to top level, but az rest returns the untransformed body).
    $url = 'https://management.azure.com/subscriptions/' + $SubscriptionId +
           '/resourceGroups/' + $ResourceGroup +
           '/providers/Microsoft.DBforPostgreSQL/flexibleServers/' + $PgServer +
           '?api-version=2023-03-01-preview'
    return Get-AzQueryValue -Url $url -Query 'properties.state' `
        -Pattern '^(Ready|Stopped|Starting|Stopping|Disabled|Dropping|Paused|Provisioning|Update|Restarting)$'
}

function Get-AppScale {
    param([string]$App)
    $base = 'https://management.azure.com/subscriptions/' + $SubscriptionId +
            '/resourceGroups/' + $ResourceGroup +
            '/providers/Microsoft.App/containerApps/' + $App +
            '?api-version=2024-03-01'
    $min = Get-AzQueryValue -Url $base -Query 'properties.template.scale.minReplicas' -Pattern '^\d+$'
    $max = Get-AzQueryValue -Url $base -Query 'properties.template.scale.maxReplicas' -Pattern '^\d+$'
    return "min=$min max=$max"
}

# --- Preflight: CLI + login ---------------------------------------------------
if (-not (Get-Command az -ErrorAction SilentlyContinue)) {
    throw 'Azure CLI (az) not found on PATH. Install it and run: az login'
}
# Resolve the subscription ID (used to build the raw ARM URLs below). The
# retry guards against any transient CLI hiccup; `cmd /c` in Invoke-Az keeps
# the output clean.
$SubscriptionId = $null
for ($i = 1; $i -le 5; $i++) {
    $out = Invoke-Az -AzArgs @('account', 'show', '--query', 'id', '-o', 'tsv')
    $SubscriptionId = @($out | ForEach-Object { $_.Trim() } |
        Where-Object { $_ -match '^[0-9a-fA-F-]{36}$' } |
        Select-Object -First 1)
    if ($SubscriptionId) { break }
    Start-Sleep -Milliseconds 800
}
if (-not $SubscriptionId) {
    throw 'Could not determine the subscription ID. Are you logged in? Run: az login'
}

Write-Host "=== PPLS-CARE power control: $Action ===" -ForegroundColor Cyan
Write-Host "Resource group: $ResourceGroup`n"
switch ($Action) {

    'Stop' {
        # 1) PostgreSQL -------------------------------------------------------
        $state = Get-PgState
        if ($state -eq 'Ready') {
            Write-Host "[1/2] Stopping PostgreSQL '$PgServer' (saves ~`$20.88/mo compute)..." -ForegroundColor Yellow
            $null = Invoke-Az -AzArgs @('postgres', 'flexible-server', 'stop',
                '-n', $PgServer, '-g', $ResourceGroup, '--no-wait')
            Write-Host '      Stop requested. NOTE: storage+backup (~$6.32/mo) still bill while stopped.'
            Write-Host '      Azure auto-restarts a stopped server after 7 days.'
        }
        else {
            Write-Host "[1/2] PostgreSQL already '$state' - nothing to do."
        }

        # 2) Container Apps ---------------------------------------------------
        Write-Host "[2/2] Scaling container apps to 0 replicas..." -ForegroundColor Yellow
        foreach ($app in $ContainerApps) {
            $scale = Get-AppScale -App $app
            if ($scale -match 'min=0') {
                Write-Host "      $app : already scale-to-zero ($scale) - no action needed."
            }
            else {
                # NOTE: the installed containerapp extension (1.3.0b5) has no
                # `scale` subcommand; `update --min-replicas` is the equivalent.
                $null = Invoke-Az -AzArgs @('containerapp', 'update', '-n', $app,
                    '-g', $ResourceGroup, '--min-replicas', '0', '--no-wait')
                Write-Host "      $app : scaling min-replicas to 0 (was $scale)."
            }
        }

        Write-Host "`n=== STOP COMPLETE ===" -ForegroundColor Green
        Write-Host 'Consumption resources (APIM, Functions, Static Web) need no action - they cost $0 when idle.'
        Write-Host 'Remaining floor cost while off: ~$9-10/mo (PG storage/backup + blobs + log retention).'
    }

    'Start' {
        # 1) PostgreSQL -------------------------------------------------------
        $state = Get-PgState
        if ($state -ne 'Ready') {
            Write-Host "[1/2] Starting PostgreSQL '$PgServer'..." -ForegroundColor Yellow
            $null = Invoke-Az -AzArgs @('postgres', 'flexible-server', 'start',
                '-n', $PgServer, '-g', $ResourceGroup, '--no-wait')
            Write-Host '      Waiting for server to become Ready (typically 1-5 min)...' -NoNewline
            $timeout = (Get-Date).AddMinutes(10)
            do {
                Start-Sleep -Seconds 15
                $state = Get-PgState
                Write-Host '.' -NoNewline
                if ((Get-Date) -gt $timeout) {
                    throw 'PostgreSQL did not become Ready within 10 minutes. Check: az postgres flexible-server show -n ppls-care-pg -g ppls-care-rg'
                }
            } while ($state -ne 'Ready')
            Write-Host "`n      PostgreSQL is Ready."
        }
        else {
            Write-Host "[1/2] PostgreSQL already Ready - nothing to do."
        }

        # 2) Container Apps ---------------------------------------------------
        Write-Host "[2/2] Container apps..." -ForegroundColor Yellow
        foreach ($app in $ContainerApps) {
            # NOTE: the installed containerapp extension (1.3.0b5) has no
            # `scale` subcommand; `update --min-replicas` is the equivalent.
            $null = Invoke-Az -AzArgs @('containerapp', 'update', '-n', $app,
                '-g', $ResourceGroup, '--min-replicas', [string]$WarmReplicas, '--no-wait')
            if ($WarmReplicas -gt 0) {
                Write-Host "      $app : min-replicas set to $WarmReplicas (warm)."
            }
            else {
                Write-Host "      $app : scale-to-zero (apps wake automatically on first request)."
            }
        }

        Write-Host "`n=== START COMPLETE ===" -ForegroundColor Green
        Write-Host 'Stack is fully operational. Container apps cold-start on first request (~5-15s).'
    }

    'Status' {
        Write-Host '--- PostgreSQL ---'
        $pg = Get-PgState
        $color = if ($pg -eq 'Ready') { 'Green' } else { 'Yellow' }
        Write-Host "  $PgServer : $pg" -ForegroundColor $color

        Write-Host "`n--- Container Apps ---"
        foreach ($app in $ContainerApps) {
            Write-Host "  $app : $(Get-AppScale -App $app)"
        }

        Write-Host "`n--- Consumption resources (no power state; $0 when idle) ---"
        Write-Host '  ppls-care-apim        (APIM Consumption)'
        Write-Host '  ppls-care-invoice-due (Functions Y1/Dynamic)'
        Write-Host '  ppls-care-web         (Static Web Free)'
        Write-Host '  ppls-care-cae         (Container Apps Env - Consumption profile)'
        Write-Host '  pplscare / pplscareinvdue / pplscaresto3479 (Storage - pay per GB)'
        Write-Host '  pplscare (Key Vault), ppls-care-events (Event Grid), ppls-care-logs (Log Analytics)'
    }
}