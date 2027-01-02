<#
.SYNOPSIS
    Build all 10 microservice Docker images locally and deploy devworkspace-ops-crew to local Kubernetes (Docker Desktop / kind / minikube).
#>
param(
    [switch]$SkipBuild,
    [string]$EnvFile = ".env"
)

$ErrorActionPreference = "Stop"
$Namespace = "devworkspace-ops-crew"

function Invoke-Checked {
    param([scriptblock]$Command, [string]$ErrorMessage)
    & $Command
    if ($LASTEXITCODE -ne 0) {
        throw $ErrorMessage
    }
}

$Services = @(
    "api_gateway",
    "auth_service",
    "hitl_service",
    "rag_service",
    "ops_agent_service",
    "search_service",
    "scheduler_service",
    "notification_service",
    "mcp_server_service",
    "audit_service",
    "voice_agent",
    "webhook_ingestion_service",
    "document_ingestion_service",
    "memory_consolidation_service",
    "israel_lifeops_service",
    "billing_service",
    "oref_alerts_service",
    "crm_service"
)

Write-Host "==> Verifying Kubernetes cluster connectivity..." -ForegroundColor Cyan
$prevPref = $ErrorActionPreference
$ErrorActionPreference = "Continue"
$currentContext = (& kubectl config current-context 2>$null)
$ctxExit = $LASTEXITCODE
$ErrorActionPreference = $prevPref
if ($ctxExit -ne 0 -or [string]::IsNullOrWhiteSpace($currentContext)) {
    Write-Host "ERROR: No active Kubernetes context found." -ForegroundColor Red
    Write-Host "Please enable Kubernetes in Docker Desktop:" -ForegroundColor Yellow
    Write-Host "  1. Open Docker Desktop -> Settings (gear icon) -> Kubernetes" -ForegroundColor White
    Write-Host "  2. Check 'Enable Kubernetes' -> Apply & Restart" -ForegroundColor White
    Write-Host "  3. Wait until the Kubernetes status icon turns green, then re-run:" -ForegroundColor White
    Write-Host "     .\infra\k8s\scripts\deploy-local.ps1 -SkipBuild" -ForegroundColor Green
    exit 1
}
Write-Host "  Active context: $currentContext" -ForegroundColor Gray
Invoke-Checked { kubectl cluster-info | Out-Null } "Unable to connect to Kubernetes cluster '$currentContext'."

if (-not $SkipBuild) {
    Write-Host "==> Building $($Services.Count) microservice images + voice_pwa with :local tag..." -ForegroundColor Cyan
    foreach ($svc in $Services) {
        $tag = "devworkspace-${svc}:local"
        Write-Host "  Building $tag ..." -ForegroundColor Gray
        Invoke-Checked { docker build -f "services/$svc/Dockerfile" -t $tag . } "Docker build failed for $svc"
    }
    Write-Host "  Building devworkspace-voice_pwa:local ..." -ForegroundColor Gray
    Invoke-Checked { docker build -f "web/voice-pwa/Dockerfile" -t "devworkspace-voice_pwa:local" . } "Docker build failed for voice_pwa"
    Write-Host "  Building devworkspace-control_plane:local ..." -ForegroundColor Gray
    Invoke-Checked { docker build -f "web/control-plane/Dockerfile" -t "devworkspace-control_plane:local" . } "Docker build failed for control_plane"
}

$prevPref2 = $ErrorActionPreference
$ErrorActionPreference = "Continue"
$hasNodeCtr = (& docker exec desktop-control-plane which ctr 2>$null)
$nodeCtrExit = $LASTEXITCODE
$ErrorActionPreference = $prevPref2
if (-not $SkipBuild -and $nodeCtrExit -eq 0 -and -not [string]::IsNullOrWhiteSpace($hasNodeCtr)) {
    Write-Host "==> Importing :local images into Docker Desktop K8s containerd (desktop-control-plane)..." -ForegroundColor Cyan
    $allTags = @($Services | ForEach-Object { "devworkspace-${_}:local" }) + @("devworkspace-voice_pwa:local", "devworkspace-control_plane:local")
    Invoke-Checked { cmd /c "docker save $($allTags -join ' ') | docker exec -i desktop-control-plane ctr -n k8s.io images import -" } "Failed importing images into desktop-control-plane containerd."
}

