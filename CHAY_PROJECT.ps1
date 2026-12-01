param(
    [ValidateSet('start','stop','check')][string]$Action='start',
    [ValidateSet('simulation','hybrid','off')][string]$Feed='simulation'
)
$ErrorActionPreference='Stop'
$root = $PSScriptRoot
$repo = $root
$webPort = 5184
$apiPort = 8011
$project = if ($env:COMPOSE_PROJECT_NAME) { $env:COMPOSE_PROJECT_NAME } else { 'hanoi-flood-routing' }
$docker = (Get-Command docker -ErrorAction Stop).Source
$node = (Get-Command node -ErrorAction Stop).Source
$python = Join-Path $repo 'backend/.venv/Scripts/python.exe'
$compose = Join-Path $repo 'infra/compose.yaml'
$state = Join-Path $root '.run-state'
New-Item -ItemType Directory -Path $state -Force | Out-Null
$pidFile = Join-Path $state 'processes.json'

function Stop-OwnedProcesses {
    if (-not (Test-Path -LiteralPath $pidFile)) { return }
    $savedEntries = Get-Content -LiteralPath $pidFile -Raw | ConvertFrom-Json
    foreach ($entry in $savedEntries) {
        $process = Get-Process -Id $entry.id -ErrorAction SilentlyContinue
        if ($process -and $process.StartTime.ToUniversalTime().Ticks.ToString() -eq $entry.started) {
            $all = @(Get-CimInstance Win32_Process)
            $ids = [System.Collections.Generic.List[int]]::new()
            $ids.Add([int]$entry.id)
            for ($index=0; $index -lt $ids.Count; $index++) {
                foreach ($child in $all | Where-Object ParentProcessId -eq $ids[$index]) {
                    if (-not $ids.Contains([int]$child.ProcessId)) { $ids.Add([int]$child.ProcessId) }
                }
            }
            for ($index=$ids.Count-1; $index -ge 0; $index--) {
                Stop-Process -Id $ids[$index] -Force -ErrorAction SilentlyContinue
                Wait-Process -Id $ids[$index] -Timeout 5 -ErrorAction SilentlyContinue
            }
        }
    }
    foreach ($entry in $savedEntries) {
        $remaining = Get-Process -Id $entry.id -ErrorAction SilentlyContinue
        if ($remaining -and $remaining.StartTime.ToUniversalTime().Ticks.ToString() -eq $entry.started) {
            throw "Process $($entry.id) is still running."
        }
    }
    Remove-Item -LiteralPath $pidFile
}

if ($Action -eq 'stop') {
    Stop-OwnedProcesses
    & $docker compose --project-name $project --file $compose stop
    if ($LASTEXITCODE -ne 0) { throw 'Docker stop failed' }
    Write-Host "Stopped $project"
    exit 0
}
if ($Action -eq 'start') {
    foreach ($port in @($webPort,$apiPort)) {
        if (Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue) {
            throw "Port $port already in use. Check the existing project before starting again."
        }
    }
    & $docker info --format '{{.ServerVersion}}'
    if ($LASTEXITCODE -ne 0) { throw 'Start Docker Desktop first.' }
    & $docker compose --project-name $project --file $compose up -d --wait
    if ($LASTEXITCODE -ne 0) { throw 'Docker services did not start' }
    $entries = @()
    try {
        $jobs = @(
            @{name='backend';exe=$python;args=@('-m','uvicorn','app.main:create_app','--factory','--host','127.0.0.1','--port',"$apiPort");cwd=(Join-Path $repo 'backend')},
            @{name='frontend';exe=$node;args=@('node_modules/vite/bin/vite.js','--host','127.0.0.1','--port',"$webPort",'--strictPort');cwd=(Join-Path $repo 'frontend')}
        )
        if ($Feed -ne 'off') {
            $feedArgs=@('scripts/multi_station_feed.py')
            if ($Feed -eq 'hybrid') { $feedArgs += '--hybrid' }
            $jobs += @{name='feed';exe=$python;args=$feedArgs;cwd=(Join-Path $repo 'backend')}
        }
        if ($Feed -eq 'hybrid') {
            $jobs += @{name='chip';exe=$python;args=@('scripts/esp32_serial_bridge.py');cwd=(Join-Path $repo 'backend')}
        }
        foreach ($job in $jobs) {
            $process = Start-Process -FilePath $job.exe -ArgumentList $job.args -WorkingDirectory $job.cwd -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $state ($job.name+'.log')) -RedirectStandardError (Join-Path $state ($job.name+'-error.log'))
            $entries += @{id=$process.Id;started=$process.StartTime.ToUniversalTime().Ticks.ToString();role=$job.name}
            ConvertTo-Json -InputObject $entries | Set-Content -LiteralPath $pidFile -Encoding UTF8
        }
        $ready=$false
        for ($attempt=0; $attempt -lt 30; $attempt++) {
            try {
                $api=Invoke-RestMethod "http://127.0.0.1:$apiPort/api/ready" -TimeoutSec 3
                $page=Invoke-WebRequest "http://127.0.0.1:$webPort" -UseBasicParsing -TimeoutSec 3
                if ($api.status -eq 'ready' -and $page.StatusCode -eq 200) { $ready=$true; break }
            } catch {}
            Start-Sleep -Seconds 2
        }
        if (-not $ready) { throw "Project not ready. See $state logs." }
    } catch {
        Stop-OwnedProcesses
        throw
    }
}
$result=Invoke-RestMethod "http://127.0.0.1:$apiPort/api/ready" -TimeoutSec 5
Write-Host "$project - $($result.status) - http://127.0.0.1:$webPort"
