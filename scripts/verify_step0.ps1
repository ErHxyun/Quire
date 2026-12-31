# Step 0 End-to-End Acceptance Verification Script
# Starts FastAPI (port 8000) and Next.js (port 3000), verifies HTTP + workspace creation + SSE + cleanup.
$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$ApiDir = Join-Path $RepoRoot "apps\api"
$WebDir = Join-Path $RepoRoot "apps\web"

$apiProc = $null
$webProc = $null
$createdProjectId = $null

try {
    Write-Host "[1/6] Starting FastAPI backend..." -ForegroundColor Cyan
    $apiProc = Start-Process -FilePath "uv" `
        -ArgumentList @("run", "--offline", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000") `
        -WorkingDirectory $ApiDir -PassThru -WindowStyle Hidden

    $apiReady = $false
    for ($i = 0; $i -lt 30; $i++) {
        Start-Sleep -Milliseconds 500
        try {
            $health = Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/health" -TimeoutSec 2
            if ($health.status -eq "ok") {
                $apiReady = $true
                break
            }
        } catch {}
    }
    if (-not $apiReady) { throw "FastAPI failed to start on port 8000." }
    Write-Host "  OK: /api/health -> writer=$($health.default_models.writer), gpt=$($health.default_models.reviewer_gpt), claude=$($health.default_models.reviewer_claude)" -ForegroundColor Green

    Write-Host "[2/6] Creating verification paper project..." -ForegroundColor Cyan
    $payload = @{
        title = "Step0 Smoke Verification Paper"
        topic = "Agentic LaTeX drafting and cross-model review"
        venue_template = "ACM sigconf (acmart)"
        language = "en"
        description = "Automated Step 0 acceptance verification"
    } | ConvertTo-Json
    $proj = Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/projects" -Method Post -ContentType "application/json" -Body $payload
    $createdProjectId = $proj.id
    Write-Host "  OK: Created project id=$createdProjectId" -ForegroundColor Green

    Write-Host "[3/6] Verifying physical workspace folders on disk..." -ForegroundColor Cyan
    $wsPath = $proj.workspace_path
    foreach ($sub in @("00_template", "01_literature\raw_pdfs", "02_parsed_md", "03_knowledge_base\cards", "04_draft\sections", "05_review", "06_figures\pdf", "07_export")) {
        if (-not (Test-Path (Join-Path $wsPath $sub))) {
            throw "Missing expected workspace folder: $sub"
        }
    }
    Write-Host "  OK: All 8 workspace stage directories verified at $wsPath" -ForegroundColor Green

    Write-Host "[4/6] Triggering SSE pipeline handshake & reading live stream..." -ForegroundColor Cyan
    $pingEvents = Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/projects/$createdProjectId/ping-pipeline" -Method Post
    if ($pingEvents.Count -lt 5) { throw "Expected >=5 pipeline events, got $($pingEvents.Count)" }

    # Verify live SSE HTTP endpoint emits event: pipeline frames (trust_env=False avoids proxy for localhost)
    $ssePy = @"
import httpx
with httpx.Client(trust_env=False, timeout=5.0) as client:
    with client.stream("GET", "http://127.0.0.1:8000/api/projects/$createdProjectId/events") as resp:
        assert resp.status_code == 200, f"Unexpected status {resp.status_code}: {resp.read()}"
        assert "text/event-stream" in resp.headers.get("content-type", ""), resp.headers
        lines = []
        for line in resp.iter_lines():
            lines.append(line)
            if len(lines) >= 6:
                break
        assert any(l.startswith("event: pipeline") for l in lines), f"No pipeline event in {lines}"
        assert any(l.startswith("data: ") for l in lines), f"No data line in {lines}"
        print("  SSE sample:", lines[0], "|", lines[1])
"@
    $ssePy | & "$ApiDir\.venv\Scripts\python.exe" -
    if ($LASTEXITCODE -ne 0) { throw "SSE stream verification failed." }
    Write-Host "  OK: SSE stream emitted live 'event: pipeline' frames ($($pingEvents.Count) ping events persisted)" -ForegroundColor Green

    Write-Host "[5/6] Starting Next.js production server and verifying HTTP 200..." -ForegroundColor Cyan
    $webProc = Start-Process -FilePath "npm.cmd" `
        -ArgumentList @("run", "start") `
        -WorkingDirectory $WebDir -PassThru -WindowStyle Hidden

    $webReady = $false
    for ($i = 0; $i -lt 30; $i++) {
        Start-Sleep -Milliseconds 500
        try {
            $resp = Invoke-WebRequest -Uri "http://127.0.0.1:3000" -UseBasicParsing -TimeoutSec 2
            if ($resp.StatusCode -eq 200 -and $resp.Content -match "Research Workflow") {
                $webReady = $true
                break
            }
        } catch {}
    }
    if (-not $webReady) { throw "Next.js server failed to serve HTTP 200 on port 3000." }
    Write-Host "  OK: Next.js served HTTP 200 with Research Workflow Studio shell" -ForegroundColor Green

    Write-Host "[6/6] Cleaning up temporary verification project..." -ForegroundColor Cyan
    Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/projects/$createdProjectId" -Method Delete
    $createdProjectId = $null
    Write-Host "  OK: Cleanup complete. STEP 0 VERIFICATION PASSED!" -ForegroundColor Green
} finally {
    if ($createdProjectId) {
        try { Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/projects/$createdProjectId" -Method Delete } catch {}
    }
    if ($apiProc -and -not $apiProc.HasExited) { Stop-Process -Id $apiProc.Id -Force -ErrorAction SilentlyContinue }
    if ($webProc -and -not $webProc.HasExited) { Stop-Process -Id $webProc.Id -Force -ErrorAction SilentlyContinue }
    # Clean up any child node/python processes spawned by start-process wrappers on ports 8000/3000
    Get-NetTCPConnection -LocalPort 8000, 3000 -State Listen -ErrorAction SilentlyContinue | ForEach-Object {
        Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue
    }
}
