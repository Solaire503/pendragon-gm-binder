#!/bin/bash
# Install as ~/backup-binder.sh for the existing 03:00 UTC cron job.
set -euo pipefail
umask 077
exec >> "$HOME/backup-binder.log" 2>&1
echo "── $(date -Iseconds) ── backup start"
work=$(mktemp -d)
trap 'result=$?; rm -rf -- "$work"; if ((result)); then echo "Backup failed ($result)"; fi' EXIT
name="pendragon-backup-$(date -u +%F).tar.gz"
remote=gdrive:pendragon-backups
python3 "$HOME/pendragon/scripts/backup_binder.py" "$work/$name"
rclone copy "$work/$name" "$remote/" --checksum --log-level INFO
rclone check "$work" "$remote/" --one-way --include "/$name"
# Only prune dated Binder snapshots after a verified upload.
rclone delete "$remote/" --min-age 30d --include '/pendragon-backup-????-??-??.tar.gz' --log-level INFO
echo "── $(date -Iseconds) ── backup ok"
