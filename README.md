# Narrowcasting Wilminktheater

Eigen narrowcastingsysteem voor het Wilminktheater en Muziekcentrum Enschede.
Geen licentiekosten: alles draait op onze eigen server, de schermen openen gewoon een webpagina.

**Wat zit erin (versie 1)**

- **Beheer via de browser** (`/beheer/`): schermen, schermgroepen, content en planning.
- **Content**: afbeeldingen (JPG/PNG), video (MP4), webpagina's, een huisstijl-sjabloon
  (wayfinding/mededeling met foto, kop en informatieregels) en het automatische dagoverzicht.
- **Planning** per item: schermgroepen of losse schermen, van/tot datum, dagen van de week en dagelijks tijdvak.
- **Dagoverzicht uit Yesplan**: wat speelt waar, zaal open, aanvang, einde pauze, einde.
  Staat in **demo-modus** met voorbeelddata tot de Yesplan-sleutel is ingevuld.
- **Player per scherm** (`/<schermcode>`, bijv. `/artiesteningang`), staand en liggend. Speelt door als de server even weg is,
  ververst zichzelf elke minuut en meldt zich bij de server (online/offline zichtbaar in beheer).
- **Op afstand verversen**: actie "Player opnieuw laden" bij Schermen.
- **Rollen**: Techniek, Marketing, Horeca, Publieksservice. Horeca en Publieksservice zien en vullen alleen
  de schermgroepen waar hun afdeling bij staat.
- **Back-up** van database en bestanden met één commando.

- **Automatisch aan/uit**: vink bij een scherm *automatisch aan/uit* aan. Staat er niets gepland, dan gaat het
  scherm uit (via MDC); drie minuten voor het volgende item gaat het weer aan.

- **Algemeen scherm**: Beheer → **Algemeen scherm**. Kies wat een scherm toont als er niets gepland staat,
  of als de server langer dan een in te stellen tijd (standaard 30 minuten) onbereikbaar is. Per schermgroep
  kun je een ander algemeen scherm kiezen. Zie "Algemeen scherm" hieronder.

Nog niet in deze versie (staat op de lijst): meer sjablonen.

---

## Installeren (eenmalig)

Op de server `narrowcast` (Debian 12 met Docker, nu 10.0.1.210). Log in als root via de Proxmox-console of SSH.

**1. Code ophalen**

```bash
apt install -y git
cd /opt
git clone https://github.com/Deurklink-WT/wt-narrowcasting.git
cd wt-narrowcasting
```

Omdat de repository privé is, vraagt git om een gebruikersnaam en wachtwoord.
Gebruikersnaam: `Deurklink-WT`. Wachtwoord: een **token**, geen gewoon wachtwoord. Zo maak je dat:
GitHub → je profielfoto → Settings → Developer settings → Personal access tokens → Fine-grained tokens →
Generate new token → Repository access: alleen `wt-narrowcasting` → Permissions: Contents = Read-only → Generate.
Plak het token als wachtwoord. Laat git het onthouden met `git config --global credential.helper store`
(eenmaal invoeren is dan genoeg).

**2. Installeren en starten**

```bash
./install.sh
```

Het script maakt zelf wachtwoorden aan, bouwt alles, start het en vraagt je om een
gebruikersnaam en wachtwoord voor je eigen beheeraccount. Aan het eind staan de adressen op het scherm.

**3. Openen**

- Beheer: `http://10.0.1.210/beheer/`
- Player artiesteningang (staand): `http://10.0.1.210/artiesteningang`
- Player testscherm (liggend): `http://10.0.1.210/testscherm`

Je kunt de player-adressen ook gewoon op je laptop openen om te kijken.

De server start na een herstart van de container of Proxmox vanzelf weer op.

---

## Dagelijks gebruik

**Zo werkt het beheer** (menu links, van boven naar beneden):

1. **Agenda**: wat staat wanneer op welk scherm, samen met de voorstellingen uit Yesplan.
2. **Planning**: wat speelt waar (schermgroep of los scherm) en wanneer (periode, dagen, dagelijkse tijden).
   Kies hier een slideshow, of één los onderdeel: dagoverzicht, sjabloon, webpagina, RSS, OV-info, afbeelding of video.
3. **Slideshows**: een reeks dia's die na elkaar afspelen. Een dia is een bestand uit Media of een onderdeel uit
   Planning (bijv. het dagoverzicht). Volgorde: slepen aan ☰. Bekijken via *voorbeeld*, inplannen via *nog nergens: inplannen*.
