param()

$ErrorActionPreference = 'Stop'

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$frontendDir = Split-Path -Parent $scriptDir
$repoDir = Split-Path -Parent $frontendDir
$backendDir = Join-Path $repoDir 'Backend'
$workerDir = Join-Path $repoDir 'Worker'
$venvActivate = Join-Path $backendDir '.venv\Scripts\Activate.ps1'

if (-not (Test-Path $venvActivate)) {
  throw "Python virtual environment not found at $venvActivate"
}

$backendCommand = "Set-Location '$backendDir'; . '$venvActivate'; python main.py"
$workerCommand = "Set-Location '$workerDir'; . '$venvActivate'; `$env:PYTHONPATH='$backendDir'; python worker_main.py"
$frontendCommand = "Set-Location '$frontendDir'; npm.cmd run dev"

Start-Process powershell -ArgumentList '-NoExit', '-Command', $backendCommand | Out-Null
Start-Sleep -Seconds 2
Start-Process powershell -ArgumentList '-NoExit', '-Command', $workerCommand | Out-Null
Start-Sleep -Seconds 1
Start-Process powershell -ArgumentList '-NoExit', '-Command', $frontendCommand | Out-Null

Write-Host 'Started admin backend on http://localhost:5000, bot worker, and frontend on http://localhost:5173' -ForegroundColor Green
