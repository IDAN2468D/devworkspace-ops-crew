# Starts the DevWorkspace Zero-Trust Local PC Ops Bridge strictly on 127.0.0.1:8787
$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $RepoRoot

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

Write-Host "Starting Local PC Ops Bridge on http://$BridgeHost`:$BridgePort ..." -ForegroundColor Cyan
uv run --with-requirements requirements.txt uvicorn services.local_pc_bridge.main:app --host 127.0.0.1 --port $BridgePort
