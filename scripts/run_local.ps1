param([switch]$SkipDatabaseCheck)
$ErrorActionPreference = "Stop"
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location -LiteralPath $projectRoot

$venvPython = Join-Path $projectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $venvPython)) { throw "Run .\scripts\setup_local.ps1 first." }
if (-not (Test-Path -LiteralPath ".env")) { throw "Create .env from .env.example and configure it first." }

$preflightArgs = @("-m", "scripts.local_preflight")
if ($SkipDatabaseCheck) { $preflightArgs += "--skip-database" }
& $venvPython @preflightArgs
if ($LASTEXITCODE -ne 0) { throw "Local preflight failed; fix the reported configuration before starting Nexora." }

foreach ($port in @(8000, 8501)) {
    $listener = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($listener) { throw "Port $port is already in use. Stop the existing service before starting Nexora." }
}

$outputDir = Join-Path $projectRoot "outputs"
New-Item -ItemType Directory -Force -Path $outputDir | Out-Null
$api = $null
$ui = $null
try {
    $apiArgs = @("-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", "8000", "--app-dir", "`"$projectRoot`"")
    $api = Start-Process -FilePath $venvPython -ArgumentList $apiArgs -WorkingDirectory $projectRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $outputDir "local_api.log") -RedirectStandardError (Join-Path $outputDir "local_api_error.log")

    $appPath = Join-Path $projectRoot "frontend\app.py"
    $uiArgs = @("-m", "streamlit", "run", "`"$appPath`"", "--server.address", "127.0.0.1", "--server.port", "8501", "--browser.gatherUsageStats", "false")
    $ui = Start-Process -FilePath $venvPython -ArgumentList $uiArgs -WorkingDirectory $projectRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $outputDir "local_ui.log") -RedirectStandardError (Join-Path $outputDir "local_ui_error.log")

    $ready = $false
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        if ($api.HasExited) { throw "FastAPI exited during startup. See outputs\local_api_error.log." }
        try {
            $health = Invoke-RestMethod -Uri "http://127.0.0.1:8000/health" -TimeoutSec 2
            if ($health.status -eq "ok") { $ready = $true; break }
        } catch { }
        Start-Sleep -Seconds 1
    }
    if (-not $ready) { throw "FastAPI did not become healthy in 30 seconds. See outputs\local_api_error.log." }

    $uiReady = $false
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        if ($ui.HasExited) { throw "Streamlit exited during startup. See outputs\local_ui_error.log." }
        try {
            $null = Invoke-WebRequest -Uri "http://127.0.0.1:8501/_stcore/health" -TimeoutSec 2
            $uiReady = $true
            break
        } catch { }
        Start-Sleep -Seconds 1
    }
    if (-not $uiReady) { throw "Streamlit did not become healthy in 30 seconds. See outputs\local_ui_error.log." }

    $statePath = Join-Path $outputDir "local_processes.json"
    @([pscustomobject]@{ name = "api"; id = $api.Id }, [pscustomobject]@{ name = "streamlit"; id = $ui.Id }) | ConvertTo-Json | Set-Content -LiteralPath $statePath -Encoding UTF8
    Write-Output "Nexora API is healthy at http://127.0.0.1:8000/health"
    Write-Output "Nexora UI is healthy at http://127.0.0.1:8501"
    Write-Output "Logs: outputs\local_api*.log and outputs\local_ui*.log"
    Write-Output "Stop both local services with .\scripts\stop_local.ps1"
} catch {
    if ($ui -and -not $ui.HasExited) { Stop-Process -Id $ui.Id -Force -ErrorAction SilentlyContinue }
    if ($api -and -not $api.HasExited) { Stop-Process -Id $api.Id -Force -ErrorAction SilentlyContinue }
    throw
}
