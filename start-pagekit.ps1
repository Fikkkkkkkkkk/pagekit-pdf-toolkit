# Starts PageKit if it is not running yet, and opens it in the browser. Closing this window stops it.
$ErrorActionPreference = 'Stop'
$Host.UI.RawUI.WindowTitle = 'PageKit'
$address = 'http://localhost:5173'

function Test-Page([string]$url, [string]$words) {
    try { (Invoke-WebRequest $url -UseBasicParsing -TimeoutSec 3).Content -like "*$words*" } catch { $false }
}

function Stop-WithMessage([string]$message) {
    Write-Host "`n$message" -ForegroundColor Yellow
    cmd /c pause
    exit 1
}

$python = "$PSScriptRoot\backend\.venv\Scripts\python.exe"
$vite = "$PSScriptRoot\frontend\node_modules\.bin\vite.cmd"
if (-not (Test-Path $python) -or -not (Test-Path $vite)) { Stop-WithMessage 'PageKit is not set up yet. Follow "Get started" in README.md first.' }

$started = @()
Write-Host 'Starting PageKit...'
if (-not (Test-Page 'http://127.0.0.1:5000/api/health' '"ok"')) {
    $started += Start-Process $python '-m flask --app app run --port 5000' -WorkingDirectory "$PSScriptRoot\backend" -NoNewWindow -PassThru
}
if (-not (Test-Page $address 'PageKit')) {
    $started += Start-Process $vite '--port 5173 --strictPort' -WorkingDirectory "$PSScriptRoot\frontend" -NoNewWindow -PassThru
}

# The page passes /api on to the backend, so this answers only when both are ready.
$end = (Get-Date).AddSeconds(90)
while (-not (Test-Page "$address/api/health" '"ok"')) {
    if ($started | Where-Object HasExited) { Stop-WithMessage 'PageKit could not start. The message above says why. Another program may be using port 5000 or 5173.' }
    if ((Get-Date) -gt $end) { Stop-WithMessage 'PageKit took too long to start. Close this window and try again.' }
    Start-Sleep -Milliseconds 300
}
Start-Process $address
if ($started) {
    Write-Host "`nPageKit is open at $address. Keep this window open while you use it. Close it to stop PageKit." -ForegroundColor Green
    $started | Wait-Process
}
