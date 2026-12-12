# Narrowcasting Wilminktheater

Eigen narrowcastingsysteem voor het Wilminktheater en Muziekcentrum Enschede.
Geen licentiekosten: alles draait op onze eigen server, de schermen openen gewoon een webpagina.

**Wat zit erin (versie 1)**

- **Beheer via de browser** (`/beheer/`): schermen, schermgroepen, content en planning.
- **Content**: afbeeldingen (JPG/PNG), video (MP4), webpagina's, een huisstijl-sjabloon
  (wayfinding/mededeling met foto, kop en informatieregels) en het automatische dagoverzicht.
- **Planning** per item: schermgroepen of losse schermen, van/tot datum, dagen van de week en dagelijks tijdvak.
- **Dagoverzicht uit Yesplan**: wat speelt waar, zaal open, aanvang, pauze, einde (uit het Yesplan-tijdschema).
  Zonder Yesplan-adres en sleutel blijft het overzicht leeg met de melding "Yesplan is nog niet ingesteld".
- **Player per scherm** (`/<schermcode>`, bijv. `/artiesteningang`), staand en liggend. Speelt door als de server even weg is,
  ververst zichzelf elke minuut en meldt zich bij de server (online/offline zichtbaar in beheer).
- **Op afstand verversen**: actie "Player opnieuw laden" bij Schermen.
- **Groepen en rechten**: standaard Techniek, Marketing en Horeca. Per groep vink je aan wat ze in het beheer
  mogen en op welke schermgroepen ze inhoud mogen zetten (Beheer › Gebruikers en groepen › Groepen).
  Alleen een superuser kan iemand superuser maken.
- **Back-up** van database en bestanden met één commando.

- **Automatisch aan/uit**: vink bij een scherm *automatisch aan/uit* aan. Staat er niets gepland, dan gaat het
  scherm uit (via MDC); drie minuten voor het volgende item gaat het weer aan.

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

**De startpagina** van het beheer laat in één oogopslag zien of alles draait: knoppen voor *Nieuwe planning*,
*Bestanden uploaden*, *Agenda* en *Schermen*, meldingen (scherm zonder verbinding, Yesplan-fout, planning die
nergens staat of verlopen is), per scherm wat er nu op staat, en wat het laatst is gewijzigd.

**Zo werkt het beheer** (menu links, van boven naar beneden):

1. **Agenda**: wat staat wanneer op welk scherm, samen met de voorstellingen uit Yesplan.
2. **Planning**: wat speelt waar (schermgroep of los scherm) en wanneer (periode, dagen, dagelijkse tijden).
   Kies hier een slideshow, of één los onderdeel: dagoverzicht, sjabloon, webpagina, RSS, OV-info, afbeelding of video.
3. **Slideshows**: een reeks dia's die na elkaar afspelen. Een dia is een bestand uit Media of een onderdeel uit
   Planning (bijv. het dagoverzicht). Volgorde: slepen aan ☰. Bekijken via *voorbeeld*, inplannen via *nog nergens: inplannen*.
   De lijst laat per slideshow het aantal dia's en de speelduur zien.
4. **Media**: alle afbeeldingen en video's. *Meerdere bestanden uploaden* kan ze meteen in een slideshow zetten;
   bestaande bestanden aanvinken → actie *Toevoegen aan een slideshow*. Filter rechts *Gebruik → Nergens gebruikt*
   laat zien wat je kunt opruimen.
5. **Sjablonen**: de huisstijl-opmaak voor bewegwijzering, mededelingen, menukaarten enz.

Na opslaan staat het binnen een minuut op het scherm. Bovenaan verschijnt op welke schermen het komt, of een
waarschuwing als het op geen enkel scherm komt. In de lijst *Planning* filter je rechts op status: *loopt nu*,
*gepland*, *verlopen*, *uitgezet* of *op geen enkel scherm*.

Tips voor bestanden:
- Staand: 1080 × 1920 pixels. Liggend: 1920 × 1080.
- Video: MP4 met H.264, liefst niet groter dan 1080p. Geluid staat altijd uit.
- Webpagina's: sommige sites weigeren het om in een ander scherm getoond te worden; die blijven dan leeg.

**Bewegwijzering bij voorstellingen** (alleen Marketing; Techniek kan het aanzetten bij Groepen):
- *Bewegwijzering: schermen en pijlen*: per zaal kies je een scherm óf een schermgroep, de pijl naar de zaal,
  eventueel informatieregels (bijv. `Ingang: F`) en een pijl naar de uitgang. Een eigen regel van een scherm gaat
  voor die van zijn groep.
