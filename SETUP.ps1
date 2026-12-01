$ErrorActionPreference='Stop'
$root=$PSScriptRoot
foreach($command in @('docker','node','npm','py')) { Get-Command $command -ErrorAction Stop | Out-Null }
& docker info --format '{{.ServerVersion}}'
if($LASTEXITCODE -ne 0){throw 'Open Docker Desktop with Linux containers first.'}
try {
  Push-Location (Join-Path $root 'infra')
  & ./setup.ps1
  if($LASTEXITCODE -ne 0){throw 'Infrastructure setup failed'}
  & docker compose up -d --wait
  if($LASTEXITCODE -ne 0){throw 'Database/MQTT startup failed; ports 5443/1894 must be free.'}
} finally { Pop-Location }
try {
  Push-Location (Join-Path $root 'backend')
  & ./setup.ps1
  if($LASTEXITCODE -ne 0){throw 'Backend setup failed'}
  $python=Join-Path $root 'backend/.venv/Scripts/python.exe'
  & $python -m pip install -r (Join-Path $root 'requirements-runtime.txt')
  if($LASTEXITCODE -ne 0){throw 'Pinned dependency installation failed'}
  $settings=Get-Content '.env' | Where-Object { $_ -notmatch '^(CORS_ORIGINS|DEMO_ENABLED|STATIONS_ENABLED|RESEARCH_ENABLED|ORS_FALLBACK_TO_VALHALLA|ROUTE_RANKING_POLICY|ROUTE_DETOUR_BUDGET_SECONDS)=' }
  $settings+=@('CORS_ORIGINS=["http://localhost:5184","http://127.0.0.1:5184"]','DEMO_ENABLED=true','STATIONS_ENABLED=true','RESEARCH_ENABLED=true','ORS_FALLBACK_TO_VALHALLA=true','ROUTE_RANKING_POLICY=budget','ROUTE_DETOUR_BUDGET_SECONDS=120')
  $settings | Set-Content '.env' -Encoding ascii
  & $python -m alembic upgrade head
  if($LASTEXITCODE -ne 0){throw 'Migration failed'}
  & $python scripts/seed_portable.py
  if($LASTEXITCODE -ne 0){throw 'Seed failed'}
} finally { Pop-Location }
try {
  Push-Location (Join-Path $root 'frontend')
  if(-not(Test-Path '.env')) { 'VITE_PROXY_TARGET=http://127.0.0.1:8011' | Set-Content '.env' -Encoding ascii }
  & npm.cmd ci
  if($LASTEXITCODE -ne 0){throw 'Frontend install failed'}
  & npm.cmd run build
  if($LASTEXITCODE -ne 0){throw 'Frontend build failed'}
} finally { Pop-Location }
Write-Host 'Setup complete. Run MO_PROJECT.bat.'
