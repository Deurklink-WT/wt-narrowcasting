#!/bin/zsh
# Dubbelklik om de belastingtest vanaf deze Mac te starten.
cd "$(dirname "$0")"
PY=python3
[ -x ../.venv/bin/python ] && PY=../.venv/bin/python

echo "Belastingtest narrowcasting"
echo "---------------------------"
echo "Zorg dat op de server de testschermen klaarstaan en (liefst) de servermeter draait (zie LEESMIJ.md)."
echo ""
read "SERVER?Adres van de server [10.0.1.210]: "
read "AANTAL?Aantal nep-schermen [60]: "
read "MINUTEN?Hoe lang, in minuten [10]: "
echo "Cache: wat onthoudt een scherm?"
echo "  1 = foto's wel, video elke ronde opnieuw ophalen (zoals een gewone browser)  [standaard]"
echo "  2 = niets, alles steeds opnieuw (zwaarste geval)"
echo "  3 = alles (lichtste geval)"
read "KEUZE?Keuze [1]: "
case "$KEUZE" in 2) CACHE=niets ;; 3) CACHE=alles ;; *) CACHE=fotos ;; esac
read "SPREIDING?Allemaal tegelijk starten (Enter) of verspreid over hoeveel seconden? [0]: "

echo ""
"$PY" belastingtest.py --server "${SERVER:-10.0.1.210}" --aantal "${AANTAL:-60}" --minuten "${MINUTEN:-10}" \
  --cache "$CACHE" --spreiding "${SPREIDING:-0}"
echo ""
read "?Klaar. Druk op Enter om dit venster te sluiten."