- Daarna komt bij elke voorstelling uit Yesplan de bewegwijzering **vanzelf** op die schermen: naar de zaal van
  1 uur voor aanvang tot het einde (of tot 1 uur erna als er geen uitgang is), naar de uitgang van 10 minuten
  voor tot 30 minuten na het einde. Titel, zaal en tijden komen uit Yesplan, met het sjabloon *Bewegwijzering voorstelling*
  en *Uitgang na de voorstelling*.
- *Bewegwijzering* (de aparte agenda): gestippeld = automatisch en nog niet gecontroleerd, vol = gecontroleerd
  (met naam en tijd), grijs = overgeslagen. Klik op een blok om per scherm af te vinken, over te slaan of aan te
  passen. Aanpassen maakt er een gewoon planning-item van; verwijder je dat, dan staat het automatische voorstel er weer.

**Een nieuw scherm**: Beheer → Schermen → *scherm toevoegen*. Na opslaan staat het player-adres in het scherm.
Dat is kort: het serveradres plus de schermcode, bijv. `http://10.0.1.210/artiesteningang`. Houd de schermcode kort, dan typ je hem
makkelijk met de afstandsbediening. Het oude adres `/player/<schermcode>/` blijft ook werken.

**Gebruikers**: Beheer → Gebruikers → *toevoegen*, en zet de persoon bij Groepen in een groep
(Techniek, Marketing, Horeca of een eigen groep). Wie in een groep zit, kan vanzelf inloggen in het beheer.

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

De menunamen verschillen per model en firmware. Vraagt de URL Launcher om een "web app" in plaats van een
gewone webpagina, vul dan `http://10.0.1.210/tizen/<schermcode>/` in: de server levert dan zelf een klein
Tizen-appje (.wgt) dat de player opent.

Tip: geef het scherm een vast IP-adres (in de router/DHCP) en noteer het in beheer bij het scherm.

**Haperingen zien**: het scherm meldt zelf wat er misgaat (een video die blijft hangen of niet wil starten, een
bestand dat niet laadt, een tijd zonder verbinding, een herstart). Je ziet dat in beheer bij het scherm onder
*Verbinding* (laatste twee weken), in de lijst Schermen (*N× gehaperd*) en op de startpagina. Het scherm speelt
in al die gevallen gewoon door met het volgende onderdeel.

---

## Yesplan koppelen

1. Vraag een **API-sleutel** aan bij de Yesplan-beheerder (een gebruiker met alleen leesrechten is genoeg).
2. Beheer → **Yesplan-instellingen**: vul het Yesplan-adres (bijv. `https://wilminktheater.yesplan.nl`)
   en de sleutel in en sla op.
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

Welke versie er draait staat onderaan elke beheerpagina; de link daar opent *Versie en wijzigingen* met per versie
wat er veranderd is. Dat overzicht staat in `app/WIJZIGINGEN.md`: zet bij elke wijziging bovenaan een nieuwe versie.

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
| Geblokkeerd na te vaak een fout wachtwoord | een kwartier wachten, of `docker compose exec web python manage.py shell -c "from django.core.cache import cache; cache.clear()"` |
| Extra beheerder | `docker compose exec web python manage.py createsuperuser` |

---

## Techniek (voor wie verder bouwt)

- Python 3.12, Django 5.2, PostgreSQL 16, gunicorn, nginx; alles in Docker Compose.
- `app/signage/`: modellen, beheer (`admin.py`), Yesplan-koppeling (`yesplan.py`), player (`static/signage/player.js`).
- Instellingen via `.env` (zie `.env.example`); `install.sh` maakt die aan.
- Tests: `docker compose exec web python manage.py test signage` (`tests.py` en `tests_beheer.py`).
- Startpagina: `startpagina.py`; inlogrem (8 fouten = 15 minuten wachten): `inloggen.py`.
- Meldingen van de schermen (parameter `meld` bij `/api/player/<code>/`, bewaard in de cache): `spelerlog.py`.
- Lokaal zonder Docker: `pip install -r requirements.txt && cd app && python manage.py migrate && python manage.py seed_demo && DJANGO_DEBUG=1 python manage.py runserver` (gebruikt SQLite).
