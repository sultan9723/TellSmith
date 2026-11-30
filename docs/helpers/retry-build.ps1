# Explicit authenticated retry submission. Running this queues one worker attempt.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][guid]$BuildId,
    [Parameter(Mandatory = $true)][ValidateRange(1, 2147483647)][int]$ExpectedAttempt,
    [ValidateNotNullOrEmpty()][string]$ApiBaseUrl = 'http://127.0.0.1:8001/api/v1'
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
                        $body = $reader.ReadToEnd()
                        $reader.Dispose()
                    }
                    $payload = $body | ConvertFrom-Json
                    if ($payload.detail -is [string] -and $payload.detail.Length -le 240) { $safeReason = $payload.detail }
                    elseif ($payload.message -is [string] -and $payload.message.Length -le 240) { $safeReason = $payload.message }
                } catch { }
                throw ("TellSmith login rejected (HTTP {0}): {1} Check credentials locally; do not paste them into chat." -f $status, $safeReason)
            }
            throw 'TellSmith login response was not received. Check the local API URL; do not paste credentials into chat.'
        }
    } finally {
        if ($passwordPtr -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($passwordPtr) }
        $password = $null
        $loginBody = $null
        Remove-Variable password,loginBody -ErrorAction SilentlyContinue
        $securePassword.Dispose()
        Remove-Variable securePassword -ErrorAction SilentlyContinue
    }
    $headers['X-CSRF-Token'] = $login.csrf_token
    $build = Invoke-RestMethod -Uri "$api/automation-builds/$BuildId" -WebSession $web -TimeoutSec 30
    if ($build.status -ne 'failed' -or $build.attempt -ne $ExpectedAttempt) {
        throw 'Build is no longer the expected failed attempt. No retry was submitted.'
    }
    $payload = @{ expected_attempt = $ExpectedAttempt } | ConvertTo-Json -Compress
    try {
        $result = Invoke-RestMethod -Uri "$api/automation-builds/$BuildId/retry" -Method Post -WebSession $web -Headers $headers -ContentType 'application/json' -Body $payload -TimeoutSec 30
    } catch {
        $response = $_.Exception.Response
        if ($null -ne $response) {
            $safeCode = "http_$([int]$response.StatusCode)"
            $safeMessage = 'The retry request was rejected.'
            try {
                $body = $_.ErrorDetails.Message
                if ([string]::IsNullOrWhiteSpace($body)) {
                    $reader = New-Object System.IO.StreamReader($response.GetResponseStream())
                    $body = $reader.ReadToEnd()
                    $reader.Dispose()
                }
                $payload = $body | ConvertFrom-Json
                if ($payload.code -is [string] -and $payload.code.Length -le 80) { $safeCode = $payload.code }
                if ($payload.detail -is [string] -and $payload.detail.Length -le 300) { $safeMessage = $payload.detail }
                elseif ($payload.message -is [string] -and $payload.message.Length -le 300) { $safeMessage = $payload.message }
            } catch {
                # Keep the helper safe if a non-JSON/proxy response is returned.
            }
            throw ("Retry rejected (HTTP {0}, code={1}): {2} Check the current build state; do not resend automatically." -f [int]$response.StatusCode, $safeCode, $safeMessage)
        }
        throw 'Retry response was not received. Read the build status before trying again; this helper never automatically resends.'
    }
    Write-Host ("Build {0}: {1}. One retry requested for failed attempt {2}." -f $result.id, $result.status, $ExpectedAttempt)
    Write-Host 'The durable worker must reconcile the existing workflow before dispatch. Follow progress in the current workspace.'
} finally {
    if ($null -ne $login) {
        try { $null = Invoke-RestMethod -Uri "$api/auth/logout" -Method Post -WebSession $web -Headers $headers -TimeoutSec 10 }
        catch { Write-Warning 'Helper logout could not be confirmed; its separate session will expire normally.' }
    }
    $headers.Clear()
    $login = $null
    $web = $null
}
