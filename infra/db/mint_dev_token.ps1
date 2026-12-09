<#
.SYNOPSIS
    Mints an unsigned dev JWT for the PPLS-CARE dev auth flow (no Entra tenant).

.DESCRIPTION
    The services verify dev tokens with verify_signature=False and only check
    aud == 'ppls-care' and exp (signature is delegated to the gateway upstream).
    This script emits a token with the given role plus optional parent claims:
      * guardian_ref_id -> required by POST /v1/engagement/feedback
      * student_level   -> required by GET  /v1/engagement/announcements (parent scoping)
    The signature segment is a well-formed 43-char base64url placeholder (32
    bytes, the HS256 digest size) and is never verified. PyJWT >= 2.15 rejects
    malformed segments (e.g. the old 'devsig') with "Invalid crypto padding"
    even when verify_signature=False, so the placeholder must stay well-formed.
    exp defaults to +8h so a minted token stays valid through a test session.

    The frontend's built-in DevSignIn / role switcher (mintDevToken) only carries
    oid + roles, which is enough for role-gated screens and the parent Ledger
    (oid owner check) but NOT for parent Feedback / Announcements. Use this
    script (or set VITE_DEV_AUTH_TOKEN) when you need the extra parent claims.

.PARAMETER Role
    One of: principal, admin_finance, teacher, enrolled_parent, prospective_parent.

.PARAMETER Oid
    The 'oid' claim (user id). Defaults to 'dev-user' — the entra_user_id of
    seeded guardian G1 (Maria Santos), so the default parent token owns Sofia's
    ledger out of the box.

.PARAMETER GuardianRefId
    Optional guardian_ref_id claim (UUID string). For the seeded "dev parent"
    use 00000000-0000-4000-8000-000000000001 (G1).

.PARAMETER StudentLevel
    Optional student_level claim. Must EXACTLY equal an announcement
    target_audience (e.g. 'Kinder 1'). For G1/Sofia use 'Kinder 1'.

.PARAMETER Hours
    Token validity window in hours (default 8).

.EXAMPLE
    .\mint_dev_token.ps1 -Role principal
.EXAMPLE
    .\mint_dev_token.ps1 -Role enrolled_parent `
        -GuardianRefId 00000000-0000-4000-8000-000000000001 -StudentLevel 'Kinder 1'
#>
param(
    [string]$Role = 'enrolled_parent',
    [string]$Oid = 'dev-user',
    [string]$GuardianRefId,
    [string]$StudentLevel,
    [int]$Hours = 8
)

$ErrorActionPreference = 'Stop'

function B64U([string]$s) {
    [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($s)).
        Replace('+', '-').Replace('/', '_').TrimEnd('=')
}

$header  = B64U '{"alg":"HS256","typ":"JWT"}'
$exp     = [DateTimeOffset]::UtcNow.AddHours($Hours).ToUnixTimeSeconds()
$payload = '{"oid":"' + $Oid + '","roles":["' + $Role + '"],"name":"Dev ' + $Role + '","aud":"ppls-care","exp":' + $exp
if ($GuardianRefId) { $payload += ',"guardian_ref_id":"' + $GuardianRefId + '"' }
if ($StudentLevel)  { $payload += ',"student_level":"'  + $StudentLevel  + '"' }
$payload += '}'

$token = $header + '.' + (B64U $payload) + '.' + ('A' * 43)
Write-Output $token