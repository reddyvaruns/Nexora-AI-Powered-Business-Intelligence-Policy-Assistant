$ErrorActionPreference = "Stop"
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$statePath = Join-Path $projectRoot "outputs\local_processes.json"
if (-not (Test-Path -LiteralPath $statePath)) {
    Write-Output "No Nexora local process record was found."
    exit 0
}

$entries = Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json
foreach ($entry in $entries) {
    $processInfo = Get-CimInstance Win32_Process -Filter "ProcessId = $($entry.id)" -ErrorAction SilentlyContinue
    if (-not $processInfo) { continue }
    $commandLine = [string]$processInfo.CommandLine
    $belongsToProject = $commandLine.IndexOf($projectRoot, [System.StringComparison]::OrdinalIgnoreCase) -ge 0
    $expectedCommand = if ($entry.name -eq "api") { $commandLine -match "uvicorn.*backend\.main:app" } else { $commandLine -match "streamlit.*frontend\\app\.py" }
    if (-not ($belongsToProject -and $expectedCommand)) {
        Write-Warning "Skipped PID $($entry.id); its command line did not match this Nexora project."
        continue
    }
    Stop-Process -Id $entry.id -Force
    Write-Output "Stopped Nexora $($entry.name) (PID $($entry.id))."
}
Remove-Item -LiteralPath $statePath -Force
