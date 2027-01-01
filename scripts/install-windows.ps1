#requires -Version 5.1
[CmdletBinding()]
param(
    [ValidatePattern('^[a-zA-Z0-9][a-zA-Z0-9._:-]*$')][string]$Model = 'qwen3:8b',
    [switch]$SkipCatalogTranslation,
    [switch]$Offline,
    [switch]$Gpu,
    [switch]$Cover  # offline cover images; needs an NVIDIA GPU and downloads about 9 GB once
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
# The parent Windows PowerShell session does not receive PATH changes made
# by an installer. Refresh this process only; do not change global PATH.
function Find-Docker {
    $cmd = Get-Command docker.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd) { return $cmd.Source }
    $paths = @($env:Path, [Environment]::GetEnvironmentVariable('Path','Machine'), [Environment]::GetEnvironmentVariable('Path','User'))
    $env:Path = (($paths -join ';') -split ';' | Where-Object { $_ } | Select-Object -Unique) -join ';'
    $cmd = Get-Command docker.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd) { return $cmd.Source }
    foreach ($root in @("$env:ProgramFiles\Docker\Docker", "$env:LOCALAPPDATA\Programs\DockerDesktop", "$env:LOCALAPPDATA\Docker")) {
        $candidate = Join-Path $root 'resources\bin\docker.exe'
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            $env:Path = (Split-Path -Parent $candidate) + ';' + $env:Path
            return $candidate
        }
    }
    return $null
}
function Test-DockerEngine {
    # PowerShell 5.1 can treat native stderr as an ErrorRecord. A stopped
    # engine is expected during startup, so use the exit code instead.
    $ErrorActionPreference = 'Continue'
    & $DockerExe info --format '{{.ServerVersion}}' 2>$null | Out-Null
    return ($LASTEXITCODE -eq 0)
}
$DockerExe = Find-Docker
if (-not $DockerExe) {
    if ($Offline) { throw 'Docker CLI not found. Complete online setup first, then use -Offline.' }
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) { throw 'Install Docker Desktop with WSL 2 first: https://docs.docker.com/desktop/setup/install/windows-install/' }
    Write-Host 'Docker CLI not found. Checking Docker Desktop installation via winget...'
    & winget install --id Docker.DockerDesktop --exact --accept-package-agreements --accept-source-agreements
    $wingetExit = $LASTEXITCODE
    $DockerExe = Find-Docker
    if (-not $DockerExe) {
        throw "Docker CLI is not available yet (winget exit $wingetExit). Restart Windows if required, open Docker Desktop, then open a new PowerShell and rerun. Do not reinstall if Docker Desktop is already installed."
    }
}
Write-Host "Using Docker CLI: $DockerExe"
Run $DockerExe @('compose','version')
if (-not (Test-DockerEngine)) {
    $desktopCandidates = @(
        (Join-Path (Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $DockerExe))) 'Docker Desktop.exe'),
        "$env:ProgramFiles\Docker\Docker\Docker Desktop.exe",
        "$env:LOCALAPPDATA\Programs\DockerDesktop\Docker Desktop.exe"
    )
    $desktop = $desktopCandidates | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
    if ($desktop) {
        if (-not (Get-Process -Name 'Docker Desktop' -ErrorAction SilentlyContinue)) {
            Start-Process -FilePath $desktop
        }
        Write-Host 'Waiting up to 150 seconds for Docker Desktop. Complete its first-run setup if prompted.'
        for ($n=0; $n -lt 50; $n++) {
            if (Test-DockerEngine) { break }
            Start-Sleep -Seconds 3
        }
    }
    if (-not (Test-DockerEngine)) {
        throw 'Docker installed, but the engine is not ready. Open Docker Desktop, complete first-run setup, enable WSL 2 Linux containers, restart Windows if requested, and rerun. Check: wsl --status; docker info.'
    }
}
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
if ($Gpu -or $Cover) { $compose+=@('-f','docker-compose.yml') }
if ($Gpu) { $compose+=@('-f','docker-compose.gpu.yml') }
if ($Cover) { $compose+=@('-f','docker-compose.cover.yml') }
function Compose([string[]]$Arguments) { Run $DockerExe ($compose + $Arguments) }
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
        & $DockerExe @compose exec -T ollama ollama list 2>$null
        if ($LASTEXITCODE -eq 0) { $ollamaReady=$true; break }
        Start-Sleep -Seconds 2
    }
    if (-not $ollamaReady) { throw 'Ollama container is not ready.' }
    Compose @('exec','-T','ollama','ollama','pull',$Model)
    if (-not $SkipCatalogTranslation) {
        Compose @('--profile','tools','run','--rm','-T','ui-translator')
    }
    Compose @('build','mumuainovel')
    if ($Cover) {
        Compose @('pull','sd-server')
        Write-Host 'Downloading the cover model (about 7.1 GB, first run only)...'
        Compose @('run','--rm','-T','--no-deps','sd-models')
    }
    Compose @('up','-d','--no-build','--pull','never')
}
$ready=$false
for($i=0;$i -lt 60;$i++){
    try { $r=Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8000/health' -TimeoutSec 4; if ($r.StatusCode -eq 200) { $ready=$true; break } } catch {}
    Start-Sleep -Seconds 2
}
if (-not $ready) {
    Write-Warning 'Application did not become healthy. Collecting container status, startup error, and recent logs.'
    Compose @('ps')
    & $DockerExe inspect --format '{{.State.Status}} exit={{.State.ExitCode}} error={{.State.Error}}' mumuainovel
    Compose @('logs','--tail','100','mumuainovel')
    throw 'Application did not become healthy. Review the startup diagnostics above before retrying.'
}
Write-Host 'MuMuAINovel ready at http://localhost:8000'
Start-Process 'http://localhost:8000'
