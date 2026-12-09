<#
.SYNOPSIS
  Start/stop/status for portable local PostgreSQL and Redis used in development (Windows).

.DESCRIPTION
  Binaries live under <repo>/.devtools (git-ignored):
    .devtools/pgsql/bin/...        PostgreSQL Windows binaries (EnterpriseDB zip)
    .devtools/redis/redis-server.exe   Redis for Windows (tporadowski/redis zip)
  Data and logs are created under .devtools as well. Both services listen on 127.0.0.1 only.
  Nothing is installed as a Windows service; PATH and the registry are not modified.

  On first start PostgreSQL is initialised with a superuser "devops" whose random password
  is written to .devtools/pg-password.txt, and the databases "devops" and "devops_test" are
  created.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts/dev-services.ps1 start
#>
param(
    [Parameter(Position = 0)]
    [ValidateSet("start", "stop", "status")]
    [string]$Action = "status",
    [int]$PgPort = 5432,
    [int]$RedisPort = 6379
)

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$Tools = Join-Path $RepoRoot ".devtools"
$PgBin = Join-Path $Tools "pgsql\bin"
$PgData = Join-Path $Tools "pgdata"
$PgLog = Join-Path $Tools "logs\postgres.log"
$PgPasswordFile = Join-Path $Tools "pg-password.txt"
$RedisDir = Join-Path $Tools "redis"
$RedisData = Join-Path $Tools "redisdata"
$RedisConf = Join-Path $Tools "redis-dev.conf"
$RedisLog = Join-Path $Tools "logs\redis.log"
$Databases = @("devops", "devops_test")

function Assert-Path([string]$Path, [string]$What) {
    if (-not (Test-Path $Path)) {
        throw "$What not found at $Path. Download it into .devtools first (see script header)."
    }
}

function New-RandomPassword {
    $bytes = New-Object byte[] 24
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    return ([Convert]::ToBase64String($bytes) -replace '[+/=]', 'x')
}

function Get-PgPassword {
    return (Get-Content -Raw $PgPasswordFile).Trim()
}

function Invoke-Psql([string]$Sql, [string]$Database = "postgres") {
    $env:PGPASSWORD = Get-PgPassword
    try {
        $out = & (Join-Path $PgBin "psql.exe") -h 127.0.0.1 -p $PgPort -U devops -d $Database -tAc $Sql 2>&1
        if ($LASTEXITCODE -ne 0) { throw "psql failed: $out" }
        return $out
    } finally {
        Remove-Item Env:\PGPASSWORD -ErrorAction SilentlyContinue
    }
}

function Initialize-Postgres {
    if (Test-Path (Join-Path $PgData "PG_VERSION")) { return }
    Write-Host "Initialising PostgreSQL data directory at $PgData"
    New-Item -ItemType Directory -Force -Path (Split-Path $PgLog) | Out-Null
    if (-not (Test-Path $PgPasswordFile)) {
        Set-Content -NoNewline -Encoding ascii -Path $PgPasswordFile -Value (New-RandomPassword)
    }
    & (Join-Path $PgBin "initdb.exe") -D $PgData -U devops -A scram-sha-256 `
        --pwfile=$PgPasswordFile -E UTF8 --locale=C | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "initdb failed" }
}

function Test-PgRunning {
    cmd /c "`"$(Join-Path $PgBin 'pg_ctl.exe')`" status -D `"$PgData`" >nul 2>&1"
    return ($LASTEXITCODE -eq 0)
}

# pg_ctl start/stop spawn the long-running postgres process, which would inherit (and keep
# open) any PowerShell pipe. Run pg_ctl with output redirected to a file and wait only for
# pg_ctl itself.
function Invoke-PgCtl([string[]]$Arguments) {
    $out = Join-Path $Tools "logs\pg_ctl.out"
    $p = Start-Process -FilePath (Join-Path $PgBin "pg_ctl.exe") -ArgumentList $Arguments `
        -NoNewWindow -PassThru -RedirectStandardOutput $out -RedirectStandardError "$out.err"
    $p.WaitForExit()
    Get-Content $out, "$out.err" -ErrorAction SilentlyContinue | Write-Host
    return $p.ExitCode
}

function Start-Postgres {
    Assert-Path (Join-Path $PgBin "pg_ctl.exe") "PostgreSQL binaries"
    Initialize-Postgres
    if (Test-PgRunning) {
        Write-Host "PostgreSQL already running"
    } else {
        New-Item -ItemType Directory -Force -Path (Split-Path $PgLog) | Out-Null
        $code = Invoke-PgCtl @("start", "-D", "`"$PgData`"", "-l", "`"$PgLog`"", "-w", "-t", "60",
            "-o", "`"-c listen_addresses=127.0.0.1 -p $PgPort`"")
        if ($code -ne 0) { throw "pg_ctl start failed, see $PgLog" }
    }
    foreach ($db in $Databases) {
        $exists = Invoke-Psql "SELECT 1 FROM pg_database WHERE datname = '$db'"
        if ("$exists".Trim() -ne "1") {
            Invoke-Psql "CREATE DATABASE $db" | Out-Null
            Write-Host "Created database $db"
        }
    }
    Write-Host "PostgreSQL listening on 127.0.0.1:$PgPort (user devops, password in .devtools/pg-password.txt)"
}

function Stop-Postgres {
    if ((Test-Path (Join-Path $PgBin "pg_ctl.exe")) -and (Test-PgRunning)) {
        Invoke-PgCtl @("stop", "-D", "`"$PgData`"", "-m", "fast", "-w") | Out-Null
    } else {
        Write-Host "PostgreSQL not running"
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
    "start" {
        Start-Postgres
        Start-Redis
    }
    "stop" {
        Stop-Redis
        Stop-Postgres
    }
    "status" {
        $pg = if ((Test-Path (Join-Path $PgBin "pg_ctl.exe")) -and (Test-Path $PgData) -and (Test-PgRunning)) { "running" } else { "stopped" }
        $rd = if (Test-RedisRunning) { "running" } else { "stopped" }
        Write-Host "PostgreSQL: $pg (127.0.0.1:$PgPort)"
        Write-Host "Redis:      $rd (127.0.0.1:$RedisPort)"
    }
}
