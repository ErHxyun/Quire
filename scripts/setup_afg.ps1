# Clone or update external ErHxyun/AgentFigureGallery repository cleanly into vendor/AgentFigureGallery
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$TargetDir = Join-Path $RepoRoot "vendor\AgentFigureGallery"
$RepoUrl = "https://github.com/ErHxyun/AgentFigureGallery.git"

if (Test-Path (Join-Path $TargetDir ".git")) {
    Write-Host "Updating existing AgentFigureGallery at $TargetDir ..." -ForegroundColor Cyan
    git -C $TargetDir -c http.version=HTTP/1.1 pull --ff-only
} else {
    if (Test-Path $TargetDir) { Remove-Item -Recurse -Force $TargetDir }
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $TargetDir) | Out-Null
    Write-Host "Cloning $RepoUrl (shallow HTTP/1.1) into $TargetDir ..." -ForegroundColor Cyan
    git -c http.version=HTTP/1.1 -c http.postBuffer=524288000 clone --depth 1 $RepoUrl $TargetDir
}
Write-Host "Done! AgentFigureGallery is mounted at $TargetDir" -ForegroundColor Green
