<#
.SYNOPSIS
    Safe local helper to configure NotebookLM MCP authentication (~/.notebooklm-mcp/auth.json)
    without ever storing cookies inside the Git repository.
#>
$ErrorActionPreference = "Stop"

$tempCookieFile = Join-Path $env:TEMP "nb_cookies.txt"
$authJsonPath = Join-Path $env:USERPROFILE ".notebooklm-mcp\auth.json"
$venvPython = Join-Path $PSScriptRoot "..\.venv\Scripts\python.exe"
$pythonExe = "python"
$prevPrefInit = $ErrorActionPreference
$ErrorActionPreference = "Continue"
if (Test-Path $venvPython) {
    cmd /c "`"$venvPython`" -c `"import notebooklm_mcp`" >nul 2>&1"
    if ($LASTEXITCODE -eq 0) { $pythonExe = $venvPython }
}
cmd /c "$pythonExe -c `"import notebooklm_mcp`" >nul 2>&1"
$hasPkg = ($LASTEXITCODE -eq 0)
$ErrorActionPreference = $prevPrefInit
if (-not $hasPkg) {
    Write-Host "ERROR: 'notebooklm_mcp' is not installed in '$pythonExe' or '$venvPython'." -ForegroundColor Red
    exit 1
}

Write-Host "==> NotebookLM MCP Safe Auth Setup" -ForegroundColor Cyan
Write-Host "1. Open Chrome (signed in to https://notebooklm.google.com) -> F12 -> Network -> filter 'batchexecute'." -ForegroundColor White
Write-Host "2. Click any notebook -> click a 'batchexecute' request -> Request Headers -> right-click 'cookie:' -> Copy value." -ForegroundColor White
Write-Host "3. Paste into the Notepad window that opens now, press Ctrl+S, and close Notepad." -ForegroundColor Yellow

New-Item -ItemType File -Path $tempCookieFile -Force | Out-Null

try {
    Start-Process -FilePath "notepad.exe" -ArgumentList "`"$tempCookieFile`"" -Wait

    $rawContent = (Get-Content -LiteralPath $tempCookieFile -Raw -ErrorAction SilentlyContinue)
    if ([string]::IsNullOrWhiteSpace($rawContent)) {
        Write-Host "ERROR: Cookie file is empty. Aborting without changes." -ForegroundColor Red
        exit 1
    }

    Write-Host "==> Importing cookies into NotebookLM MCP via $pythonExe ..." -ForegroundColor Cyan
    $prevRunPref = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    & $pythonExe -m notebooklm_mcp.auth_cli --file "$tempCookieFile"
    $authExit = $LASTEXITCODE
    $ErrorActionPreference = $prevRunPref
    if ($authExit -ne 0) {
        Write-Host "WARNING: auth_cli exited with code $authExit." -ForegroundColor Yellow
    }

    if (Test-Path $authJsonPath) {
        Write-Host "SUCCESS: Created $authJsonPath" -ForegroundColor Green
    } else {
        Write-Host "ERROR: $authJsonPath was not created. Check that 'notebooklm_mcp' is installed in $pythonExe." -ForegroundColor Red
        exit 1
    }
} finally {
    if (Test-Path -LiteralPath $tempCookieFile) {
        Remove-Item -LiteralPath $tempCookieFile -Force -ErrorAction SilentlyContinue
        Write-Host "==> Deleted temporary cookie file ($tempCookieFile)." -ForegroundColor Green
    }
}

Write-Host "==> Running live MCP #66 smoke check inside Kubernetes (if reachable)..." -ForegroundColor Cyan
$prevPref = $ErrorActionPreference
$ErrorActionPreference = "Continue"
& kubectl exec -n devworkspace-ops-crew deploy/mcp-server-service -- python -c "import json; from services.mcp_server_service.tools_notebooklm import notebooklm_research_query; res = notebooklm_research_query(query='OpenSpec', tenant_id='default'); print(json.dumps({'ok': res.get('ok'), 'mode': res.get('mode'), 'read_only': res.get('read_only'), 'citations': len(res.get('citations') or [])}, ensure_ascii=False))"
$ErrorActionPreference = $prevPref
