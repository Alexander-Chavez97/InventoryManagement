<#
Pull-based deploy for IMS -- replaces the old self-hosted GitHub Actions runner.

CI (GitHub-hosted runners) tests, scans and pushes the image to GHCR on every
merge to master. This script, run every 5 minutes by the "IMS-Deploy"
scheduled task, only pulls that finished image -- nothing from GitHub executes
on this machine.

Rollback: disable the IMS-Deploy task FIRST, then set IMAGE_TAG in .env and
run `docker compose up -d web` + `docker compose restart nginx` by hand.

-Ping <url>: report every run's result (exit code) to a Healthchecks.io check, so a
deploy loop that keeps failing -- or stops running -- emails someone. The URL lives
in the IMS-Deploy task's arguments, not in git.
#>
param([string]$Ping)

function Finish([int]$code) {
    if ($Ping) { try { Invoke-RestMethod "$Ping/$code" -TimeoutSec 10 | Out-Null } catch {} }
    exit $code
}

Set-Location (Split-Path $PSScriptRoot -Parent)
$image = "ghcr.io/novastar-communication/inventorymanagement:latest"

docker compose pull web
if ($LASTEXITCODE -ne 0) { Finish 1 }

$latest  = docker image inspect --format "{{.Id}}" $image
$running = docker inspect --format "{{.Image}}" (docker compose ps -q web)
if ($latest -eq $running) { Finish 0 }  # already running the newest image

# Same safety net the runner had: a fresh backup before new migrations run.
# shortcut: if web isn't running, backup.py fails and this exits 1 every run until web is started by hand.
python backup.py
if ($LASTEXITCODE -ne 0) { Finish 1 }

# --no-build: never fall back to building a local image if the GHCR one is missing
docker compose up -d --no-build web
if ($LASTEXITCODE -ne 0) { Finish 1 }

# nginx resolves "web" once at startup; a recreated web container gets a new IP (the Nov 2026 502).
docker compose restart nginx
Finish $LASTEXITCODE
