# Belastingtest narrowcasting

Met deze test doe je alsof er 60 schermen tegelijk aan de server hangen. Elk nep-scherm doet
precies wat een echt Samsung-scherm doet: het opent zijn pagina, vraagt elke 20 seconden de
planning op en speelt een slideshow af met 4 foto's en 1 video (die het allemaal echt downloadt).
Ondertussen zie je in een dashboard wat dat doet met het netwerk en de server.

Er zijn drie onderdelen:

| Onderdeel | Waar | Wat het doet |
|---|---|---|
| testschermen klaarzetten | op de server | maakt groep *Belastingtest* met 60 nep-schermen, 4 testfoto's, een testvideo van 30 s en een slideshow |
| servermeter | op de server | meet processor, geheugen, netwerk en de zwaarste programma's |
| belastingtest | op de Mac | speelt de 60 schermen na en toont het dashboard |

Echte schermen merken niets: de testslideshow staat alleen op de groep *Belastingtest*.
De app zelf wordt niet aangepast; het testcommando staat alleen tijdelijk in de draaiende container.

## 1. Op de server: testschermen klaarzetten

Log in op de LXC *narrowcast* (via de Proxmox-console of `ssh root@10.0.1.210`) en typ:

```
cd /opt/wt-narrowcasting
git fetch origin belastingtest
git show origin/belastingtest:belastingtest/server.sh | bash -s opzetten
```

Dat duurt ongeveer een halve minuut (de testvideo wordt gemaakt). Je krijgt een lijstje met de
bestanden en hoeveel MB één rondje slideshow per scherm kost.

Andere aantallen of je eigen video kan ook:
`... | bash -s opzetten --aantal 30` of `... | bash -s opzetten --video /pad/naar/film.mp4`
(het pad moet dan wel binnen de container bestaan).

## 2. Op de server: servermeter starten (aanrader)

In een tweede venster op de server:

```
cd /opt/wt-narrowcasting
git show origin/belastingtest:belastingtest/server.sh | bash -s meten
```

Laat dit venster open tijdens de test. Je ziet elke 2 seconden een regel met processor,
geheugen en netwerk. Het dashboard op de Mac haalt deze cijfers op via poort 8766.

## 3. Op de Mac: test starten

Dubbelklik **Belastingtest starten.command**. Het vraagt:

- het adres van de server (Enter = 10.0.1.210);
- hoeveel nep-schermen (Enter = 60);
- hoe lang (Enter = 10 minuten);
- wat een scherm onthoudt (cache):
  1. foto's wel, de video elke ronde opnieuw: zo gedraagt een gewone schermbrowser zich meestal;
  2. niets: het zwaarste geval;
  3. alles: het lichtste geval (alleen de planning wordt nog opgevraagd);
- allemaal tegelijk starten of verspreid. Tegelijk is het zwaarst: zo gaat het 's ochtends
  als alle schermen tegelijk aangaan, of na een stroomstoring.

De browser opent het dashboard (http://127.0.0.1:8765). Na afloop (of als je eerder stopt met
Ctrl+C) komt er een verslag in de map **resultaten**: een HTML-pagina met dezelfde grafieken en een
CSV-bestand dat je in Excel kunt openen.

## Hoe lees je het dashboard?

Bovenaan staat een **oordeel in gewone taal** met groene, oranje of rode stippen.

| Cijfer | Wat het betekent | Goed | Opletten |
|---|---|---|---|
| Netwerk (Mbit/s) | hoeveel data er over de lijn gaat | onder 500 | boven 850: een 1 Gbit-lijn zit vol |
| Planning 95% (ms) | hoe snel de server antwoordt op "wat moet ik tonen?" | onder 500 ms | boven 2000 ms |
| Video ophalen (s) | hoe lang het duurt om de video binnen te halen | een paar seconden | start later dan 15 s: een echt scherm slaat de video dan over |
| Processor server (%) | hoe hard de server werkt | onder 60% | boven 85% |
| Fouten | verzoeken die mislukten | 0 | alles boven 0 |

Wat je zult zien: elke keer als de slideshow bij de video is, gaat de netwerkgrafiek omhoog. Bij
"allemaal tegelijk" en cache 1 haalt elk scherm elke ronde ~28 MB op. Bij 60 schermen is dat
ongeveer 1,7 GB per ronde van zo'n 62 seconden, dus gemiddeld rond de 220 Mbit/s met pieken
tot wat de lijn aankan. De planning zelf is maar een paar kB per keer en kost bijna niets.

Goed om te weten:

- De nep-schermen downloaden een video op volle snelheid. Een echt scherm doet dat soms rustiger,
  dus de pieken in deze test zijn eerder te hoog dan te laag.
- Alle 60 nep-schermen komen van één Mac. Die Mac (en zijn netwerkkabel, meestal 1 Gbit) is dan
  zelf een flessenhals. Lukt de test niet zoals je verwacht, kijk dan ook naar het netwerk van de Mac.
- Draai de test liever niet tijdens een voorstelling: hij trekt echt aan het netwerk.

## 4. Opruimen

Op de server:

```
cd /opt/wt-narrowcasting
git show origin/belastingtest:belastingtest/server.sh | bash -s opruimen
```

Dat haalt de 60 testschermen, de groep, de slideshow en de testbestanden weg, en verder niets.
De servermeter stop je met Ctrl+C. Wordt de app intussen bijgewerkt (`./update.sh`), dan
zet `server.sh` het testcommando bij de volgende stap vanzelf weer klaar.

## Geen servercijfers in het dashboard?

Dan kan de Mac poort 8766 van de server niet bereiken (bijvoorbeeld door een firewall). De test
werkt gewoon door; lees de servercijfers dan af in het venster van de servermeter, of in Proxmox
bij de LXC *narrowcast* onder **Summary** (CPU, geheugen, netwerk).

## Ook op de Mac zelf te proberen

Zodra deze onderdelen in de lokale testversie zitten: zet de testschermen klaar met
`.venv/bin/python app/manage.py belastingtest opzetten` (vanuit de map wt-narrowcasting) en kies
als serveradres `127.0.0.1`. Lokaal draait geen nginx en geen echte server, dus de cijfers zeggen
weinig over de echte installatie. Opruimen: `.venv/bin/python app/manage.py belastingtest opruimen`.
