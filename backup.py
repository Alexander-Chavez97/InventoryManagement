#!/usr/bin/env python3
"""
backup.py — Postgres + media backups for the Inventory Management System.
Run on a schedule (cron, systemd timer, etc.). Requires Docker + the
Compose plugin on PATH, and must be run from (or point at) the project
directory containing docker-compose.yml.

`--offsite` also uploads the new files to Cloudflare R2 (rclone remote `r2`,
see infra/README.md). The nightly task passes it; the pre-deploy backup in
infra/deploy.ps1 doesn't, so an R2 outage can never block a deploy.

`--ping <url>` reports the result to a Healthchecks.io check (success, or
<url>/fail), so a failed or skipped night emails someone. The URL lives in
the scheduled task's arguments, not in git.
"""

import shutil
import subprocess
import sys
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent  # the folder this script lives in
BACKUP_DIR = PROJECT_DIR / "backup"  # matches the ./backup:/backups bind mount in docker-compose.yml
RETENTION_DAYS = 30
OFFSITE_REMOTE = "r2:novastar-backups/ims/"  # R2 lifecycle + bucket lock rules apply to this prefix


def run(cmd):
    result = subprocess.run(cmd, cwd=PROJECT_DIR)
    if result.returncode != 0:
        raise RuntimeError(f"command failed ({result.returncode}): {' '.join(cmd)}")


def ping(suffix=""):
    """Report to Healthchecks.io when run with --ping <url>; a failed ping never fails the backup."""
    if "--ping" not in sys.argv:
        return
    try:
        url = sys.argv[sys.argv.index("--ping") + 1]
        urllib.request.urlopen(url + suffix, timeout=10)
    except Exception:
        pass


def main():
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    try:
        # Database dump — pg_dump writes directly into the bind-mounted
        # /backups folder inside the db container (same trick as before:
        # no host-side stdout redirection to worry about).
        run([
            "docker", "compose", "exec", "-T",
            "-e", f"BACKUP_TS={timestamp}",
            "db", "sh", "-c",
            'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -f "/backups/db_${BACKUP_TS}.sql"',
        ])

        # Media photos — tar'd inside the web container, same bind mount.
        run([
            "docker", "compose", "exec", "-T",
            "-e", f"BACKUP_TS={timestamp}",
            "web", "sh", "-c",
            'tar czf "/backups/media_${BACKUP_TS}.tar.gz" -C /app/mediafiles .',
        ])

        # Off-site copy. A failure here exits 1 so the nightly task shows it.
        if "--offsite" in sys.argv:
            # Task Scheduler's PATH can miss winget's Links folder, so fall back to it.
            rclone = shutil.which("rclone") or str(Path.home() / "AppData/Local/Microsoft/WinGet/Links/rclone.exe")
            for name in (f"db_{timestamp}.sql", f"media_{timestamp}.tar.gz"):
                run([rclone, "copy", str(BACKUP_DIR / name), OFFSITE_REMOTE])

        # Retention cleanup.
        cutoff = datetime.now() - timedelta(days=RETENTION_DAYS)
        removed = 0
        for f in BACKUP_DIR.iterdir():
            if f.is_file() and datetime.fromtimestamp(f.stat().st_mtime) < cutoff:
                f.unlink()
                removed += 1

        print(f"{datetime.now().isoformat()} Backup succeeded: {timestamp} (removed {removed} old file(s))")
        ping()

    except Exception as exc:
        print(f"{datetime.now().isoformat()} BACKUP FAILED: {exc}", file=sys.stderr)
        ping("/fail")
        sys.exit(1)


if __name__ == "__main__":
    main()