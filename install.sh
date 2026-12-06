#!/usr/bin/env bash
# Installeert of start het narrowcastingsysteem. Veilig om opnieuw te draaien.
set -euo pipefail
cd "$(dirname "$0")"

say() { printf '\n\033[1;35m==> %s\033[0m\n' "$*"; }

if ! command -v docker >/dev/null 2>&1; then
  say "Docker ontbreekt, ik installeer het nu"
  curl -fsSL https://get.docker.com | sh
fi
if ! docker compose version >/dev/null 2>&1; then
  echo "Docker Compose (plugin) ontbreekt. Installeer met: apt install docker-compose-plugin" >&2
  exit 1
fi

if [ ! -f .env ]; then
  say "Instellingenbestand .env aanmaken met nieuwe wachtwoorden"
  rnd() { tr -dc 'A-Za-z0-9' </dev/urandom | head -c "$1"; }
  sed -e "s/^DJANGO_SECRET_KEY=.*/DJANGO_SECRET_KEY=$(rnd 50)/" \
      -e "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$(rnd 32)/" \
      .env.example > .env
  chmod 600 .env
fi

say "Bouwen en starten (de eerste keer duurt dit een paar minuten)"
docker compose up -d --build

say "Wachten tot de server klaar is"
for i in $(seq 1 60); do
  if docker compose exec -T web python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/gezond/', timeout=3)" >/dev/null 2>&1; then
    break
  fi
  sleep 2
done

if ! docker compose exec -T web python manage.py shell -c "from django.contrib.auth.models import User; import sys; sys.exit(0 if User.objects.filter(is_superuser=True).exists() else 1)" >/dev/null 2>&1; then
  say "Maak nu je eigen beheeraccount aan"
  docker compose exec web python manage.py createsuperuser
fi

IP=$(hostname -I 2>/dev/null | awk '{print $1}')
PORT=$(grep -E '^HTTP_PORT=' .env | cut -d= -f2)
[ -n "${PORT:-}" ] && [ "$PORT" != "80" ] && IP="$IP:$PORT"
say "Klaar!"
echo "  Beheer:                 http://$IP/beheer/"
echo "  Player artiesteningang: http://$IP/player/artiesteningang/"
echo "  Player testscherm:      http://$IP/player/testscherm/"
