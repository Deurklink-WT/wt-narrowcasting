#!/usr/bin/env bash
# Legt vast welke code er geïnstalleerd wordt (commit, tak, datum) in app/bouwinfo.json.
# Wordt aangeroepen door install.sh en update.sh; het beheer toont dit bij "Versie en wijzigingen".
set -euo pipefail
cd "$(dirname "$0")"
commit=$(git rev-parse --short HEAD 2>/dev/null || echo "")
tak=$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo "")
commitdatum=$(git log -1 --format=%cd --date=format:'%Y-%m-%d %H:%M' 2>/dev/null || echo "")
nu=$(date '+%Y-%m-%d %H:%M')
cat > app/bouwinfo.json <<JSON
{"commit": "$commit", "tak": "$tak", "commitdatum": "$commitdatum", "geinstalleerd": "$nu"}
JSON
