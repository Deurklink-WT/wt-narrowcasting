/* Narrowcasting WT – lokale buffer (alleen in de Tizen-app)
 *
 * Downloadt foto's en video's één keer naar de opslag van het scherm en geeft daarna het lokale
 * adres terug, zodat het scherm ze niet elke ronde opnieuw bij de server ophaalt en doorspeelt als
 * de server of het netwerk weg is. Eén download tegelijk, zodat het netwerk niet volloopt.
 * Bestanden die niet meer gepland staan, worden na een tijdje weer opgeruimd.
 *
 * In een gewone browser (of de eenvoudige app) bestaat window.tizen.download niet en doet dit niets:
 * dan speelt de player alles gewoon vanaf de server.
 */
(function () {
  'use strict';

  window.WTNC_BUFFER = null;
  var tz = window.tizen;
  if (!window.WTNC_APP || !tz || !tz.download || !tz.filesystem || !window.DownloadRequest && !tz.DownloadRequest) {
    return;
  }

  var OPSLAG = 'wtnc-buffer';
  var PREFIX = 'wt-';
  var MAX_MB = 3000;                    // niet meer dan dit op het scherm bewaren
  var OPRUIMEN_NA_MS = 6 * 3600 * 1000; // niet meer gepland en zo lang niet gebruikt: weg
  var OPNIEUW_NA_MS = 5 * 60 * 1000;    // mislukte download na 5 minuten opnieuw proberen
  var WAAKHOND_MS = 30 * 60 * 1000;     // een download die zo lang duurt, afbreken

  var map = 'wgt-private';
  var lijst = lees() || {};   // pad op de server -> { naam, pad, uri, mb, gebruikt }
  var nodig = {};             // pad -> volledig adres, alles wat nu gepland staat
  var mislukt = {};           // pad -> tijdstip waarop het opnieuw mag
  var bezig = null;
  var klaarVoorDownloads = false;
  var bewaarTimer = null;

  function lees() {
    try { return JSON.parse(window.localStorage.getItem(OPSLAG)); } catch (e) { return null; }
  }
  function bewaar() {
    clearTimeout(bewaarTimer);
    bewaarTimer = null;
    try { window.localStorage.setItem(OPSLAG, JSON.stringify(lijst)); } catch (e) { /* vol */ }
  }
  function bewaarLater() {
    if (!bewaarTimer) { bewaarTimer = setTimeout(bewaar, 60000); }
  }

  // Sleutel = het pad op de server. Bestandsnamen in /media/ zijn uniek (een nieuw bestand krijgt
  // een nieuwe naam), dus hetzelfde pad is hetzelfde bestand.
  function sleutel(src) {
    var m = /^[a-z]+:\/\/[^\/]+(\/[^?#]*)/i.exec(src || '');
    return m ? m[1] : null;
  }

  function bestandsnaam(k) {
    var h = 5381;
    for (var i = 0; i < k.length; i++) { h = ((h * 33) ^ k.charCodeAt(i)) >>> 0; }
    var ext = (/\.([a-z0-9]{2,5})$/i.exec(k) || [, 'bin'])[1].toLowerCase();
    return PREFIX + h.toString(16) + '-' + k.length.toString(16) + '.' + ext;
  }

  function basis(pad) { return String(pad || '').replace(/^.*\//, ''); }

  function totaalMb() {
    var n = 0;
    for (var k in lijst) { if (lijst.hasOwnProperty(k)) { n += lijst[k].mb || 0; } }
    return n;
  }

  /* ---------- bestanden wissen ---------- */

  function wisBestand(volledigPad) {
    if (!volledigPad) { return; }
    try {
      if (tz.filesystem.deleteFile && tz.filesystem.openFile) {  // Tizen 5.0 en nieuwer
        return tz.filesystem.deleteFile(volledigPad, function () {}, function () { wisOud(volledigPad); });
      }
    } catch (e) { /* oude manier proberen */ }
    wisOud(volledigPad);
  }

  function wisOud(volledigPad) {
    try {
      var dir = volledigPad.replace(/\/[^\/]*$/, '');
      tz.filesystem.resolve(dir, function (d) {
        d.deleteFile(volledigPad, function () {}, function () {});
      }, function () {}, 'rw');
    } catch (e) { /* laat maar staan */ }
  }

  function verwijder(k) {
    var e = lijst[k];
    delete lijst[k];
    bewaar();
    if (e) { wisBestand(e.pad); }
  }

  // Bij het opstarten: losse bestanden die niet in de lijst staan (bijv. een download die
  // halverwege werd onderbroken door uitzetten) weghalen.
  function ruimWezenOp(klaar) {
    var bekend = {};
    for (var k in lijst) { if (lijst.hasOwnProperty(k)) { bekend[basis(lijst[k].pad)] = true; } }
    var afgerond = false;
    function verder() { if (!afgerond) { afgerond = true; klaar(); } }
    setTimeout(verder, 10000);
    try {
      tz.filesystem.resolve(map, function (dir) {
        dir.listFiles(function (files) {
          for (var i = 0; i < files.length; i++) {
            var f = files[i];
            if (f.isFile && f.name.indexOf(PREFIX) === 0 && !bekend[f.name]) {
              try { dir.deleteFile(f.fullPath, function () {}, function () {}); } catch (e) { /* laat staan */ }
            }
          }
          verder();
        }, verder);
      }, verder, 'rw');
    } catch (e) { verder(); }
  }

  /* ---------- downloaden ---------- */

  function opruimen() {
    var nu = Date.now();
    var k;
    for (k in lijst) {
      if (lijst.hasOwnProperty(k) && !nodig[k] && nu - (lijst[k].gebruikt || 0) > OPRUIMEN_NA_MS) { verwijder(k); }
    }
    if (totaalMb() > MAX_MB) {  // te vol: alles wat niet gepland staat meteen weg
      for (k in lijst) { if (lijst.hasOwnProperty(k) && !nodig[k]) { verwijder(k); } }
    }
  }

  function volgende() {
    if (bezig || !klaarVoorDownloads) { return; }
    if (totaalMb() > MAX_MB) { return; }
    var nu = Date.now();
    var k = null;
    for (var p in nodig) {
      if (nodig.hasOwnProperty(p) && !lijst[p] && !(mislukt[p] > nu)) { k = p; break; }
    }
    if (!k) { return; }
    download(k, nodig[k]);
  }

  function download(k, src) {
    bezig = k;
    var grootte = 0;
    var klaar = false;
    var id = null;
    var waakhond = setTimeout(function () {
      try { if (id !== null) { tz.download.cancel(id); } } catch (e) { /* al weg */ }
      fout();
    }, WAAKHOND_MS);

    function afronden() {
      clearTimeout(waakhond);
      bezig = null;
      setTimeout(volgende, 1000);
    }
    function fout() {
      if (klaar) { return; }
      klaar = true;
      mislukt[k] = Date.now() + OPNIEUW_NA_MS;
      afronden();
    }
    var luisteraar = {
      onprogress: function (i, ontvangen, totaal) { grootte = totaal || ontvangen || grootte; },
      onpaused: function () {},
      oncanceled: fout,
      onfailed: fout,
      oncompleted: function (i, volledigPad) {
        if (klaar) { return; }
        klaar = true;
        if (!nodig[k]) {           // intussen niet meer nodig
          wisBestand(volledigPad);
        } else {
          var pad = String(volledigPad);
          lijst[k] = {
            naam: basis(pad),
            pad: pad,
            uri: /^[a-z]+:/i.test(pad) ? pad : 'file://' + pad,
            mb: Math.round(grootte / 1048576 * 10) / 10,
            gebruikt: Date.now()
          };
          bewaar();
        }
        afronden();
      }
    };
    var Req = tz.DownloadRequest || window.DownloadRequest;
    try {
      id = tz.download.start(new Req(src, map, bestandsnaam(k)), luisteraar);
    } catch (e) {
      // Sommige toestellen accepteren 'wgt-private' niet als doelmap; dan de downloadmap gebruiken.
      if (map !== 'downloads') {
        map = 'downloads';
        try { id = tz.download.start(new Req(src, map, bestandsnaam(k)), luisteraar); return; } catch (e2) { /* fout */ }
      }
      fout();
    }
  }

  /* ---------- voor de player ---------- */

  window.WTNC_BUFFER = {
    // Lokaal adres van een bestand, of null als het (nog) niet op het scherm staat.
    lokaal: function (src) {
      var k = sleutel(src);
      var e = k && lijst[k];
      if (!e) { return null; }
      e.gebruikt = Date.now();
      bewaarLater();
      return e.uri;
    },
    // Een lokaal bestand speelde niet af (weg of kapot): vergeten en opnieuw downloaden.
    kapot: function (src) {
      var k = sleutel(src);
      if (k && lijst[k]) {
        verwijder(k);
        // Niet meteen opnieuw: is het bestand zelf onbruikbaar, dan niet blijven downloaden.
        mislukt[k] = Date.now() + 30 * 60 * 1000;
      }
    },
    // Alle bestanden die nu gepland staan; ontbrekende worden gedownload.
    bijwerken: function (bronnen) {
      nodig = {};
      for (var i = 0; i < bronnen.length; i++) {
        var k = sleutel(bronnen[i]);
        if (k) { nodig[k] = bronnen[i]; }
      }
      opruimen();
      volgende();
    },
    // Voor het beheer: 'klaar/nodig/MB'
    status: function () {
      var n = 0, klaar = 0;
      for (var k in nodig) { if (nodig.hasOwnProperty(k)) { n++; if (lijst[k]) { klaar++; } } }
      return klaar + '/' + n + '/' + Math.round(totaalMb());
    }
  };

  ruimWezenOp(function () { klaarVoorDownloads = true; volgende(); });
})();
