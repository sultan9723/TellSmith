# Queue one bounded corrected-payload evidence recovery after local review.
# This helper never retries automatically and never prints credentials/tokens.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][guid]$BuildId,
    [Parameter(Mandatory = $false)][ValidateRange(1, 2147483647)][int]$ExpectedAttempt = 5,
    [ValidateNotNullOrEmpty()][string]$ApiBaseUrl = 'http://127.0.0.1:8001'
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$api = $ApiBaseUrl.TrimEnd('/')
if (-not $api.EndsWith('/api/v1')) { $api = "$api/api/v1" }
$web = New-Object Microsoft.PowerShell.Commands.WebRequestSession
$headers = @{ Origin = 'http://localhost:3000' }
$login = $null
try {
    $email = Read-Host 'TellSmith email (the bound engineer)'
    $securePassword = Read-Host 'TellSmith password' -AsSecureString
    $passwordPtr = [IntPtr]::Zero
    $password = $null
    $loginBody = $null
    try {
        $passwordPtr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($securePassword)
        $password = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($passwordPtr)
        $loginBody = @{ email = $email; password = $password } | ConvertTo-Json -Compress
        try {
            $login = Invoke-RestMethod -Uri "$api/auth/login" -Method Post -WebSession $web -Headers $headers -ContentType 'application/json' -Body $loginBody -TimeoutSec 30
        } catch {
            $response = $_.Exception.Response
            if ($null -ne $response) {
                $status = [int]$response.StatusCode
                $safeReason = 'The login request was rejected.'
                try {
                    $body = $_.ErrorDetails.Message
                    if ([string]::IsNullOrWhiteSpace($body)) {
                        $reader = New-Object System.IO.StreamReader($response.GetResponseStream())
                        $body = $reader.ReadToEnd(); $reader.Dispose()
                    }
                    $payload = $body | ConvertFrom-Json
                    if ($payload.detail -is [string] -and $payload.detail.Length -le 240) { $safeReason = $payload.detail }
                    elseif ($payload.message -is [string] -and $payload.message.Length -le 240) { $safeReason = $payload.message }
                } catch { }
                throw ("Login rejected (HTTP {0}): {1}" -f $status, $safeReason)
            }
            throw 'Login response was not received; check the local API URL.'
        }
    } finally {
        if ($passwordPtr -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($passwordPtr) }
        $password = $null; $loginBody = $null
        Remove-Variable password,loginBody -ErrorAction SilentlyContinue
        $securePassword.Dispose(); Remove-Variable securePassword -ErrorAction SilentlyContinue
    }
    $headers['X-CSRF-Token'] = $login.csrf_token
    $build = Invoke-RestMethod -Uri "$api/automation-builds/$BuildId" -WebSession $web -TimeoutSec 30
    if ($build.status -ne 'failed' -or $build.attempt -ne $ExpectedAttempt) {
        throw "Build is not the expected failed attempt ($ExpectedAttempt); no recovery was submitted."
    }
    $payload = @{ expected_attempt = $ExpectedAttempt } | ConvertTo-Json -Compress
    try {
        $result = Invoke-RestMethod -Uri "$api/automation-builds/$BuildId/evidence-recovery" -Method Post -WebSession $web -Headers $headers -ContentType 'application/json' -Body $payload -TimeoutSec 30
    } catch {
        $response = $_.Exception.Response
        if ($null -ne $response) {
            $status = [int]$response.StatusCode; $safeReason = 'The recovery request was rejected.'
            try {
                $body = $_.ErrorDetails.Message
                if ([string]::IsNullOrWhiteSpace($body)) {
                    $reader = New-Object System.IO.StreamReader($response.GetResponseStream())
                    $body = $reader.ReadToEnd(); $reader.Dispose()
                }
                $errorPayload = $body | ConvertFrom-Json
                if ($errorPayload.detail -is [string] -and $errorPayload.detail.Length -le 300) { $safeReason = $errorPayload.detail }
            } catch { }
            throw ("Evidence recovery rejected (HTTP {0}): {1}" -f $status, $safeReason)
        }
        throw 'Recovery response was not received; read the build before resending.'
    }
    Write-Host ("Build {0}: {1}. Evidence recovery queued for attempt {2}." -f $result.id, $result.status, $ExpectedAttempt)
} finally {
    if ($null -ne $login) {
        try { $null = Invoke-RestMethod -Uri "$api/auth/logout" -Method Post -WebSession $web -Headers $headers -TimeoutSec 10 } catch { }
    }
    $headers.Clear(); $login = $null; $web = $null
}
