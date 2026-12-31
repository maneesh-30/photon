# Bring the whole Photon stack up (or down) on Windows. The Windows counterpart
# of dev.sh, which needs Mac/Linux tools (pgrep, lsof, .venv/bin).
#
#   .\scripts\dev.ps1                  start everything
#   .\scripts\dev.ps1 stop             stop what this script started
#   .\scripts\dev.ps1 restart
#   .\scripts\dev.ps1 status           what is up, checked by talking to it
#   .\scripts\dev.ps1 logs api         show a log: api, celery, client or agent
#   .\scripts\dev.ps1 start -NoDocker  the databases are already running
#
# There is no auto-reload: after changing Python code, run restart.
# Keep this file plain ASCII. Windows PowerShell 5.1 misreads anything else.
param(
    [ValidateSet('start', 'stop', 'restart', 'status', 'logs')]
    [string]$Command = 'start',
    [ValidateSet('api', 'celery', 'client', 'agent')]
    [string]$Name = 'api',
    [switch]$NoDocker
)

$Root = Split-Path -Parent $PSScriptRoot
$State = Join-Path $env:TEMP 'photon-dev'
$ServerPython = Join-Path $Root 'server\.venv\Scripts\python.exe'
$AgentPython = Join-Path $Root 'call-agent\.venv\Scripts\python.exe'
New-Item -ItemType Directory -Force $State | Out-Null

function Write-Ok($Text) { Write-Host "  [ok]   $Text" -ForegroundColor Green }
function Write-Note($Text) { Write-Host "  [note] $Text" -ForegroundColor Yellow }
function Write-Bad($Text) { Write-Host "  [bad]  $Text" -ForegroundColor Red }

function Test-Port($Port) {
    $client = New-Object Net.Sockets.TcpClient
    try { return $client.ConnectAsync('127.0.0.1', $Port).Wait(1500) } catch { return $false } finally { $client.Dispose() }
}

function Test-Http($Url) {
    try { return (Invoke-WebRequest $Url -UseBasicParsing -TimeoutSec 5).StatusCode -eq 200 } catch { return $false }
}

function Test-Celery {
    Push-Location (Join-Path $Root 'server')
    try { return ((& $ServerPython -m celery -A app.tasks.celery_app inspect ping --timeout 3 2>$null) -join ' ') -match 'pong' }
    finally { Pop-Location }
}

function Get-LogPath($Service) { Join-Path $State "$Service.log" }

function Test-Agent {
    $log = Get-LogPath 'agent'
    return [bool](Get-Tracked 'agent') -and (Test-Path $log) -and [bool](Select-String -Path $log -Pattern 'registered worker' -Quiet)
}

$Checks = [ordered]@{
    'postgres :5432' = { Test-Port 5432 }
    'redis    :6379' = { Test-Port 6379 }
    'neo4j    :7687' = { Test-Port 7687 }
    'qdrant   :6333' = { Test-Http 'http://127.0.0.1:6333/collections' }
    'server   :8000' = { Test-Http 'http://127.0.0.1:8000/health' }
    'celery worker'  = { Test-Celery }
    'website  :3000' = { Test-Http 'http://localhost:3000' }
    'voice agent'    = { Test-Agent }
}

function Wait-Check($Label, $Seconds) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    do {
        if (& $Checks[$Label]) { Write-Ok $Label; return $true }
        Start-Sleep 1
    } while ((Get-Date) -lt $deadline)
    Write-Bad "$Label is not ready after $Seconds seconds"
    return $false
}

# A saved process id alone is not proof: Windows reuses ids, so the start time
# has to match too. That is what keeps stop from ending someone else's program.
function Get-Tracked($Service) {
    $file = Join-Path $State "$Service.pid"
    if (-not (Test-Path $file)) { return $null }
    $id, $ticks = (Get-Content $file -Raw).Trim() -split ' '
    $process = Get-Process -Id $id -ErrorAction SilentlyContinue
    if ($process -and "$($process.StartTime.Ticks)" -eq $ticks) { return $process }
    return $null
}

function Start-Tracked($Service, $Folder, $Exe, $Arguments, [switch]$KeepAlive) {
    # cmd does the redirect so output and errors share one log file.
    $run = '"{0}" {1}' -f $Exe, $Arguments
    # A dropped network can end the voice agent; this starts it again 3 seconds later.
    if ($KeepAlive) { $run = 'for /l %x in (0,0,1) do @({0} & echo voice agent stopped, starting it again & ping -n 4 127.0.0.1 >nul)' -f $run }
    $line = '/d /s /c "({0}) > "{1}" 2>&1"' -f $run, (Get-LogPath $Service)
    $process = Start-Process cmd.exe -ArgumentList $line -WorkingDirectory (Join-Path $Root $Folder) -WindowStyle Hidden -PassThru
    "$($process.Id) $($process.StartTime.Ticks)" | Set-Content (Join-Path $State "$Service.pid") -Encoding ascii
}

