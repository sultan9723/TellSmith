# Paced, finalized transcript replay. Does not lock scope or submit a build.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$SessionId,
    [int]$IntervalSeconds = 20,
    [string]$ApiBaseUrl = 'http://127.0.0.1:8001/api/v1',
    [string]$Origin = 'http://localhost:3000'
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if ($IntervalSeconds -lt 0) { throw 'IntervalSeconds must be zero or greater.' }
$parsedId = [guid]::Empty
if (-not [guid]::TryParse($SessionId.Trim(), [ref]$parsedId)) { throw 'SessionId must be a live-session UUID.' }
$SessionId = $parsedId.ToString()
$events = @(Get-Content -LiteralPath (Join-Path $PSScriptRoot 'live-scope-replay.json') -Raw | ConvertFrom-Json)
$web = New-Object Microsoft.PowerShell.Commands.WebRequestSession
$headers = @{ Origin = $Origin }
$login = $null
$start = [DateTime]::UtcNow
try {
    $email = Read-Host 'TellSmith email (the bound engineer account)'
    $securePassword = Read-Host 'TellSmith password' -AsSecureString
    $passwordPtr = [IntPtr]::Zero
    $password = $null
    $loginBody = $null
    try {
        $passwordPtr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($securePassword)
        $password = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($passwordPtr)
        $loginBody = @{ email = $email; password = $password } | ConvertTo-Json -Compress
        $login = Invoke-RestMethod -Uri "$ApiBaseUrl/auth/login" -Method Post -WebSession $web -Headers $headers -ContentType 'application/json' -Body $loginBody -TimeoutSec 30
    } finally {
        if ($passwordPtr -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($passwordPtr) }
        $password = $null
        $loginBody = $null
        Remove-Variable password, loginBody -ErrorAction SilentlyContinue
        $securePassword.Dispose()
        Remove-Variable securePassword -ErrorAction SilentlyContinue
    }
    $headers['X-CSRF-Token'] = $login.csrf_token
    $meeting = Invoke-RestMethod -Uri "$ApiBaseUrl/live-sessions/$SessionId" -WebSession $web -Headers @{ Origin = $Origin } -TimeoutSec 30
    if ($meeting.engineer_user_id -ne $login.user.id -or -not $meeting.engineer_external_participant_id) {
        throw 'Bind this account to the meeting engineer participant ID in the browser before replaying.'
    }
    $clientId = 'replay-client-01'
    $engineerId = [string]$meeting.engineer_external_participant_id
    if ($clientId -eq $engineerId) { throw 'Engineer and client participant IDs must differ.' }
    $existing = @(Invoke-RestMethod -Uri "$ApiBaseUrl/live-sessions/$SessionId/transcript-lines" -WebSession $web -Headers @{ Origin = $Origin } -TimeoutSec 30)
    foreach ($event in $events) {
        $speaker = if ($event.speaker -eq 'engineer') { $engineerId } else { $clientId }
        $match = @($existing | Where-Object { $_.line_id -eq $event.line_id })
        if ($match.Count -gt 0 -and ($match[0].text -cne $event.text -or $match[0].speaker_external_participant_id -cne $speaker)) {
            throw "Existing line $($event.line_id) differs; refusing to overwrite immutable evidence."
        }
    }
    for ($index = 0; $index -lt $events.Count; $index++) {
        $event = $events[$index]
        $speaker = if ($event.speaker -eq 'engineer') { $engineerId } else { $clientId }
        if (@($existing | Where-Object { $_.line_id -eq $event.line_id }).Count -gt 0) {
            Write-Host "Already present: $($event.line_id)"
        } else {
            $occurred = $start.AddSeconds($index * $IntervalSeconds).ToString('o')
            $payload = @{ line_id = $event.line_id; speaker_external_participant_id = $speaker; occurred_at = $occurred; text = [string]$event.text; source = 'synthetic-paced-scope-replay' } | ConvertTo-Json -Compress
            $null = Invoke-RestMethod -Uri "$ApiBaseUrl/live-sessions/$SessionId/transcript-lines" -Method Post -WebSession $web -Headers $headers -ContentType 'application/json' -Body $payload -TimeoutSec 30
            Write-Host "Submitted $($event.line_id) at $occurred (final text only; revisions were resolved before submission)."
        }
        if ($index -lt ($events.Count - 1) -and $IntervalSeconds -gt 0) { Start-Sleep -Seconds $IntervalSeconds }
    }
    Write-Host 'Paced replay complete. Automatic extraction and the browser panel remain responsible for materialization and display.'
} finally {
    if ($null -ne $login) { try { $null = Invoke-RestMethod -Uri "$ApiBaseUrl/auth/logout" -Method Post -WebSession $web -Headers $headers -TimeoutSec 10 } catch { Write-Warning 'Replay logout could not be confirmed.' } }
    $headers.Clear(); $login = $null; $web = $null
}
