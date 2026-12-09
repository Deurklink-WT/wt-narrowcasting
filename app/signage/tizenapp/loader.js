/* Narrowcasting WT – opstarter van de Tizen-app
 *
 * Haalt de player-code bij de server op, bewaart die op het scherm en start hem.
 * Is de server er niet, dan start hij de laatst bewaarde versie. Zo komt een nieuwe
 * player-versie vanzelf binnen en start het scherm ook zonder netwerk op.
 * De instellingen (server en schermcode) staan in instellingen.js.
 */
(function () {
  'use strict';

  var A = window.WTNC_APP || {};
  var KEY = 'wtnc-app:bundel:' + A.scherm;
  var tekst = document.getElementById('wt-wacht-tekst');
  var gestart = false;

  function melding(t) { if (tekst) { tekst.textContent = t; } }

  function bewaarde() {
    try { return JSON.parse(window.localStorage.getItem(KEY)); } catch (e) { return null; }
  }

  function bewaar(b) {
    try { window.localStorage.setItem(KEY, JSON.stringify(b)); } catch (e) { /* opslag vol: dan niet */ }
  }

  function haal(ok, fout) {
    var xhr = new XMLHttpRequest();
    xhr.open('GET', A.server + '/api/app/' + encodeURIComponent(A.scherm) + '/', true);
    xhr.timeout = 15000;
    xhr.onload = function () {
      if (xhr.status === 200) {
        try { return ok(JSON.parse(xhr.responseText)); } catch (e) { return fout('ongeldig antwoord'); }
      }
      fout(xhr.status === 404 ? 'scherm "' + A.scherm + '" bestaat niet (meer) op de server' : 'fout ' + xhr.status);
    };
    xhr.onerror = xhr.ontimeout = function () { fout('server niet bereikbaar'); };
    xhr.send();
  }

  function schermbeveiligingUit() {
    try {
      var ac = window.webapis && window.webapis.appcommon;
      if (ac && ac.setScreenSaver) { ac.setScreenSaver(ac.AppCommonScreenSaverState.SCREEN_SAVER_OFF); }
    } catch (e) { /* niet op dit toestel */ }
  }

  function start(b) {
    if (gestart || !b || !b.js) { return; }
    gestart = true;
    document.getElementById('wt-css').textContent = b.css || '';
    var cfg = b.config || {};
    cfg.server = A.server;
    cfg.app = A.versie;
    var c = document.createElement('script');
    c.type = 'application/json';
    c.id = 'player-config';
    c.textContent = JSON.stringify(cfg);
    document.body.appendChild(c);
    var w = document.getElementById('wt-wacht');
    if (w) { w.parentNode.removeChild(w); }
    var s = document.createElement('script');
    s.textContent = b.js;
    document.body.appendChild(s);
  }

  function probeer() {
    haal(function (b) {
      bewaar(b);
      start(b);
    }, function (reden) {
      var oud = bewaarde();
      if (oud) { return start(oud); }
      melding('Wacht op de server (' + reden + '). ' + A.server);
      setTimeout(probeer, 10000);
    });
  }

  schermbeveiligingUit();
  if (!A.server || !A.scherm) { return melding('Deze app is niet goed ingesteld: server of schermcode ontbreekt.'); }
  melding('Verbinden met ' + A.server + '…');
  probeer();
})();
