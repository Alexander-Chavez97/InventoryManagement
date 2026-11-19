# Setting up a production host from scratch

This is the runbook for taking a brand-new Windows 11 box to "serving
inventory.novastartx.com" -- written so this isn't knowledge that only
exists in one person's head. It exists because we moved production from
a dev laptop to a dedicated Mini PC, and because the whole point of
adding this is being able to hand the project off.

`bootstrap.ps1` in this directory automates everything that's safe to
automate. This file covers the handful of steps that genuinely can't be
scripted -- a GUI wizard, a short-lived token, a human decision -- in the
order you'd actually hit them.

## 1. Run the bootstrap script

From an elevated PowerShell prompt:

```powershell
.\bootstrap.ps1 -InstallDir "C:\Inventory\InventoryManagement"
```

It's safe to re-run. It'll tell you to reboot (Docker Desktop's
prerequisites need it) or to finish Docker Desktop's first-launch wizard
by hand, then stop and ask you to re-run it -- do that rather than trying
to skip ahead.

It will also pause and ask you to fill in `.env` for real (Postgres
password, Cloudflare Tunnel token, etc.) before it brings the stack up.
See `.env.example` for what each value does.

## 2. One-time Django setup

`docker compose up -d` (which the script just ran) already
applies migrations and collects static files automatically on container
start -- that's baked into `entrypoint.sh`. What's left is one-time and
needs an interactive decision, so it's not in the script:

```powershell
docker compose exec web python manage.py load_categories
docker compose exec web python manage.py createsuperuser
```

## 3. Cloudflare Tunnel + Zero Trust Access

Done once, by hand, in the Cloudflare dashboard. `infra/cloudflare/`
brings these under Terraform afterward (import, don't blind-apply -- see
that directory's README) so future changes are a diffable `.tf` edit
instead of an unlogged dashboard click:

1. Zero Trust -> Networks -> Tunnels -> create a tunnel, route its public
   hostname (`inventory.novastartx.com`) to this host's `nginx` service
   on port 80 (the tunnel reaches it inside the Docker network; nothing
   needs to be opened in Windows Firewall for this).
2. Copy the tunnel token into this host's `.env` as
   `CLOUDFLARE_TUNNEL_TOKEN`, then `docker compose up -d cloudflared`.
3. Zero Trust -> Access -> Applications -> lock `/admin/` behind an
   email-OTP policy, scoped to whoever actually needs admin access.

## 4. Deploys: GHCR login + the IMS-Deploy task

There is no self-hosted runner. CI (`.github/workflows/ci.yml`) tests, scans
and builds on GitHub's own runners, and on every merge to `master` pushes
`ghcr.io/novastar-communication/inventorymanagement:latest` (plus a
commit-SHA tag). This host only *pulls* that image:

1. One-time: create a GitHub personal access token with only
   `read:packages`, then `docker login ghcr.io -u <github-username>` and
   paste the token as the password. Docker stores it; it survives reboots.
2. `bootstrap.ps1` registers the **IMS-Deploy** scheduled task, which runs
   `infra\deploy.ps1` every 5 minutes. When GHCR has a newer image it runs
   `backup.py`, recreates `web`, then restarts `nginx` (nginx caches `web`'s
   IP at startup, so a recreated `web` would otherwise 502).
3. Merges no longer update this clone's files. If a change touches
   `docker-compose.yml`, `nginx/`, `infra/` or `.env.example`, run
   `git pull` here by hand.

Rollback: disable IMS-Deploy first, set `IMAGE_TAG=<commit sha>` in `.env`,
then `docker compose up -d web` and `docker compose restart nginx`.

## 4b. Off-site backups (Cloudflare R2)

The nightly **InventoryManagement-Backup** task runs `backup.py --offsite`:
after the local DB dump and media tarball succeed, both are uploaded to
`r2:novastar-backups/ims/`. If the upload fails the task exits 1.
Failure alerts: append `--ping <Healthchecks.io ping URL>` to the task's arguments
(after `--offsite`); a failed or missing night then emails whoever the check notifies.

- rclone remote `r2` is shared with Storefront on this host (same Windows
  user): `rclone listremotes` should list `r2:`. On a new host, set it up per
  Storefront's DEPLOYMENT.md section 6 (Account API token, Object Read & Write,
  scoped to the `novastar-backups` bucket, `no_check_bucket=true`).
- R2 bucket rules for the `ims/` prefix: lifecycle delete after 30 days, and a
  bucket lock of 14 days (objects can't be deleted or overwritten, even with
  a valid key).
- Restore drill (into a throwaway DB):
  `rclone copy r2:novastar-backups/ims/<db file> backup\`, then
  `docker compose exec -T db sh -c 'createdb -U $POSTGRES_USER ims_restore_test'`,
  `docker compose cp backup\<db file> db:/tmp/r.sql`,
  `docker compose exec -T db sh -c 'psql -q -U $POSTGRES_USER -d ims_restore_test -f /tmp/r.sql'`.

## 5. Make it survive a reboot

The deploy and backup tasks above both only come back automatically
if this account auto-logs-in after a restart -- otherwise they sit
waiting at the lock screen. Use Sysinternals' **Autologon** tool (stores
the password encrypted via LSA secrets) rather than `netplwiz`, which
stores it in the registry in plaintext.

Worth being clear-eyed about the tradeoff: auto-login means anyone with
physical or console access to this machine lands in a logged-in desktop,
no password prompt. Reasonable for a dedicated box that's physically
secured; worth reconsidering if that's ever not true.

## 6. Observability: error tracking + uptime monitoring

Error tracking is already wired into the code (`main/settings.py`,
gated behind a `SENTRY_DSN` env var that's blank by default -- see
`.env.example`) and `requirements.txt` already has `sentry-sdk`
installed. What's left is account-side, done once by hand:

1. Create a free account at sentry.io, make a new project, choose
   "Django" as the platform. Copy the DSN it gives you.
2. Add it to this host's `.env`: `SENTRY_DSN=<the dsn>`, then
   `docker compose up -d web` to pick it up (env changes need the
   container recreated, not just restarted).
3. Confirm it's wired up: `docker compose exec web python manage.py
   shell -c "1/0"` should throw, and the error should show up in the
   Sentry project's Issues tab within a minute or two.

Uptime monitoring is external by design -- if this box itself is down,
nothing running on it can tell you that:

1. `/healthz/` (added in this codebase) is the endpoint to point a
   monitor at -- it's unauthenticated (an uptime checker can't log in)
   and actually checks Postgres connectivity, not just that gunicorn is
   answering. It's reachable at
   `https://inventory.novastartx.com/healthz/` without hitting the
   Cloudflare Access policy, since that's scoped to `/admin` only.
2. Create a free monitor at uptimerobot.com (or any similar service) --
   HTTP(s) check against that URL, a few minutes' interval, alert by
   email. A non-200 response (including the 503 `/healthz/` returns
   when the DB is unreachable) should trigger the alert.

Both of these catch different failure modes: Sentry tells you about
unhandled exceptions while the app is still up and responding; the
uptime monitor tells you when the app -- or the whole Mini PC -- isn't
responding at all (crashed container, lost power, dropped tunnel).
Neither one substitutes for the other.

## Why there's no step for opening firewall ports

There isn't one, on purpose. `nginx` binds to `127.0.0.1:8000` --
loopback only -- and `cloudflared` only makes outbound connections to
Cloudflare. Nothing in this stack listens on a port that needs inbound
traffic let through the Windows Firewall.
