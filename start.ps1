# Start Bunji: builds the UI if needed, runs the server on http://localhost:8000 and opens it.
#   .\start.ps1          normal use
#   .\start.ps1 -Dev     live-reloading UI on :5173 (frontend dev) + API on :8000
#   .\start.ps1 -Phone   also reachable from your phone on the same Wi-Fi, behind a private key
param([switch]$Dev, [switch]$Phone)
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
$bind = "127.0.0.1"
if ($Phone) {
    # One private key per PC, kept out of git. Anyone on the network without it gets "401".
    $keyFile = Join-Path $root "trader\.phone_key"
    if (-not (Test-Path $keyFile)) {
        $bytes = New-Object byte[] 18
        [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
        [Convert]::ToBase64String($bytes).Replace('+', '-').Replace('/', '_') | Set-Content $keyFile -NoNewline -Encoding ascii
    }
    $env:BUNJI_PHONE_KEY = (Get-Content $keyFile -Raw).Trim()
    $bind = "0.0.0.0"
    $ips = Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -and $_.NetAdapter.Status -eq "Up" } |
        ForEach-Object { $_.IPv4Address.IPAddress }
    Write-Host ""
    Write-Host "On your phone (same Wi-Fi), open:" -ForegroundColor Cyan
    foreach ($ip in $ips) { Write-Host "  http://${ip}:8000/?key=$($env:BUNJI_PHONE_KEY)" -ForegroundColor Cyan }
    Write-Host "Keep that link private. If Windows asks to allow Python through the firewall, allow Private networks only."
    Write-Host "Delete trader\.phone_key to make a new key (old links stop working)."
    Write-Host ""
}
Write-Host "Bunji running on http://localhost:8000  (Ctrl+C to stop)"
& $py -m uvicorn bunji.api:app --app-dir (Join-Path $root "backend") --host $bind --port 8000 $(if ($Dev) { "--reload" })