4. **Media**: alle afbeeldingen en video's. *Meerdere bestanden uploaden* kan ze meteen in een slideshow zetten;
   bestaande bestanden aanvinken → actie *Toevoegen aan een slideshow*.
5. **Sjablonen**: de huisstijl-opmaak voor bewegwijzering, mededelingen, menukaarten enz.

Na opslaan staat het binnen een minuut op het scherm.

Tips voor bestanden:
- Staand: 1080 × 1920 pixels. Liggend: 1920 × 1080.
- Video: MP4 met H.264, liefst niet groter dan 1080p. Geluid staat altijd uit.
- Webpagina's: sommige sites weigeren het om in een ander scherm getoond te worden; die blijven dan leeg.

**Een nieuw scherm**: Beheer → Schermen → *scherm toevoegen*. Na opslaan staat het player-adres in het scherm.
Dat is kort: het serveradres plus de schermcode, bijv. `http://10.0.1.210/artiesteningang`. Houd de schermcode kort, dan typ je hem
makkelijk met de afstandsbediening. Het oude adres `/player/<schermcode>/` blijft ook werken.

**Gebruikers**: Beheer → Gebruikers → *toevoegen*. Vink *Stafstatus* aan (anders kan iemand niet inloggen)
en zet de persoon in één groep: Techniek, Marketing, Horeca of Publieksservice.
Bij Schermgroepen stel je in welke afdeling content op die groep mag zetten.

---

## Samsung-scherm koppelen

Het scherm moet in hetzelfde netwerk zitten als de server.

1. Afstandsbediening: **Menu → Systeem → Spelen via** (Play via) → kies **URL Launcher**
   (op nieuwere modellen heet dit soms **Custom App**).
2. Ga naar **Home → URL Launcher** (of *App Management*) en vul het player-adres in,
   bijvoorbeeld `http://10.0.1.210/artiesteningang`.
3. Staand ophangen: zet de beeldrotatie in het scherm-menu op staand
   (Menu → Onscreen Display → Rotation). Lukt dat niet met URL Launcher, zet dan in beheer
   bij het scherm *beeld draaien* op 90°.

De menunamen verschillen per model en firmware.

Tip: geef het scherm een vast IP-adres (in de router/DHCP) en noteer het in beheer bij het scherm.

### Tizen-app met lokale buffer (aanbevolen)

Met alleen het webadres haalt het scherm foto's en video's steeds opnieuw bij de server op. Met de
**Tizen-app** downloadt het scherm elk bestand één keer naar zijn eigen opslag en speelt het daarna lokaal af.
Dat scheelt bijna al het netwerkverkeer, en het scherm speelt door als de server of het netwerk weg is,
ook na uit- en aanzetten.

**Installeren via URL Launcher (zo werkt het op de QB24C en QB43C):**

1. Zorg dat het scherm in beheer bestaat. Bij het scherm staat onder *Schermpagina* het adres bij
   **Tizen-app (lokale buffer)**, bijvoorbeeld `http://10.0.1.210/tizen/artiesteningang/`.
2. Op het scherm: **Home → URL Launcher-instellingen** (of *App Management*) → **Webapp-adres** /
   **Install Web App**, en vul dat adres in, mét `/tizen/` erin en de schuine streep aan het eind.
3. Het scherm downloadt de app (`sssp_config.xml` + `sssp_dl.wgt`) en start hem. Je ziet eerst kort
   "Narrowcasting Wilminktheater – Verbinden met …", daarna de planning.
4. In beheer zie je bij het scherm onder **speler en buffer** bijvoorbeeld
   "Tizen-app 10 · buffer 4 van 4 bestanden, 230 MB". Staat er "browser", dan draait het scherm nog
   het gewone webadres.

**Goed om te weten**

- Nieuwe player-versies komen vanzelf binnen; de app zelf hoef je niet opnieuw te installeren. Alleen als de
  app zelf verandert, verhogen we het versienummer en installeert URL Launcher hem bij de volgende start opnieuw.
- Een nieuw of gewijzigd bestand speelt de eerste ronde nog vanaf de server, intussen downloadt het scherm het
  op de achtergrond (één bestand tegelijk). Daarna komt het uit de buffer.
- Bestanden die niet meer gepland staan, ruimt het scherm na zes uur zelf op. De buffer is begrensd op 3 GB.
- Werkt de app op een scherm niet goed, dan is de oude, eenvoudige app (die alleen de webpagina opent) er nog:
  `http://10.0.1.210/tizen/artiesteningang/eenvoudig/`. Of vul gewoon weer het gewone webadres in.