Write-Host "==> Ensuring namespace '$Namespace' exists..." -ForegroundColor Cyan
Invoke-Checked { kubectl apply -f infra/k8s/base/namespace.yaml } "Failed to apply namespace."

if (Test-Path $EnvFile) {
    Write-Host "==> Syncing Secret 'devworkspace-secrets' from $EnvFile..." -ForegroundColor Cyan
    $tmpEnv = [System.IO.Path]::GetTempFileName()
    try {
        $lines = [System.Collections.Generic.List[string]]::new()
        $hasPgUser = $false
        $hasPgPass = $false
        foreach ($rawLine in Get-Content $EnvFile) {
            $trimmed = $rawLine.Trim()
            if ([string]::IsNullOrWhiteSpace($trimmed) -or $trimmed.StartsWith("#")) { continue }
            if ($trimmed -match "^(GOOGLE_USER_TOKEN_PATH|GOOGLE_OAUTH_CREDENTIALS_PATH|AUDIT_SERVICE_URL|KAFKA_ENABLED|KAFKA_BOOTSTRAP_SERVERS|ELASTICSEARCH_ENABLED|ELASTICSEARCH_URL|CHROMA_PERSIST_DIR|VOICE_PWA_PUBLIC_URL|SIMLI_MINI_APP_URL)=") { continue }
            if ($trimmed -match "^POSTGRES_USER=") { $hasPgUser = $true }
            if ($trimmed -match "^POSTGRES_PASSWORD=") { $hasPgPass = $true }
            $lines.Add($trimmed)
        }
        if (-not $hasPgUser) { $lines.Add("POSTGRES_USER=ops_user") }
        if (-not $hasPgPass) { $lines.Add("POSTGRES_PASSWORD=ops_password") }
        Set-Content -Path $tmpEnv -Value $lines -Encoding UTF8

        $secretYaml = & kubectl create secret generic devworkspace-secrets `
            --namespace $Namespace `
            --from-env-file="$tmpEnv" `
            --dry-run=client -o yaml
        if ($LASTEXITCODE -ne 0) { throw "Failed to generate Secret manifest from $EnvFile." }
        $secretYaml | kubectl apply -f -
        if ($LASTEXITCODE -ne 0) { throw "Failed to apply Secret 'devworkspace-secrets'." }
    } finally {
        Remove-Item -Force -ErrorAction SilentlyContinue $tmpEnv
    }
} else {
    Write-Host "==> $EnvFile not found; applying placeholder Secret from infra/k8s/base/secret.example.yaml..." -ForegroundColor Yellow
    Invoke-Checked { kubectl apply -f infra/k8s/base/secret.example.yaml } "Failed to apply placeholder Secret."
}

if (Test-Path "secrets/google_user_token.json") {
    Write-Host "==> Syncing Google OAuth token Secret 'google-oauth-token'..." -ForegroundColor Cyan
    $oauthYaml = & kubectl create secret generic google-oauth-token `
        --namespace $Namespace `
        --from-file=google_user_token.json=secrets/google_user_token.json `
        --dry-run=client -o yaml
    if ($LASTEXITCODE -ne 0) { throw "Failed to generate google-oauth-token Secret." }
    $oauthYaml | kubectl apply -f -
    if ($LASTEXITCODE -ne 0) { throw "Failed to apply google-oauth-token Secret." }
}

Write-Host "==> Applying Kustomize overlay: infra/k8s/overlays/local ..." -ForegroundColor Cyan
Invoke-Checked { kubectl apply -k infra/k8s/overlays/local } "Failed to apply Kustomize overlay."

Write-Host "==> Deployment submitted! Check pod status with:" -ForegroundColor Green
Write-Host "    kubectl -n $Namespace get pods -w" -ForegroundColor White
Write-Host "    API Gateway will be available on http://localhost:8000 (Docker Desktop LoadBalancer)" -ForegroundColor White
Write-Host "    Or run: kubectl -n $Namespace port-forward svc/api-gateway 8000:8000" -ForegroundColor White
