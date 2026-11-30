# Start Bunji: builds the UI if needed, runs the server on http://localhost:8000 and opens it.
#   .\start.ps1          normal use
#   .\start.ps1 -Dev     live-reloading UI on :5173 (frontend dev) + API on :8000
param([switch]$Dev)
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$py = Join-Path $root ".venv\Scripts\python.exe"
$node = Join-Path $env:LOCALAPPDATA "Programs\nodejs"
if (Test-Path $node) { $env:Path = "$node;$env:Path" }

if (-not (Test-Path $py)) {
    Write-Host "Setting up Python environment..."
    $sys = Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"
    & $sys -m venv (Join-Path $root ".venv")
    & $py -m pip install --quiet -r (Join-Path $root "backend\requirements.txt")
}
Push-Location (Join-Path $root "frontend")
if (-not (Test-Path "node_modules")) { npm install --no-fund --no-audit }
if ($Dev) {
    Start-Process powershell -ArgumentList "-NoExit", "-Command", "npm run dev"
    Pop-Location
    Start-Process "http://localhost:5173"
} else {
    if (-not (Test-Path "dist\index.html") -or ((Get-ChildItem src -Recurse | Measure-Object LastWriteTime -Maximum).Maximum -gt (Get-Item "dist\index.html").LastWriteTime)) {
        Write-Host "Building the UI..."
        npm run build
    }
    Pop-Location
    Start-Job { Start-Sleep 3; Start-Process "http://localhost:8000" } | Out-Null
}
Write-Host "Bunji running on http://localhost:8000  (Ctrl+C to stop)"
& $py -m uvicorn bunji.api:app --app-dir (Join-Path $root "backend") --port 8000 $(if ($Dev) { "--reload" })
