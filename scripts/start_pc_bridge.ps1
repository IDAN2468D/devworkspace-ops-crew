# Starts the DevWorkspace Zero-Trust Local PC Ops Bridge strictly on 127.0.0.1:8787
param(
    [switch]$Background,
    [switch]$Stop,
    [switch]$Restart,
    [switch]$Direct
)

$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $RepoRoot

function Stop-ExistingBridge {
    param([int]$Port = 8787)
    $conns = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    if ($conns) {
        $conns | Select-Object -ExpandProperty OwningProcess -Unique | ForEach-Object {
            Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue
        }
        Write-Host "Stopped Local PC Ops Bridge on port $Port." -ForegroundColor Yellow
    } else {
        Write-Host "Local PC Ops Bridge is not listening on port $Port." -ForegroundColor Gray
    }
}

if ($Stop) {
    Stop-ExistingBridge -Port 8787
    exit 0
}

if ($Restart) {
    Stop-ExistingBridge -Port 8787
    Start-Sleep -Milliseconds 400
    $Background = $true
}

$EnvFile = Join-Path $RepoRoot ".env"
if (Test-Path $EnvFile) {
    Get-Content $EnvFile | ForEach-Object {
        $line = $_.Trim()
        if ($line -and -not $line.StartsWith("#") -and $line.Contains("=")) {
            $parts = $line -split "=", 2
            $key = $parts[0].Trim()
            $val = $parts[1].Trim().Trim('"').Trim("'")
            if (-not [Environment]::GetEnvironmentVariable($key)) {
                [Environment]::SetEnvironmentVariable($key, $val, "Process")
            }
        }
    }
}

$BridgeHost = if ($env:PC_BRIDGE_HOST) { $env:PC_BRIDGE_HOST } else { "127.0.0.1" }
if ($BridgeHost -ne "127.0.0.1") {
    throw "Zero-Trust violation: PC_BRIDGE_HOST must be strictly 127.0.0.1 (got '$BridgeHost')."
}

$BridgePort = if ($env:PC_BRIDGE_PORT) { $env:PC_BRIDGE_PORT } else { "8787" }
if (-not $env:PC_BRIDGE_SECRET) {
    throw "PC_BRIDGE_SECRET is required in .env or environment before starting Local PC Ops Bridge."
}

$UvCmd = Get-Command uv -ErrorAction SilentlyContinue
$UvExe = if ($UvCmd) { $UvCmd.Source } elseif (Test-Path "$env:USERPROFILE\.local\bin\uv.exe") { "$env:USERPROFILE\.local\bin\uv.exe" } else { "uv" }
$UvicornArgs = "`"$UvExe`" run --with-requirements requirements.txt --with pyautogui uvicorn services.local_pc_bridge.main:app --host 127.0.0.1 --port $BridgePort"
if ($Background) {
    $existing = Get-NetTCPConnection -LocalPort ([int]$BridgePort) -State Listen -ErrorAction SilentlyContinue
    if ($existing) {
        Write-Host "Local PC Ops Bridge is already running on http://127.0.0.1`:$BridgePort." -ForegroundColor Green
        exit 0
    }
    if (-not $Direct) {
        $scheduled = Get-ScheduledTask -TaskName "DevWorkspaceLocalPCBridge" -ErrorAction SilentlyContinue
        if ($scheduled) {
            Start-ScheduledTask -TaskName "DevWorkspaceLocalPCBridge"
            for ($i = 0; $i -lt 30; $i++) {
                Start-Sleep -Milliseconds 500
                try {
                    $h = Invoke-RestMethod -Uri "http://127.0.0.1:$BridgePort/health" -TimeoutSec 2
                    if ($h.status -eq "ok") {
                        Write-Host "Local PC Ops Bridge started permanently via Scheduled Task on http://127.0.0.1`:$BridgePort." -ForegroundColor Green
                        exit 0
                    }
                } catch {}
            }
            throw "Scheduled Task 'DevWorkspaceLocalPCBridge' did not become ready in time."
        }
    }
    $LogDir = Join-Path $RepoRoot "data"
    New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
    $OutLog = Join-Path $LogDir "pc_bridge.log"
    $ErrLog = Join-Path $LogDir "pc_bridge.err.log"
    Start-Process -FilePath "cmd.exe" -ArgumentList "/c", $UvicornArgs -WorkingDirectory $RepoRoot -WindowStyle Hidden -RedirectStandardOutput $OutLog -RedirectStandardError $ErrLog | Out-Null
    for ($i = 0; $i -lt 30; $i++) {
        Start-Sleep -Milliseconds 500
        try {
            $h = Invoke-RestMethod -Uri "http://127.0.0.1:$BridgePort/health" -TimeoutSec 2
            if ($h.status -eq "ok") {
                Write-Host "Local PC Ops Bridge started silently on http://127.0.0.1`:$BridgePort (logs: data/pc_bridge.log)." -ForegroundColor Green
                exit 0
            }
        } catch {}
    }
    throw "Local PC Ops Bridge did not become ready in time. Check $ErrLog."
}

Write-Host "Starting Local PC Ops Bridge on http://$BridgeHost`:$BridgePort ..." -ForegroundColor Cyan
uv run --with-requirements requirements.txt --with pyautogui uvicorn services.local_pc_bridge.main:app --host 127.0.0.1 --port $BridgePort
