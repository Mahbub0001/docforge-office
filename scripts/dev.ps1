<#
.SYNOPSIS
  Starts the DocForge Office FastAPI backend and Next.js frontend concurrently for local development.
.DESCRIPTION
  Launches `apps/api` via `uv run uvicorn app.main:app --host 127.0.0.1 --port 8000`
  and `apps/web` via `npm run dev`. Pressing Ctrl+C cleanly terminates both process trees.
#>

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$ApiDir = Join-Path $RepoRoot "apps\api"
$WebDir = Join-Path $RepoRoot "apps\web"

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
  Write-Error "uv is not installed or not on PATH. Install uv from https://docs.astral.sh/uv/ first."
  exit 1
}

if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
  Write-Error "npm is not installed or not on PATH. Install Node.js 24 LTS first."
  exit 1
}

if (-not (Test-Path $ApiDir)) {
  Write-Error "Backend directory not found: $ApiDir"
  exit 1
}

if (-not (Test-Path $WebDir)) {
  Write-Error "Frontend directory not found: $WebDir"
  exit 1
}

$ApiProc = $null
$WebProc = $null

function Stop-ProcessTree {
  param([System.Diagnostics.Process]$Process, [string]$Label)

  if ($null -eq $Process) { return }
  try {
    if (-not $Process.HasExited) {
      Write-Host "[dev] Stopping $Label (PID $($Process.Id))..." -ForegroundColor Yellow
      if ($IsWindows -or $env:OS -eq "Windows_NT") {
        & taskkill.exe /PID $Process.Id /T /F 2>$null | Out-Null
      } else {
        Stop-Process -Id $Process.Id -Force -ErrorAction SilentlyContinue
      }
    }
  } catch {
    # Process already exited
  }
}

try {
  $env:DOCFORGE_RUNTIME = "local"
  $env:DOCFORGE_STORAGE_MODE = "local"
  $env:BACKEND_INTERNAL_URL = "http://127.0.0.1:8000"

  Write-Host "[dev] Starting FastAPI backend on http://127.0.0.1:8000 ..." -ForegroundColor Cyan
  $ApiProc = Start-Process `
    -FilePath "uv" `
    -ArgumentList @("run", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000") `
    -WorkingDirectory $ApiDir `
    -NoNewWindow `
    -PassThru

  Write-Host "[dev] Starting Next.js frontend on http://127.0.0.1:3000 ..." -ForegroundColor Cyan
  if ($IsWindows -or $env:OS -eq "Windows_NT") {
    $WebProc = Start-Process `
      -FilePath "cmd.exe" `
      -ArgumentList @("/c", "npm", "run", "dev") `
      -WorkingDirectory $WebDir `
      -NoNewWindow `
      -PassThru
  } else {
    $WebProc = Start-Process `
      -FilePath "npm" `
      -ArgumentList @("run", "dev") `
      -WorkingDirectory $WebDir `
      -NoNewWindow `
      -PassThru
  }

  Write-Host "[dev] DocForge Office running. Press Ctrl+C to stop both services." -ForegroundColor Green

  while ($true) {
    if ($ApiProc.HasExited) {
      Write-Warning "[dev] FastAPI backend exited unexpectedly (code $($ApiProc.ExitCode))."
      break
    }
    if ($WebProc.HasExited) {
      Write-Warning "[dev] Next.js frontend exited unexpectedly (code $($WebProc.ExitCode))."
      break
    }
    Start-Sleep -Milliseconds 300
  }
}
finally {
  Stop-ProcessTree -Process $WebProc -Label "Next.js frontend"
  Stop-ProcessTree -Process $ApiProc -Label "FastAPI backend"
  Write-Host "[dev] All local dev processes stopped." -ForegroundColor DarkGray
}
