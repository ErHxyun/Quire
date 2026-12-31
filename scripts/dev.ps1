# Start both FastAPI backend (port 8000) and Next.js frontend (port 3000) locally on Windows.
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$ApiDir = Join-Path $RepoRoot "apps\api"
$WebDir = Join-Path $RepoRoot "apps\web"

Write-Host "Starting FastAPI backend on http://127.0.0.1:8000 ..." -ForegroundColor Cyan
$apiProc = Start-Process -FilePath "uv" -ArgumentList @("run", "uvicorn", "app.main:app", "--reload", "--host", "127.0.0.1", "--port", "8000") -WorkingDirectory $ApiDir -PassThru

Write-Host "Starting Next.js frontend on http://localhost:3000 ..." -ForegroundColor Green
$webProc = Start-Process -FilePath "npm.cmd" -ArgumentList @("run", "dev") -WorkingDirectory $WebDir -PassThru

Write-Host "Both servers launched (API PID: $($apiProc.Id), Web PID: $($webProc.Id)). Press Ctrl+C to stop." -ForegroundColor Yellow
try {
    Wait-Process -Id $apiProc.Id, $webProc.Id
} finally {
    if (!$apiProc.HasExited) { Stop-Process -Id $apiProc.Id -Force -ErrorAction SilentlyContinue }
    if (!$webProc.HasExited) { Stop-Process -Id $webProc.Id -Force -ErrorAction SilentlyContinue }
}
