#!/usr/bin/env bash
# Haalt de nieuwste versie op en herstart. Maakt eerst een back-up.
set -euo pipefail
cd "$(dirname "$0")"
./backup.sh
git pull --ff-only
docker compose up -d --build
docker image prune -f >/dev/null
echo "Bijgewerkt. Schermen laden de nieuwe player binnen een minuut vanzelf."
