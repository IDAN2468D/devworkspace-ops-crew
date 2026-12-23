# Installs, checks, or removes the Windows At-Logon Scheduled Task for DevWorkspace Local PC Ops Bridge.
# Runs silently in the user's interactive desktop session (required for GUI app launching & screenshots),
# survives closing Antigravity/terminals, and starts automatically on every Windows logon.
param(
    [switch]$Uninstall,
    [switch]$Status
)

$ErrorActionPreference = "Stop"

$TaskName = "DevWorkspaceLocalPCBridge"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$StartScript = Join-Path $PSScriptRoot "start_pc_bridge.ps1"

if (-not (Test-Path $StartScript)) {
    throw "Missing required script: $StartScript"
}

function Test-BridgeHealth {
    param([int]$Port = 8787)
    try {
        $resp = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/health" -TimeoutSec 2
        return $resp
    } catch {
        return $null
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
        Write-Host "Bridge /health: OK (apps=$($health.allowed_apps.Count), killed=$($health.killed))" -ForegroundColor Green
    } else {
        Write-Host "Bridge /health: NOT REACHABLE on http://127.0.0.1:8787" -ForegroundColor Red
    }
    exit 0
}

if ($Uninstall) {
    $existingTask = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($existingTask) {
        Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "Unregistered Scheduled Task '$TaskName'." -ForegroundColor Yellow
    } else {
        Write-Host "Scheduled Task '$TaskName' was not registered." -ForegroundColor Gray
    }
    & $StartScript -Stop
    exit 0
}

# Stop any existing foreground/background bridge instance so the Scheduled Task owns port 8787 cleanly
& $StartScript -Stop

$UserId = "$env:USERDOMAIN\$env:USERNAME"
$ActionArgs = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$StartScript`" -Background -Direct"
$Action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $ActionArgs -WorkingDirectory $RepoRoot
$Trigger = New-ScheduledTaskTrigger -AtLogOn -User $UserId
$Principal = New-ScheduledTaskPrincipal -UserId $UserId -LogonType Interactive -RunLevel Limited
$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 5) `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -MultipleInstances IgnoreNew

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Principal $Principal `
    -Settings $Settings `
    -Description "DevWorkspace Ops Crew Zero-Trust Local PC Bridge (127.0.0.1:8787)" `
    -Force | Out-Null

Start-ScheduledTask -TaskName $TaskName

$ready = $null
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Milliseconds 500
    $ready = Test-BridgeHealth
    if ($ready -and $ready.status -eq "ok") {
        break
    }
}

if ($ready -and $ready.status -eq "ok") {
    Write-Host "Installed & started '$TaskName' cleanly on http://127.0.0.1:8787 (auto-starts at Windows logon)." -ForegroundColor Green
} else {
    Write-Warning "Task '$TaskName' was registered and started, but /health did not respond within 15s. Check Task Scheduler or run scripts/start_pc_bridge.ps1 to inspect errors."
}