function Stop-Tracked($Service) {
    $process = Get-Tracked $Service
    if ($process) {
        # /T also ends the programs it started, e.g. npm's node.
        & taskkill.exe /PID $process.Id /T /F *> $null
        Write-Ok "stopped $Service"
    }
    Remove-Item (Join-Path $State "$Service.pid") -ErrorAction SilentlyContinue
}

function Test-Setup {
    $problems = @()
    if (-not $NoDocker -and -not (Get-Command docker -ErrorAction SilentlyContinue)) {
        $problems += 'Docker was not found. Install Docker Desktop, open it, then try again.'
    }
    foreach ($python in $ServerPython, $AgentPython) {
        if (-not (Test-Path $python)) { $problems += "Missing $python - create it with the Setup steps in README.md." }
    }
    if (-not (Test-Path (Join-Path $Root 'client\node_modules'))) { $problems += 'Run npm install in the client folder.' }
    foreach ($file in 'server\.env', 'call-agent\.env', 'client\.env.local') {
        if (-not (Test-Path (Join-Path $Root $file))) { $problems += "Missing $file - copy it from the .example file next to it and add your keys." }
    }
    $problems | ForEach-Object { Write-Bad $_ }
    return $problems.Count -eq 0
}

function Start-All {
    if (-not (Test-Setup)) { return $false }
    # Python otherwise uses the Windows code page and fails on non-English text.
    $env:PYTHONUTF8 = '1'

    Write-Host "`nDatabases"
    if (-not $NoDocker) {
        Push-Location $Root
        try { & docker compose up -d } finally { Pop-Location }
    }
    $ready = $true
    foreach ($label in 'postgres :5432', 'redis    :6379', 'neo4j    :7687', 'qdrant   :6333') {
        if (-not (Wait-Check $label 90)) { $ready = $false }
    }
    if (-not $ready) {
        Write-Note 'Photon needs all four databases. Is Docker Desktop open and finished starting?'
        return $false
    }

    Write-Host "`nPhoton"
    if (Get-Tracked 'api') { Write-Ok 'server already running' }
    elseif (Test-Port 8000) { Write-Bad 'Port 8000 is used by another program. Close it first.'; return $false }
    else { Start-Tracked 'api' 'server' $ServerPython '-m uvicorn app.main:app --host 127.0.0.1 --port 8000' }
    $ok = Wait-Check 'server   :8000' 90
    if (-not $ok) { Write-Note "see: .\scripts\dev.ps1 logs api"; return $false }

    # Always restarted, as in dev.sh: a worker keeps running the old code.
    # solo: Celery's default pool relies on fork, which Windows does not have.
    Stop-Tracked 'celery'
    Start-Tracked 'celery' 'server' $ServerPython '-m celery -A app.tasks.celery_app worker --loglevel=info --pool=solo'
    if (-not (Wait-Check 'celery worker' 60)) { Write-Note "see: .\scripts\dev.ps1 logs celery"; $ok = $false }

    # Full path to npm: called by bare name in quotes, npm.cmd looks for its
    # own files in the current folder and fails.
    if (Get-Tracked 'client') { Write-Ok 'website already running' }
    elseif (Test-Port 3000) { Write-Bad 'Port 3000 is used by another program. Close it first.'; return $false }
    else { Start-Tracked 'client' 'client' (Get-Command npm.cmd).Source 'run dev' }
    if (-not (Wait-Check 'website  :3000' 120)) { Write-Note "see: .\scripts\dev.ps1 logs client"; $ok = $false }

    if (-not (Select-String -Path (Join-Path $Root 'call-agent\.env') -Pattern '^LIVEKIT_URL=\S' -Quiet)) {
        Write-Note 'voice agent skipped: LIVEKIT_URL is empty in call-agent\.env. Everything except live calls works.'
    }
    else {
        if (-not (Get-Tracked 'agent')) { Start-Tracked 'agent' 'call-agent' $AgentPython 'worker.py dev --no-reload' -KeepAlive }
        if (-not (Wait-Check 'voice agent' 60)) { Write-Note "see: .\scripts\dev.ps1 logs agent"; $ok = $false }
    }
    if ($ok) { Write-Host "`nReady: http://localhost:3000`n" -ForegroundColor Green }
    return $ok
}

function Stop-All {
    foreach ($service in 'agent', 'client', 'celery', 'api') { Stop-Tracked $service }
    if (-not $NoDocker -and (Get-Command docker -ErrorAction SilentlyContinue)) {
        # stop, not down: the data stays.
        Push-Location $Root
        try { & docker compose stop } finally { Pop-Location }
    }
}

switch ($Command) {
    'start' { if (-not (Start-All)) { exit 1 } }
    'stop' { Stop-All }
    'restart' { Stop-All; if (-not (Start-All)) { exit 1 } }
    'status' { foreach ($label in $Checks.Keys) { if (& $Checks[$label]) { Write-Ok $label } else { Write-Bad $label } } }
    'logs' {
        $log = Get-LogPath $Name
        if (Test-Path $log) { Get-Content $log -Tail 60 -Encoding utf8 } else { Write-Note "no log for $Name yet" }
    }
}