- **Via USB** (scherm zonder netwerk naar de server tijdens installeren): maak op een USB-stick een map `SSSP`,
  zet daarin `sssp_config.xml` (van `…/tizen/<schermcode>/sssp_config.xml`) en `sssp_dl.wgt` (link
  *app downloaden voor USB* bij het scherm) en kies op het scherm **URL Launcher → Install from USB device**.
  Samsung noemt dit alleen voor oudere Tizen-versies; op de QBC-modellen (Tizen 7) is de URL Launcher-route
  de zekere.
- Het serveradres zit in de app. Krijgt de server een ander adres, installeer de app dan opnieuw vanaf het
  nieuwe adres.

### Algemeen scherm

Beheer → **Algemeen scherm**:

- **Algemeen scherm**: een item uit Planning, bijvoorbeeld een slideshow in de huisstijl. De eigen planning
  van dat item telt hier niet; het hoeft ook nergens ingepland te staan.
- **Tonen als er niets gepland staat**: in plaats van een zwart scherm. (Met *automatisch aan/uit* gaat het
  scherm dan nog steeds uit.)
- **Tonen na zoveel minuten zonder server**: daarna toont het scherm het algemene scherm in plaats van de
  laatst bekende planning, die dan verouderd kan zijn. 0 = nooit, gewoon doorspelen.

Bij een schermgroep kun je onder **eigen algemeen scherm** iets anders kiezen, bijvoorbeeld de menukaart bij de bar.
Het algemene scherm werkt met de Tizen-app en met het gewone webadres. Met de Tizen-app staan ook de bestanden
van het algemene scherm in de buffer, zodat het ook zonder server te zien is.

---

## Yesplan koppelen

1. Vraag een **API-sleutel** aan bij de Yesplan-beheerder (een gebruiker met alleen leesrechten is genoeg).
2. Beheer → **Yesplan-instellingen**: vul het Yesplan-adres (bijv. `https://wilminktheater.yesplan.nl`)
   en de sleutel in, zet **demo-modus uit** en sla op.
3. Klik op **Yesplan-velden zoeken**. Je ziet de ruwe Yesplan-data van vandaag. Zoek de velden voor
   *zaal open* en *einde pauze* (bij `customdata_first_event`, het `keyword`) en vul die sleutelwoorden in.
4. Met *Alleen deze zalen* en *Overslaan* filter je opbouw, repetities en opties eruit.

Als Yesplan even niet bereikbaar is, blijft het laatst bekende overzicht staan en zie je de fout bij de instellingen.

---

## Bijwerken naar een nieuwe versie

```bash
cd /opt/wt-narrowcasting
./update.sh
```

Dit maakt eerst een back-up, haalt de nieuwe versie op en herstart. De schermen laden de nieuwe player vanzelf.

## Back-up

```bash
cd /opt/wt-narrowcasting
./backup.sh
```

Schrijft de database en alle geüploade bestanden naar de map `backups/` (de laatste 14 blijven bewaard).
Automatisch elke nacht om 03:00 (en kopiëren naar de NAS kan erachter):

```bash
(crontab -l 2>/dev/null; echo "0 3 * * * /opt/wt-narrowcasting/backup.sh >/var/log/narrowcast-backup.log 2>&1") | crontab -
```

**Terugzetten** (alleen bij nood):

```bash
gunzip -c backups/db-JJJJMMDD-UUMM.sql.gz | docker compose exec -T db psql -U narrowcast -d narrowcast
docker compose exec -T web tar -C /data -xzf - < backups/media-JJJJMMDD-UUMM.tar.gz
```

## Handige commando's

| Wat | Commando |
|---|---|
| Status bekijken | `docker compose ps` |
| Logboek bekijken | `docker compose logs -f --tail=100 web` |
| Alles herstarten | `docker compose restart` |
| Stoppen | `docker compose down` (data blijft bewaard) |
| Wachtwoord vergeten | `docker compose exec web python manage.py changepassword <naam>` |
| Extra beheerder | `docker compose exec web python manage.py createsuperuser` |

---

## Techniek (voor wie verder bouwt)

- Python 3.12, Django 5.2, PostgreSQL 16, gunicorn, nginx; alles in Docker Compose.
- `app/signage/`: modellen, beheer (`admin.py`), Yesplan-koppeling (`yesplan.py`), player (`static/signage/player.js`).
- Instellingen via `.env` (zie `.env.example`); `install.sh` maakt die aan.
- Tests: `docker compose exec web python manage.py test signage`.
- Lokaal zonder Docker: `pip install -r requirements.txt && cd app && python manage.py migrate && python manage.py seed_demo && DJANGO_DEBUG=1 python manage.py runserver` (gebruikt SQLite).
