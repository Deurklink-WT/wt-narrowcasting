#!/usr/bin/env bash
# Back-up van database en geüploade bestanden naar ./backups (bewaart 14 stuks).
# Zet deze map op de NAS, of kopieer hem daarheen met bijv. rsync.
set -euo pipefail
cd "$(dirname "$0")"
umask 077  # back-ups bevatten wachtwoord-hashes: alleen voor root leesbaar
mkdir -p backups
STAMP=$(date +%Y%m%d-%H%M)
docker compose exec -T db pg_dump -U narrowcast -d narrowcast | gzip > "backups/db-$STAMP.sql.gz"
docker compose exec -T web tar -C /data -czf - media > "backups/media-$STAMP.tar.gz"
ls -1t backups/db-*.sql.gz | tail -n +15 | xargs -r rm --
ls -1t backups/media-*.tar.gz | tail -n +15 | xargs -r rm --
echo "Back-up gemaakt: backups/db-$STAMP.sql.gz en backups/media-$STAMP.tar.gz"
