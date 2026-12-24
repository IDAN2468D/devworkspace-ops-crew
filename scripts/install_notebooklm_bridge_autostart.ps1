# Installs, checks, or removes the Windows At-Logon Scheduled Task for DevWorkspace NotebookLM Bridge.
# Runs silently in the background (no console window), survives closing Antigravity/terminals,
# and starts automatically on every Windows logon on 127.0.0.1:8899.
param(
    [switch]$Uninstall,
    [switch]$Status
)

$ErrorActionPreference = "Stop"

$TaskName = "DevWorkspaceNotebookLMBridge"
$Port = 8899
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$BridgeScript = Join-Path $PSScriptRoot "notebooklm_bridge.py"
$PythonExe = (Get-Command python -ErrorAction Stop).Source

if (-not (Test-Path $BridgeScript)) {
    throw "Missing required script: $BridgeScript"
}

function Test-BridgeHealth {
    try {
        return Invoke-RestMethod -Uri "http://127.0.0.1:$Port/health" -TimeoutSec 2
    } catch {
        return $null
    }
}

function Stop-ExistingBridge {
    $conns = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    foreach ($c in $conns) {
        if ($c.OwningProcess -gt 0) {
            Stop-Process -Id $c.OwningProcess -Force -ErrorAction SilentlyContinue
        }
    }
}

if ($Status) {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($task) {
        $info = Get-ScheduledTaskInfo -TaskName $TaskName
        Write-Host "Task '$TaskName': State=$($task.State), LastRun=$($info.LastRunTime), LastResult=$($info.LastTaskResult)" -ForegroundColor Cyan
    } else {
        Write-Host "Task '$TaskName' is not installed." -ForegroundColor Yellow
    }
    $health = Test-BridgeHealth
    if ($health -and $health.status -eq "ok") {
        Write-Host "Bridge /health: OK (auth_cached=$($health.auth_cached))" -ForegroundColor Green
    } else {
        Write-Host "Bridge /health: NOT REACHABLE on http://127.0.0.1:$Port" -ForegroundColor Red
    }
    exit 0
}

if ($Uninstall) {
    $existingTask = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($existingTask) {
        Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "Unregistered Scheduled Task '$TaskName'." -ForegroundColor Yellow
    }
    Stop-ExistingBridge
    exit 0
}

Stop-ExistingBridge
Start-Sleep -Milliseconds 300

$UserId = "$env:USERDOMAIN\$env:USERNAME"
$ActionArgs = "-NoProfile -WindowStyle Hidden -Command `"Start-Process -FilePath '$PythonExe' -ArgumentList '`"$BridgeScript`"' -WorkingDirectory '$RepoRoot' -WindowStyle Hidden`""
$Action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $ActionArgs -WorkingDirectory $RepoRoot
$Trigger = New-ScheduledTaskTrigger -AtLogOn -User $UserId
$Principal = New-ScheduledTaskPrincipal -UserId $UserId -LogonType Interactive -RunLevel Limited
$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -MultipleInstances IgnoreNew

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Principal $Principal `
    -Settings $Settings `
    -Description "DevWorkspace Ops Crew Zero-Trust NotebookLM Local Bridge (127.0.0.1:$Port)" `
    -Force | Out-Null

Start-ScheduledTask -TaskName $TaskName

$ready = $null
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Milliseconds 500
    $ready = Test-BridgeHealth
    if ($ready -and $ready.status -eq "ok") { break }
}

if ($ready -and $ready.status -eq "ok") {
    Write-Host "Installed & started '$TaskName' cleanly on http://127.0.0.1:$Port (auth_cached=$($ready.auth_cached), auto-starts at Windows logon)." -ForegroundColor Green
} else {
    Write-Warning "Task '$TaskName' was registered, but /health did not respond within 15s."
    exit 1
}
