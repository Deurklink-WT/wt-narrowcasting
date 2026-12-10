#!/usr/bin/env bash
# Haalt de nieuwste versie op en herstart. Maakt eerst een back-up.
set -euo pipefail
cd "$(dirname "$0")"
versie() { grep -m1 -E '^## [0-9]' app/WIJZIGINGEN.md 2>/dev/null | sed -E 's/^## ([0-9.]+).*/\1/'; }
oud="$(versie) ($(git rev-parse --short HEAD))"
./backup.sh
git pull --ff-only
./bouwinfo.sh
docker compose up -d --build
docker image prune -f >/dev/null
nieuw="$(versie) ($(git rev-parse --short HEAD))"
if [ "$oud" = "$nieuw" ]; then
  echo "Er was niets nieuws: versie $nieuw draait opnieuw."
else
  echo "Bijgewerkt van versie $oud naar $nieuw."
  echo "Wat er nieuw is staat in het beheer onder 'Versie en wijzigingen' (link onderaan elke pagina)."
fi
echo "Schermen laden de nieuwe player binnen een minuut vanzelf."
