#requires -Version 5.1
[CmdletBinding()]
param(
    [ValidatePattern('^[a-zA-Z0-9][a-zA-Z0-9._:-]*$')][string]$Model = 'qwen3:8b',
    [switch]$SkipCatalogTranslation,
    [switch]$Offline,
    [switch]$Gpu
)
$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')
function Run([string]$Program, [string[]]$Arguments) {
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program failed (exit $LASTEXITCODE)." }
}
function New-Secret {
    $bytes = New-Object byte[] 32
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes); return -join ($bytes | ForEach-Object { $_.ToString('x2') }) }
    finally { $rng.Dispose() }
}
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    if ($Offline) { throw 'Offline mode requires Docker Desktop already installed.' }
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) { throw 'Install Docker Desktop with WSL 2 first: https://docs.docker.com/desktop/setup/install/windows-install/' }
    Run 'winget' @('install','--id','Docker.DockerDesktop','--exact','--accept-package-agreements','--accept-source-agreements')
    throw 'Start Docker Desktop, enable WSL 2, restart if requested, then rerun this script.'
}
Run 'docker' @('compose','version')
& docker info --format '{{.ServerVersion}}'
if ($LASTEXITCODE -ne 0) { throw 'Start Docker Desktop and wait for it to become ready, then rerun.' }
if (-not (Test-Path '.env')) {
    if ($Offline) { throw 'Run initial setup online before using -Offline.' }
    $db=New-Secret; $admin=New-Secret; $secret=New-Secret
    $lines=@(
        'APP_NAME=MuMuAINovel','APP_VERSION=1.5.9','APP_PORT=8000','DEBUG=false','TZ=Asia/Ho_Chi_Minh',
        'POSTGRES_DB=mumuai_novel','POSTGRES_USER=mumuai',"POSTGRES_PASSWORD=$db",
        'DEFAULT_AI_PROVIDER=ollama',"DEFAULT_MODEL=$Model",'DEFAULT_TEMPERATURE=0.7','DEFAULT_MAX_TOKENS=4096',
        'OPENAI_API_KEY=ollama','OPENAI_BASE_URL=http://ollama:11434/v1','ALLOW_PRIVATE_AI_ENDPOINTS=false','ALLOWED_AI_HOSTS=ollama',
        'LOCAL_AUTH_ENABLED=true','LOCAL_AUTH_USERNAME=admin',"LOCAL_AUTH_PASSWORD=$admin",
        'LOCAL_AUTH_DISPLAY_NAME=Administrator','SESSION_COOKIE_SECURE=false',"SESSION_SECRET_KEY=$secret",
        'EMAIL_AUTH_ENABLED=false','EMAIL_REGISTER_ENABLED=false','FRONTEND_URL=http://localhost:8000'
    )
    [System.IO.File]::WriteAllLines((Join-Path (Get-Location) '.env'), $lines, (New-Object System.Text.UTF8Encoding($false)))
    Write-Host 'Created .env. Login credentials: LOCAL_AUTH_USERNAME / LOCAL_AUTH_PASSWORD (keep private).'
} else { Write-Host 'Existing .env preserved. Model and settings are not overwritten.' }
$compose=@('compose')
if ($Gpu) { $compose+=@('-f','docker-compose.yml','-f','docker-compose.gpu.yml') }
function Compose([string[]]$Arguments) { Run 'docker' ($compose + $Arguments) }
if ($Offline) {
    Compose @('up','-d','--no-build','--pull','never')
} else {
    Compose @('pull','postgres','ollama')
    Compose @('up','-d','--no-build','ollama')
    $modelLine=Get-Content .env | Where-Object { $_ -match '^DEFAULT_MODEL=' } | Select-Object -First 1
    if ($modelLine) { $Model=($modelLine -split '=',2)[1].Trim() }
    if ($Model -notmatch '^[a-zA-Z0-9][a-zA-Z0-9._:-]*$') { throw 'Invalid model name in .env.' }
    $ollamaReady=$false
    for($n=0;$n -lt 30;$n++){
        & docker @compose exec -T ollama ollama list 2>$null
        if ($LASTEXITCODE -eq 0) { $ollamaReady=$true; break }
        Start-Sleep -Seconds 2
    }
    if (-not $ollamaReady) { throw 'Ollama container is not ready.' }
    Compose @('exec','-T','ollama','ollama','pull',$Model)
    if (-not $SkipCatalogTranslation) {
        Compose @('--profile','tools','run','--rm','-T','ui-translator')
    }
    Compose @('build','mumuainovel')
    Compose @('up','-d','--no-build','--pull','never')
}
$ready=$false
for($i=0;$i -lt 60;$i++){
    try { $r=Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8000/health' -TimeoutSec 4; if ($r.StatusCode -eq 200) { $ready=$true; break } } catch {}
    Start-Sleep -Seconds 2
}
if (-not $ready) { Compose @('ps'); throw 'Application did not become healthy. Inspect docker compose logs mumuainovel.' }
Write-Host 'MuMuAINovel ready at http://localhost:8000'
Start-Process 'http://localhost:8000'
