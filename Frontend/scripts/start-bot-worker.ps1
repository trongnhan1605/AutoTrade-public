param()

$ErrorActionPreference = 'Stop'

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$frontendDir = Split-Path -Parent $scriptDir
$repoDir = Split-Path -Parent $frontendDir
$backendDir = Join-Path $repoDir 'Backend'
$workerDir = Join-Path $repoDir 'Worker'
$pythonExe = Join-Path $backendDir '.venv\Scripts\python.exe'

if (-not (Test-Path $pythonExe)) {
  throw "Python virtual environment not found at $pythonExe"
}

$workerCommand = "Set-Location '$workerDir'; `$env:PYTHONPATH='$backendDir'; & '$pythonExe' '.\worker_main.py'"

Start-Process powershell -ArgumentList '-NoExit', '-Command', $workerCommand | Out-Null

Write-Host 'Started worker only: Worker\worker_main.py' -ForegroundColor Green
