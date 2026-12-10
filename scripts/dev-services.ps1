<#
.SYNOPSIS
  Start/stop/status for the portable local Redis used in development (Windows).

.DESCRIPTION
  The database is the shared test-environment MySQL configured in .env (DATABASE_URL); this
  script does not manage it.

  Binaries live under <repo>/.devtools (git-ignored):
    .devtools/redis/redis-server.exe   Redis for Windows (tporadowski/redis zip)
  Data and logs are created under .devtools as well. Redis listens on 127.0.0.1 only.
  Nothing is installed as a Windows service; PATH and the registry are not modified.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts/dev-services.ps1 start
#>
param(
    [Parameter(Position = 0)]
    [ValidateSet("start", "stop", "status")]
    [string]$Action = "status",
    [int]$RedisPort = 6379
)

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$Tools = Join-Path $RepoRoot ".devtools"
$RedisDir = Join-Path $Tools "redis"
$RedisData = Join-Path $Tools "redisdata"
$RedisConf = Join-Path $Tools "redis-dev.conf"
$RedisLog = Join-Path $Tools "logs\redis.log"

function Assert-Path([string]$Path, [string]$What) {
    if (-not (Test-Path $Path)) {
        throw "$What not found at $Path. Download it into .devtools first (see script header)."
    }
}

function Test-RedisRunning {
    $cli = Join-Path $RedisDir "redis-cli.exe"
    if (-not (Test-Path $cli)) { return $false }
    $out = cmd /c "`"$cli`" -h 127.0.0.1 -p $RedisPort ping 2>nul"
    return ("$out".Trim() -eq "PONG")
}

function Start-Redis {
    $server = Join-Path $RedisDir "redis-server.exe"
    Assert-Path $server "Redis for Windows"
    if (Test-RedisRunning) {
        Write-Host "Redis already running"
        return
    }
    New-Item -ItemType Directory -Force -Path $RedisData, (Split-Path $RedisLog) | Out-Null
    $conf = @(
        "bind 127.0.0.1",
        "port $RedisPort",
        "protected-mode yes",
        "dir `"$($RedisData -replace '\\', '/')`"",
        "logfile `"$($RedisLog -replace '\\', '/')`"",
        "appendonly yes"
    )
    Set-Content -Encoding ascii -Path $RedisConf -Value $conf
    Start-Process -FilePath $server -ArgumentList "`"$RedisConf`"" -WindowStyle Hidden | Out-Null
    for ($i = 0; $i -lt 20; $i++) {
        Start-Sleep -Milliseconds 250
        if (Test-RedisRunning) {
            Write-Host "Redis listening on 127.0.0.1:$RedisPort"
            return
        }
    }
    throw "Redis did not start, see $RedisLog"
}

function Stop-Redis {
    if (Test-RedisRunning) {
        cmd /c "`"$(Join-Path $RedisDir 'redis-cli.exe')`" -h 127.0.0.1 -p $RedisPort shutdown >nul 2>&1"
        Write-Host "Redis stopped"
    } else {
        Write-Host "Redis not running"
    }
}

switch ($Action) {
    "start" { Start-Redis }
    "stop" { Stop-Redis }
    "status" {
        $rd = if (Test-RedisRunning) { "running" } else { "stopped" }
        Write-Host "Redis: $rd (127.0.0.1:$RedisPort)"
    }
}
