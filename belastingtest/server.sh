#!/usr/bin/env bash
# Belastingtest – hulpje voor op de server (LXC 'narrowcast'). Verandert niets aan de app zelf:
# het testcommando wordt alleen tijdelijk in de draaiende container gezet.
#
# Gebruik, als root op de server:
#   cd /opt/wt-narrowcasting
#   git fetch origin belastingtest
#   git show origin/belastingtest:belastingtest/server.sh | bash -s opzetten   # 60 testschermen klaarzetten
#   git show origin/belastingtest:belastingtest/server.sh | bash -s meten      # servermeter (open laten tijdens de test)
#   git show origin/belastingtest:belastingtest/server.sh | bash -s opruimen   # alles weer weg
#   git show origin/belastingtest:belastingtest/server.sh | bash -s status
#
# Extra opties gaan door naar het testcommando, bijv:  ... | bash -s opzetten --aantal 30
set -euo pipefail
cd "${NARROWCAST_DIR:-/opt/wt-narrowcasting}"

TAK="${BELASTINGTEST_TAK:-origin/belastingtest}"
DOEL=/app/signage/management/commands/belastingtest.py
ACTIE="${1:-}"
shift || true

zet_commando_klaar() {
  git fetch -q origin belastingtest
  git show "$TAK:app/signage/management/commands/belastingtest.py" > /tmp/belastingtest_cmd.py
  docker compose cp /tmp/belastingtest_cmd.py "web:$DOEL" >/dev/null
}

case "$ACTIE" in
  opzetten|opruimen|status)
    zet_commando_klaar
    docker compose exec -T web python manage.py belastingtest "$ACTIE" "$@"
    ;;
  meten)
    if ! command -v python3 >/dev/null; then
      echo "python3 ontbreekt op deze server. Installeer het eenmalig met:  apt install -y python3"
      exit 1
    fi
    git fetch -q origin belastingtest
    git show "$TAK:belastingtest/servermonitor.py" > /tmp/servermonitor.py
    exec python3 /tmp/servermonitor.py "$@"
    ;;
  *)
    echo "Gebruik: ... | bash -s opzetten | meten | opruimen | status"
    exit 1
    ;;
esac
