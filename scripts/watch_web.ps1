$ErrorActionPreference = 'Stop'

try {
    $health = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8502/_stcore/health' -TimeoutSec 5
    $healthy = $health.StatusCode -eq 200
} catch {}

if (-not $healthy) {
    $task = Get-ScheduledTask -TaskName 'Review Insights Web' -ErrorAction Stop
    if ($task.State -ne 'Running') {
        Start-ScheduledTask -TaskName 'Review Insights Web'
    }
    exit 0
}

try {
    $funnel = (& tailscale funnel status 2>$null) -join "`n"
    if ($funnel -notmatch 'Funnel on' -or $funnel -notmatch '127\.0\.0\.1:8502') {
        & tailscale funnel --bg 8502 | Out-Null
    }
} catch {}
