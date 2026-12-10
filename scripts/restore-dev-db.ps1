<#
.SYNOPSIS
  Restore the development database after running the backend tests (Windows).

.DESCRIPTION
  Local development and pytest share the same test-environment MySQL database. pytest runs
  "alembic downgrade base" and empties this platform's tables (users included), so afterwards:
    1. "alembic upgrade head" recreates this platform's tables (no other table is touched);
    2. "python -m app.cli create-admin" recreates the administrator.
  The password is prompted interactively (twice), or read from the first line of stdin with
  -PasswordStdin. It is never passed on the command line.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts/restore-dev-db.ps1 -Username admin
#>
param(
    [string]$Username = "admin",
    [switch]$PasswordStdin
)

$ErrorActionPreference = "Stop"

$Backend = Join-Path (Split-Path -Parent $PSScriptRoot) "backend"
Push-Location $Backend
try {
    & python -m uv run alembic upgrade head
    if ($LASTEXITCODE -ne 0) { throw "alembic upgrade head failed" }

    if ($PasswordStdin) {
        $input | & python -m uv run python -m app.cli create-admin --username $Username --password-stdin
    } else {
        & python -m uv run python -m app.cli create-admin --username $Username
    }
    # Exit code 1 with USERNAME_EXISTS means the administrator is already present.
    if ($LASTEXITCODE -ne 0) { throw "create-admin failed (exit code $LASTEXITCODE)" }
} finally {
    Pop-Location
}
