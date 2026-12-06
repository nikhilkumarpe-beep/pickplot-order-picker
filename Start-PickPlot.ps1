[CmdletBinding()]
param(
    [ValidateRange(1, 65535)]
    [int] $Port = 8000,
    [switch] $NoBrowser
)

$ErrorActionPreference = 'Stop'

function New-PickPlotSecret {
    $bytes = New-Object byte[] 32
    $random = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $random.GetBytes($bytes)
        return [System.BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant()
    } finally {
        $random.Dispose()
    }
}

Push-Location $PSScriptRoot
try {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        throw 'Install Docker Desktop, open it, then run this script again.'
    }

    try {
        docker info --format '{{.OSType}}' 2>$null | Out-Null
    } catch {
        throw 'Open Docker Desktop and wait until it is running, then try again.'
    }
    if ($LASTEXITCODE -ne 0) {
        throw 'Open Docker Desktop and wait until it is running, then try again.'
    }

    docker compose version | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw 'Docker Compose is unavailable. Update Docker Desktop and try again.'
    }

    if (-not (Test-Path -LiteralPath '.env')) {
        $settings = @(
            "POSTGRES_PASSWORD=$(New-PickPlotSecret)"
            "JWT_SECRET=$(New-PickPlotSecret)"
        )
        [System.IO.File]::WriteAllLines((Join-Path $PSScriptRoot '.env'), $settings)
    }

    $env:PICKPLOT_PORT = $Port.ToString()
    $site = "http://127.0.0.1:$Port/"
    Write-Host "Starting PickPlot at $site. The first build can take a few minutes."
    docker compose up --build -d
    if ($LASTEXITCODE -ne 0) {
        throw 'PickPlot could not start. Check the Docker message above. If the port is in use, retry with -Port 8010.'
    }

    $deadline = [DateTime]::UtcNow.AddSeconds(90)
    while ([DateTime]::UtcNow -lt $deadline) {
        $status = $null
        try {
            $status = Invoke-RestMethod -Uri "${site}health/ready" -TimeoutSec 3
        } catch {
            # The database and app may still be starting.
        }
        if ($status.status -eq 'ready') {
            Write-Host "PickPlot is ready: $site"
            if (-not $NoBrowser) {
                Start-Process $site
            }
            return
        }
        Start-Sleep -Seconds 2
    }

    docker compose ps -a
    docker compose logs --tail 40 app migrate
    throw 'PickPlot did not become ready. Check the startup messages above.'
} finally {
    Pop-Location
}
