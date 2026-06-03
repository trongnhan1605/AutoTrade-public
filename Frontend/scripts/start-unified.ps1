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

Set-Location $frontendDir
npm.cmd run build

Start-Process powershell -ArgumentList '-NoExit', '-Command', "Set-Location '$frontendDir'; python run_single.py" | Out-Null
Start-Sleep -Seconds 2
Start-Process powershell -ArgumentList '-NoExit', '-Command', "Set-Location '$workerDir'; . '$venvActivate'; `$env:PYTHONPATH='$backendDir'; python worker_main.py" | Out-Null

Write-Host 'Started unified server on http://localhost:5000 and separate bot worker' -ForegroundColor Green
