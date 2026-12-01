# Immediate synthetic transcript submission. Does not lock scope or submit builds.
[CmdletBinding()]
param(
    [string]$SessionId,
    [ValidateSet('base','priority')][string]$Scenario = 'base',
    [string]$ApiBaseUrl = 'http://127.0.0.1:8012/api/v1'
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$api = $ApiBaseUrl.TrimEnd('/')
if ($api -notmatch '/api/v1$') {
    $api = "$api/api/v1"
}
$origin = 'http://localhost:3000'
if (-not $SessionId) {
    $SessionId = Read-Host 'Paste the selected meeting Invitation link (or its session UUID)'
}
if ($SessionId -match '[?&]session=([0-9a-fA-F-]{36})(?:&|$)') { $SessionId = $Matches[1] }
$parsedId = [guid]::Empty
if (-not [guid]::TryParse($SessionId.Trim(), [ref]$parsedId)) {
    throw 'Use the UUID after ?session= in Invitation link, not the project URL.'
}
$SessionId = $parsedId.ToString()
$transcriptFile = if ($Scenario -eq 'priority') { 'priority-lead-demo-transcript.json' } else { 'lead-demo-transcript.json' }
$lines = Get-Content -LiteralPath (Join-Path $PSScriptRoot $transcriptFile) -Raw | ConvertFrom-Json
$web = New-Object Microsoft.PowerShell.Commands.WebRequestSession
$headers = @{ Origin = $origin }
$login = $null
try {
    $email = Read-Host 'TellSmith email (same account as the bound engineer in the browser)'
    $securePassword = Read-Host 'TellSmith password' -AsSecureString
    $passwordPtr = [IntPtr]::Zero
    $password = $null
    $loginBody = $null
    try {
        $passwordPtr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($securePassword)
        $password = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($passwordPtr)
        $loginBody = @{ email = $email; password = $password } | ConvertTo-Json -Compress
        try {
            $login = Invoke-RestMethod -Uri "$api/auth/login" -Method Post -WebSession $web -ContentType 'application/json' -Body $loginBody -TimeoutSec 30
        } catch { throw 'TellSmith login failed. Check the API and your credentials locally; do not paste them into chat.' }
    } finally {
        if ($passwordPtr -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($passwordPtr) }
        $password = $null
        $loginBody = $null
        Remove-Variable password,loginBody -ErrorAction SilentlyContinue
        $securePassword.Dispose()
        Remove-Variable securePassword -ErrorAction SilentlyContinue
    }
    $headers['X-CSRF-Token'] = $login.csrf_token
    $meeting = Invoke-RestMethod -Uri "$api/live-sessions/$SessionId" -WebSession $web -TimeoutSec 30
    if ($meeting.engineer_user_id -ne $login.user.id -or -not $meeting.engineer_external_participant_id) {
        throw 'In the browser, bind this account using External engineer participant ID, then rerun. This helper does not bind or lock.'
    }
    if ($meeting.status -in @('ended', 'failed')) { throw 'Select an open synthetic meeting.' }
    $engineerId = [string]$meeting.engineer_external_participant_id
    $clientId = if ($Scenario -eq 'priority') { 'client-lead-priority-demo' } else { 'client-lead-demo-v2' }
    if ($engineerId -eq $clientId) { throw 'The engineer and synthetic client participant IDs must be different.' }
    Write-Host "Target session: $SessionId"
    Write-Host "Project: $($meeting.project_id)"
    $existingResponse = Invoke-RestMethod -Uri "$api/live-sessions/$SessionId/transcript-lines" -WebSession $web -TimeoutSec 30
    $existing = @($existingResponse | Where-Object { $null -ne $_ })
    # Check every existing stable ID before writing any new lines.
    foreach ($line in $lines) {
        $speaker = if ($line.speaker -eq 'engineer') { $engineerId } else { $clientId }
        $matches = @($existing | Where-Object { $_.line_id -eq $line.line_id })
        if ($matches.Count -gt 0 -and ($matches[0].text -cne $line.text -or $matches[0].speaker_external_participant_id -cne $speaker)) {
            throw "Existing line $($line.line_id) differs. Stopping without overwriting or inventing a new ID."
        }
    }
    foreach ($line in $lines) {
        if (@($existing | Where-Object { $_.line_id -eq $line.line_id }).Count -gt 0) {
            Write-Host "Already present: $($line.line_id)"
            continue
        }
        $speaker = if ($line.speaker -eq 'engineer') { $engineerId } else { $clientId }
        $sourceId = if ($Scenario -eq 'priority') { 'synthetic-lead-priority-demo' } else { 'synthetic-lead-demo-v2' }
        $payload = @{
            line_id = $line.line_id
            speaker_external_participant_id = $speaker
            occurred_at = [DateTime]::UtcNow.ToString('o')
            text = $line.text
            source = $sourceId
        } | ConvertTo-Json -Compress
        $null = Invoke-RestMethod -Uri "$api/live-sessions/$SessionId/transcript-lines" -Method Post -WebSession $web -Headers $headers -ContentType 'application/json' -Body $payload -TimeoutSec 30
        Write-Host "Submitted: $($line.line_id)"
    }
    Write-Host 'Immediate synthetic submission complete. Automatic extraction uses the configured provider and durable worker.'
    Write-Host 'Return to Live scope. No scope items were manually created, locked, or built by this helper.'
} finally {
    if ($null -ne $login) {
        try {
            $null = Invoke-RestMethod -Uri "$api/auth/logout" -Method Post -WebSession $web -Headers $headers -TimeoutSec 10
        } catch { Write-Warning 'Helper logout could not be confirmed; its separate session will expire normally.' }
    }
    $headers.Clear()
    $login = $null
    $web = $null
}
