/* Narrowcasting WT – player
 *
 * Draait in de browser van het scherm (Samsung URL Launcher of een gewone browser).
 * - Haalt elke 20 seconden de playlist op en bewaart die lokaal, zodat het scherm
 *   doorspeelt als de server even weg is.
 * - Controleert zelf de planning (datum, dagen, tijdvak), ook als hij offline is.
 * - Herlaadt zichzelf als er een nieuwe player-versie is of als beheer daarom vraagt.
 */
(function () {
  'use strict';

  var cfg = JSON.parse(document.getElementById('player-config').textContent);
  var STORE = 'wtnc:' + (cfg.screen.key || 'voorbeeld') + ':';
  var POLL_MS = 20 * 1000;
  var OVERVIEW_POLL_MS = 2 * 60 * 1000;
  var OFFLINE_WARN_MS = 5 * 60 * 1000;
  var OVERVIEW_MIN_SECONDS = 12;   // het dagoverzicht staat minstens zo lang in beeld
  var DAYS = ['zondag', 'maandag', 'dinsdag', 'woensdag', 'donderdag', 'vrijdag', 'zaterdag'];
  var MONTHS = ['januari', 'februari', 'maart', 'april', 'mei', 'juni', 'juli', 'augustus',
    'september', 'oktober', 'november', 'december'];

  var stage = document.getElementById('stage');
  var layers = [document.getElementById('layer-a'), document.getElementById('layer-b')];
  var offlineDot = document.getElementById('offline');

  var state = {
    screen: cfg.screen,
    playlist: load('playlist'),
    overview: load('overview'),
    clockOffsetMs: 0,      // verschil tussen serverklok en schermklok
    tzOffsetMin: null,     // UTC-verschil van de server (Europe/Amsterdam)
    lastOk: Date.now(),
    front: 0,
    current: null,
    timer: null,
    clockTimer: null
  };
  if (state.playlist && state.playlist.server_time) { setServerTime(state.playlist.server_time, true); }

  /* ---------- opslag en netwerk ---------- */

  function load(key) {
    try { return JSON.parse(window.localStorage.getItem(STORE + key)); } catch (e) { return null; }
  }
  function save(key, value) {
    try { window.localStorage.setItem(STORE + key, JSON.stringify(value)); } catch (e) { /* vol of uit */ }
  }

  function getJSON(url, ok, fail) {
    var xhr = new XMLHttpRequest();
    xhr.open('GET', url, true);
    xhr.timeout = 15000;
    xhr.setRequestHeader('Accept', 'application/json');
    xhr.onload = function () {
      if (xhr.status >= 200 && xhr.status < 300) {
        var data;
        try { data = JSON.parse(xhr.responseText); } catch (e) { return fail && fail(); }
        ok(data);
      } else if (fail) { fail(xhr.status); }
    };
    xhr.onerror = xhr.ontimeout = function () { if (fail) { fail(0); } };
    xhr.send();
  }

  /* ---------- meldingen naar het beheer ---------- */

  // Wat er op het scherm misgaat, gaat mee met de volgende vraag om de afspeellijst
  // (zichtbaar in het beheer bij het scherm). Maximaal 10 tegelijk, dubbele achter elkaar tellen we op.
  var meldingen = [];
  function meld(tekst, soort) {
    tekst = String(tekst).substring(0, 150);
    var laatste = meldingen[meldingen.length - 1];
    if (laatste && laatste.m === tekst) { return; }
    meldingen.push({ s: soort || 'fout', m: tekst });
    if (meldingen.length > 10) { meldingen.shift(); }
  }
  function naam(item) { return item && item.title ? '\u2018' + item.title + '\u2019' : 'een item'; }
  window.onerror = function (msg, bron, regel) {
    meld('Scriptfout: ' + msg + (regel ? ' (regel ' + regel + ')' : ''));
  };
  // Eigen kleine vraag (alleen als er iets te melden is), los van het ophalen van de afspeellijst.
  function stuurMeldingen() {
    if (!meldingen.length || !cfg.screen.key || cfg.preview) { return; }
    var mee = meldingen.slice(0);
    var url = cfg.api + (cfg.api.indexOf('?') < 0 ? '?' : '&') + 'alleen=melden&meld=' +
      encodeURIComponent(JSON.stringify(mee));
    getJSON(url, function () {
      // Verstuurd: uit de wachtrij (wat er intussen bij kwam blijft staan).
      meldingen.splice(0, Math.min(mee.length, meldingen.length));
    });
  }
  meld('Speler gestart', 'info');
  setTimeout(stuurMeldingen, 5000);
  setInterval(stuurMeldingen, POLL_MS);

  /* ---------- tijd ---------- */

  function setServerTime(iso, offsetOnly) {
    var m = /([+-])(\d\d):(\d\d)$/.exec(iso);
    if (m) { state.tzOffsetMin = (m[1] === '-' ? -1 : 1) * (parseInt(m[2], 10) * 60 + parseInt(m[3], 10)); }
    if (!offsetOnly) {
      var t = Date.parse(iso);
      if (!isNaN(t)) { state.clockOffsetMs = t - Date.now(); }
    }
  }

  function nowMs() { return Date.now() + state.clockOffsetMs; }

  // "Lokale" theatertijd als Date waarvan je de UTC-getters gebruikt.
  function theaterNow() {
    var off = state.tzOffsetMin === null ? -new Date().getTimezoneOffset() : state.tzOffsetMin;
    return new Date(nowMs() + off * 60000);
  }
  function pad(n) { return (n < 10 ? '0' : '') + n; }
  function hhmm(d) { return pad(d.getUTCHours()) + ':' + pad(d.getUTCMinutes()); }

  /* ---------- planning ---------- */

  function isPlayable(item) {
    var now = nowMs();
    if (item.start && Date.parse(item.start) > now) { return false; }
    if (item.end && Date.parse(item.end) < now) { return false; }
    var local = theaterNow();
    var day = local.getUTCDay() === 0 ? 7 : local.getUTCDay();
    if (item.weekdays && item.weekdays.indexOf(String(day)) === -1) { return false; }
    if (item.time_from || item.time_to) {
      var t = hhmm(local);
      var from = item.time_from || '00:00';
      var to = item.time_to || '24:00';
      if (from <= to) {
        if (t < from || t >= to) { return false; }
      } else if (t < from && t >= to) { return false; }  // over middernacht heen
    }
    return true;
  }

  function playableItems() {
    var items = (state.playlist && state.playlist.items) || [];
    var out = [];
    for (var i = 0; i < items.length; i++) { if (isPlayable(items[i])) { out.push(items[i]); } }
    return out;
  }

  /* ---------- schalen en draaien ---------- */

  function layout() {
    var portrait = state.screen.orientation !== 'landscape';
    stage.className = portrait ? 'portrait' : 'landscape';
    var w = portrait ? 1080 : 1920;
    var h = portrait ? 1920 : 1080;
    var rot = state.screen.rotation || 0;
    var sideways = rot % 180 !== 0;
    var availW = sideways ? window.innerHeight : window.innerWidth;
    var availH = sideways ? window.innerWidth : window.innerHeight;
    var scale = Math.min(availW / w, availH / h);
    var t = 'translate(-50%, -50%) rotate(' + rot + 'deg) scale(' + scale + ')';
    stage.style.transform = t;
    stage.style.webkitTransform = t;
  }
  window.addEventListener('resize', layout);

  /* ---------- hulpjes voor opbouw ---------- */

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) { e.className = cls; }
    if (text !== undefined && text !== null) { e.textContent = text; }
    return e;
  }

  function logo() {
    var l = el('img', 'wt-logo');
    l.src = '/static/signage/img/logo-wilminktheater.svg';
    l.alt = 'Wilminktheater Muziekcentrum Enschede';
    return l;
  }

  /* ---------- weergave per soort ---------- */

  function renderImage(item, done) {
    var img = el('img', 'full');
    img.onload = function () { done(img); };
    img.onerror = function () { done(null); };
    img.src = item.src;
  }

  // Video die blijft hangen (netwerk weg, kapot stuk in het bestand): na 20 s zonder voortgang door.
  var VIDEO_HAPERT_MS = 20000;
  function bewaakVideo(v, onEnded, item) {
    var laatsteTijd = -1, sinds = Date.now();
    v.addEventListener('error', function () { meld('Video ' + naam(item) + ' gaf een fout tijdens het afspelen'); });
    var t = setInterval(function () {
      if (!v.isConnected || v.ended) { clearInterval(t); return; }
      if (v.currentTime !== laatsteTijd) { laatsteTijd = v.currentTime; sinds = Date.now(); return; }
      if (Date.now() - sinds > VIDEO_HAPERT_MS) {
        clearInterval(t);
        meld('Video ' + naam(item) + ' bleef hangen en is overgeslagen');
        onEnded();
      }
    }, 2000);
  }

  function renderVideo(item, done, onEnded, single) {
    var v = el('video', 'full');
    v.muted = true;
    v.autoplay = true;
    v.loop = !!single;
    v.setAttribute('playsinline', '');
    v.setAttribute('muted', '');
    v.preload = 'auto';
    var started = false;
    // Haperen of niet willen starten: door naar het volgende item. Is dit het enige item, dan dezelfde
    // video opnieuw opbouwen (anders blijft een vastgelopen beeld staan).
    function opnieuw() { if (single) { state.current = null; } onEnded(); }
    // Vangnet: laadt de video niet binnen 15 seconden, dan overslaan (anders blijft het scherm hangen).
    var waakhond = setTimeout(function () { if (!started) { started = true; done(null); } }, 15000);
    v.oncanplay = function () {
      if (started) { return; }
      started = true;
      clearTimeout(waakhond);
      var p = v.play();
      if (p && p.catch) {
        // Autoplay geweigerd: nog één keer proberen, anders door naar het volgende item (geen stilstaand beeld).
        p.catch(function () {
          setTimeout(function () {
            var p2 = v.play();
            if (p2 && p2.catch) {
              p2.catch(function () {
                if (v.isConnected) { meld('Video ' + naam(item) + ' wilde niet starten (afspelen geweigerd)'); opnieuw(); }
              });
            }
          }, 1000);
        });
      }
      bewaakVideo(v, opnieuw, item);
      done(v);
    };
    v.onerror = function () { clearTimeout(waakhond); if (!started) { started = true; done(null); } else { onEnded(); } };
    v.onended = function () { onEnded(); };
    // Vooraf gedraaid filmpje (scherm dat de player zelf draait): de draaiing van het podium
    // ongedaan maken, zodat Samsung's videolaag hem precies goed over het scherm legt.
    if (item.voorgedraaid) {
      var rot = (state.screen.rotation || 0) % 360;
      var portrait = state.screen.orientation !== 'landscape';
      var zij = rot === 90 || rot === 270;
      var bw = portrait ? 1080 : 1920, bh = portrait ? 1920 : 1080;
      v.className = 'voorgedraaid';
      v.style.width = (zij ? bh : bw) + 'px';
      v.style.height = (zij ? bw : bh) + 'px';
      v.style.transform = 'translate(-50%, -50%) rotate(' + (-rot) + 'deg)';
    }
    v.src = item.src;
  }

  function renderWebpage(item, done) {
    var f = el('iframe', 'full');
    f.setAttribute('scrolling', 'no');
    f.src = item.url;
    done(f);
  }

  /* ---------- huisstijl-sjablonen ---------- */

  var ARROW_DEG = { 'up': 0, 'right': 90, 'down': 180, 'left': 270, 'up-left': 315, 'up-right': 45 };
  var SVG_NS = 'http://www.w3.org/2000/svg';

  function svgIcon(paths, cls) {
    var svg = document.createElementNS(SVG_NS, 'svg');
    svg.setAttribute('viewBox', '0 0 100 100');
    svg.setAttribute('class', cls || 'tpl-icon');
    paths.forEach(function (d) {
      var p = document.createElementNS(SVG_NS, 'path');
      p.setAttribute('d', d);
      svg.appendChild(p);
    });
    return svg;
  }

  function arrowIcon(dir, cls) {
    var svg = svgIcon(['M50 90 V12', 'M20 40 L50 10 L80 40'], cls || 'tpl-icon');
    svg.style.transform = 'rotate(' + (ARROW_DEG[dir] || 0) + 'deg)';
    return svg;
  }

  // Pictogram bij een informatieregel, op basis van het label (zoals in de wayfinding-voorbeelden).
  function rowIcon(label, arrow) {
    var l = (label || '').toLowerCase();
    if (/ingang|uitgang|route|richting/.test(l)) { return arrowIcon(arrow || 'up'); }
    if (/rij/.test(l)) {
      return svgIcon(['M8 62 V48 a8 8 0 0 1 16 0 V62 M24 62 V48 a8 8 0 0 1 16 0 V62 M40 62 V48 a8 8 0 0 1 16 0 V62',
        'M4 58 H60 V72 H4 Z', 'M10 72 V80 M54 72 V80'], 'tpl-icon tpl-icon-wide');
    }
    if (/stoel|plaats/.test(l)) { return svgIcon(['M32 60 V30 a8 8 0 0 1 8 -8 H60 a8 8 0 0 1 8 8 V60', 'M24 52 H76 V72 H24 Z', 'M30 72 V82 M70 72 V82']); }
    if (/zaal/.test(l)) { return svgIcon(['M15 85 V35 L50 15 L85 35 V85 Z', 'M40 85 V60 H60 V85']); }
    if (/tijd|aanvang|open|pauze|einde/.test(l)) { return svgIcon(['M50 10 a40 40 0 1 0 0.1 0 Z', 'M50 28 V50 L66 60']); }
    return null;
  }

  function renderTemplate(item, done) {
    var t = item.template || {};
    var layout = t.layout || 'wayfinding';
    var root = el('div', 'wt tpl tpl-' + layout + ' kleur-' + (t.color || 'paars') + (t.bar === false ? ' zonder-balk' : ''));
    var photo = null;

    function head(cls) {
      var h = el('div', cls || 'tpl-head');
      if (t.kicker) { h.appendChild(el('div', 'tpl-kicker', t.kicker)); }
      if (t.heading) { h.appendChild(el('div', 'tpl-heading', t.heading)); }
      if (t.subheading) { h.appendChild(el('div', 'tpl-sub', t.subheading)); }
      return h;
    }
    function rows(cls, withIcons) {
      var n = (t.rows || []).length;
      var box = el('div', (cls || 'tpl-rows') + (n > 5 ? ' heel-veel' : n > 3 ? ' veel' : ''));
      (t.rows || []).forEach(function (r) {
        var row = el('div', 'tpl-row');
        var icon = withIcons ? rowIcon(r.label, t.arrow) : null;
        if (icon) { row.className += ' met-icoon'; row.appendChild(icon); }
        var txt = el('div', 'tpl-row-txt');
        if (r.label) { txt.appendChild(el('div', 'tpl-label', r.label)); }
        txt.appendChild(el('div', 'tpl-value', r.value));
        row.appendChild(txt);
        box.appendChild(row);
      });
      return box;
    }
    function addLogo(parent) {
      if (t.logo === false) { return; }
      var lg = el('div', 'tpl-logo'); lg.appendChild(logo()); parent.appendChild(lg);
    }
    function addPhoto(parent, cls) {
      photo = el('div', cls || 'tpl-photo');
      if (item.src) { photo.style.backgroundImage = 'url("' + item.src.replace(/"/g, '%22') + '")'; }
      parent.appendChild(photo);
      return photo;
    }

    if (layout === 'promotie') {
      addPhoto(root, 'tpl-photo tpl-photo-full');
      addLogo(root);
      root.appendChild(head('tpl-head tpl-head-promo'));
    } else if (layout === 'mededeling') {
      if (item.src) { addPhoto(root, 'tpl-photo tpl-photo-strook'); }
      addLogo(root);
      var mid = el('div', 'tpl-mid' + (item.src ? ' met-foto' : ''));
      mid.appendChild(head('tpl-head-plain'));
      if ((t.rows || []).length) { mid.appendChild(rows('tpl-rows-plain', true)); }
      root.appendChild(mid);
    } else if (layout === 'menukaart') {
      var top = el('div', 'tpl-menu-top' + (item.src ? '' : ' zonder-foto'));
      if (item.src) { addPhoto(top, 'tpl-photo tpl-photo-menu'); }
      addLogo(top);
      top.appendChild(head('tpl-head tpl-head-menu'));
      root.appendChild(top);
      var list = el('div', 'tpl-menu-list');
      (t.rows || []).forEach(function (r) {
        var row = el('div', 'tpl-menu-row');
        row.appendChild(el('span', 'tpl-menu-naam', r.label || r.value));
        row.appendChild(el('span', 'tpl-menu-dots'));
        row.appendChild(el('span', 'tpl-menu-prijs', r.label ? r.value : ''));
        list.appendChild(row);
      });
      root.appendChild(list);
    } else if (layout === 'uitgang') {
      addLogo(root);
      var ex = el('div', 'tpl-exit');
      ex.appendChild(arrowIcon(t.arrow || 'up', 'tpl-exit-pijl'));
      ex.appendChild(head('tpl-head-plain'));
      if ((t.rows || []).length) { ex.appendChild(rows('tpl-rows-plain', true)); }
      root.appendChild(ex);
    } else {
      addPhoto(root);
      addLogo(photo);
      photo.appendChild(head());
      root.appendChild(rows('tpl-rows', true));
    }
    if (t.bar !== false) { root.appendChild(el('div', 'wt-bar')); }
    if (item.src) {
      var pre = new Image();
      pre.onload = pre.onerror = function () { done(root); };
      pre.src = item.src;
    } else { done(root); }
  }

  function renderRss(item, done) {
    var data = item.rss || { title: 'Nieuws', items: [] };
    var root = el('div', 'wt');
    var header = el('div', 'ov-header');
    header.appendChild(logo());
    var clock = el('div', 'ov-clock', hhmm(theaterNow()));
    header.appendChild(clock);
    header.appendChild(el('div', 'ov-title', data.title || 'Nieuws'));
    root.appendChild(header);
    var list = el('div', 'rss-list');
    var max = state.screen.orientation === 'landscape' ? 4 : 5;
    var items = (data.items || []).slice(0, max);
    items.forEach(function (n) {
      var row = el('div', 'rss-item' + (n.image ? ' met-foto' : ''));
      if (n.image) {
        var img = el('div', 'rss-foto');
        img.style.backgroundImage = 'url("' + n.image.replace(/"/g, '%22') + '")';
        row.appendChild(img);
      }
      var txt = el('div', 'rss-tekst');
      var m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(n.date || '');
      if (m) { txt.appendChild(el('div', 'rss-tijd', (+m[3]) + ' ' + MONTHS[+m[2] - 1] + ' · ' + m[4] + ':' + m[5])); }
      txt.appendChild(el('div', 'rss-kop', n.title));
      if (n.summary) { txt.appendChild(el('div', 'rss-samenvatting', n.summary)); }
      row.appendChild(txt);
      list.appendChild(row);
    });
    if (!items.length) { list.appendChild(el('div', 'ov-empty', 'Geen nieuws beschikbaar.')); }
    root.appendChild(list);
    var foot = el('div', 'ov-foot');
    foot.appendChild(el('span', null, data.source ? 'Bron: ' + data.source : ''));
    var bar = el('div', 'wt-bar'); bar.appendChild(foot);
    root.appendChild(bar);
    clearInterval(state.clockTimer);
    state.clockTimer = setInterval(function () { clock.textContent = hhmm(theaterNow()); }, 5000);
    done(root);
  }

  function renderOv(item, done) {
    var data = item.ov || { title: 'Vertrektijden treinen', items: [] };
    var root = el('div', 'wt');
    var header = el('div', 'ov-header');
    header.appendChild(logo());
    var clock = el('div', 'ov-clock', hhmm(theaterNow()));
    header.appendChild(clock);
    header.appendChild(el('div', 'ov-title', data.title || 'Vertrektijden treinen'));
    if (data.station) { header.appendChild(el('div', 'ov-date', 'Station ' + data.station)); }
    root.appendChild(header);
    var table = el('div', 'tr-list');
    var head = el('div', 'tr-row tr-head');
    ['Vertrek', 'Naar', 'Spoor', 'Trein'].forEach(function (h) { head.appendChild(el('div', null, h)); });
    table.appendChild(head);
    (data.items || []).forEach(function (d) {
      var row = el('div', 'tr-row' + (d.cancelled ? ' vervallen' : ''));
      var t = el('div', 'tr-tijd', d.time);
      if (d.delay) { t.appendChild(el('span', 'tr-vertraging', '+' + d.delay)); }
      row.appendChild(t);
      var naar = el('div', 'tr-naar');
      naar.appendChild(el('b', null, d.direction));
      var sub = d.cancelled ? 'Rijdt niet' : (d.message || (d.via ? 'via ' + d.via : ''));
      if (sub) { naar.appendChild(el('span', d.cancelled || d.message ? 'tr-melding' : null, sub)); }
      row.appendChild(naar);
      row.appendChild(el('div', 'tr-spoor' + (d.track_changed ? ' gewijzigd' : ''), d.track));
      row.appendChild(el('div', 'tr-type', d.type));
      table.appendChild(row);
    });
    if (!(data.items || []).length) { table.appendChild(el('div', 'ov-empty', data.error ? 'Vertrektijden tijdelijk niet beschikbaar.' : 'Geen vertrekken.')); }
    root.appendChild(table);
    var foot = el('div', 'ov-foot');
    foot.appendChild(el('span', null, 'Bron: NS'));
    var bar = el('div', 'wt-bar'); bar.appendChild(foot);
    root.appendChild(bar);
    clearInterval(state.clockTimer);
    state.clockTimer = setInterval(function () { clock.textContent = hhmm(theaterNow()); }, 5000);
    done(root);
  }

  // Alle activiteiten van vandaag op één scherm; past het niet, dan wordt de lijst kleiner (zie fitOverview).
  var OVERVIEW_MIN_SCALE = 0.5;

  function fitOverview(list, inner, events, render) {
    function measure() {
      function apply(f) {
        inner.style.transformOrigin = '0 0';
        inner.style.transform = f < 1 ? 'scale(' + f + ')' : '';
        inner.style.width = f < 1 ? (100 / f) + '%' : '';
        return inner.scrollHeight * f;
      }
      var cs = window.getComputedStyle(list);
      var avail = list.clientHeight - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom);
      if (apply(1) <= avail) { return 1; }
      // Zoek de grootste schaal waarbij alles past (breder maken verandert ook de hoogte).
      var lo = 0.3, hi = 1;
      for (var i = 0; i < 10; i++) {
        var mid = (lo + hi) / 2;
        if (apply(mid) <= avail) { lo = mid; } else { hi = mid; }
      }
      apply(lo);
      return lo;
    }
    var scale = measure();
    if (scale < OVERVIEW_MIN_SCALE) {
      // Te vol: laat afgelopen activiteiten weg, dan blijft de rest leesbaar.
      var now = nowMs();
      var upcoming = events.filter(function (e) { return !e.end || Date.parse(e.end) >= now; });
      if (upcoming.length && upcoming.length < events.length) {
        render(upcoming);
        measure();
      }
    }
  }

  function timeBlock(label, value) {
    var b = el('div', 'ov-time');
    b.appendChild(el('b', null, value));
    if (label) { b.appendChild(el('span', null, label)); }
    return b;
  }

  function renderOverview(item, done) {
    var data = state.overview || { title: 'Vandaag in huis', events: [] };
    var root = el('div', 'wt');
    var header = el('div', 'ov-header');
    header.appendChild(logo());
    var clock = el('div', 'ov-clock', hhmm(theaterNow()));
    header.appendChild(clock);
    header.appendChild(el('div', 'ov-title', data.title || 'Vandaag in huis'));
    var d = theaterNow();
    var dateEl = el('div', 'ov-date', DAYS[d.getUTCDay()] + ' ' + d.getUTCDate() + ' ' + MONTHS[d.getUTCMonth()]);
    header.appendChild(dateEl);
    root.appendChild(header);

    var list = el('div', 'ov-list');
    root.appendChild(list);
    var foot = el('div', 'ov-foot');
    // Staand staan titel en datum onderin (zie player.css); liggend blijven ze bovenin.
    var footTitle = el('span', 'ov-foot-title');
    footTitle.appendChild(el('b', null, data.title || 'Vandaag in huis'));
    var footDate = el('span', 'ov-foot-date', dateEl.textContent);  // rechts uitgelijnd
    var footLeft = el('span', 'ov-foot-note');  // 'Laatst bekende gegevens' bij een Yesplan-storing
    foot.appendChild(footTitle); foot.appendChild(footLeft); foot.appendChild(footDate);
    var bar = el('div', 'wt-bar'); bar.appendChild(foot);
    root.appendChild(bar);
    if (data.error) { footLeft.textContent = 'Laatst bekende gegevens'; }

    var inner = el('div', 'ov-inner');
    list.appendChild(inner);
    function showList(events) {
      renderEvents(events);
      // Meten kan pas als de pagina op het scherm staat (en de letters geladen zijn): een paar keer proberen.
      // Tot de eerste meting onzichtbaar, zodat je de lijst niet ziet verspringen.
      inner.style.visibility = 'hidden';
      [0, 50, 400, 1500].forEach(function (ms) {
        setTimeout(function () {
          if (list.isConnected) { fitOverview(list, inner, events, renderEvents); }
          if (list.isConnected || ms === 1500) { inner.style.visibility = ''; }
        }, ms);
      });
    }
    // Tijdblok van dit moment (opbouw / voorstelling / afbouw uit het Yesplan-tijdschema):
    // het blok dat nu loopt, anders het eerstvolgende, en na afloop het laatste.
    function blokNu(e, now) {
      var bl = e.blocks || [];
      if (!bl.length) { return -1; }
      for (var i = 0; i < bl.length; i++) {
        if (Date.parse(bl[i].end) > now) { return i; }
      }
      return bl.length - 1;
    }
    // Klein regeltje 'Hierna': het volgende blok van deze activiteit, of anders de volgende
    // activiteit in dezelfde zaal vandaag.
    function volgende(e, bi, now) {
      var bl = e.blocks || [];
      if (bi >= 0 && bi + 1 < bl.length && Date.parse(bl[bi].start) <= now) {
        var n = bl[bi + 1];
        return 'Hierna: ' + (n.name ? n.name + ' ' : '') + n.start_text + ' – ' + n.end_text;
      }
      if (bi >= 0 && bi + 1 < bl.length) { return ''; }  // dit blok is nog niet begonnen
      if (!e.location || !e.end) { return ''; }
      var eind = Date.parse(e.end), beste = null;
      ((state.overview || data).events || []).forEach(function (o) {
        if (o === e || o.location !== e.location || !o.start) { return; }
        var st = Date.parse(o.start);
        if (st >= eind && (!beste || st < Date.parse(beste.start))) { beste = o; }
      });
      return beste ? 'Hierna: ' + beste.name + ' ' + beste.start_text : '';
    }
    function renderEvents(events) {
      inner.innerHTML = '';
      if (!events.length) {
        // Bij een storing zonder bewaarde gegevens niet doen alsof er niets is.
        var fout = (state.overview || data).error;
        inner.appendChild(el('div', 'ov-empty', fout ? 'Het dagoverzicht is even niet beschikbaar.' : 'Vandaag geen voorstellingen.'));
      }
      var now = nowMs();
      events.forEach(function (e) {
        var row = el('div', 'ov-event');
        var ended = e.end && Date.parse(e.end) < now;
        if (ended) { row.className += ' past'; }
        row.appendChild(el('div', 'ov-loc', e.location || ''));
        row.appendChild(el('div', 'ov-name', e.name));
        if (e.extra) { row.appendChild(el('div', 'ov-extra', e.extra)); }
        var times = el('div', 'ov-times');
        var bi = blokNu(e, now);
        var hierna = volgende(e, bi, now);
        if (bi >= 0) {
          var b = e.blocks[bi];
          times.appendChild(timeBlock(b.name || null, b.start_text + ' – ' + b.end_text));
          row.appendChild(times);
          if (hierna) { row.appendChild(el('div', 'ov-next', hierna)); }
          inner.appendChild(row);
          return;
        }
        if (hierna) { row.appendChild(el('div', 'ov-next', hierna)); row._hierna = row.lastChild; }
        if (e.doors_text) { times.appendChild(timeBlock('zaal open', e.doors_text)); }
        // Aanvang en einde zonder label, als '20:00 – 22:25'; de pauze staat er met label achter.
        if (e.start_text && e.end_text) {
          times.appendChild(timeBlock(null, e.start_text + ' – ' + e.end_text));
        } else if (e.start_text || e.end_text) {
          times.appendChild(timeBlock(null, e.start_text || ('tot ' + e.end_text)));
        }
        if (e.pause_start_text && e.pause_end_text) {
          times.appendChild(timeBlock('pauze', e.pause_start_text + ' – ' + e.pause_end_text));
        } else if (e.pause_end_text) {
          times.appendChild(timeBlock('einde pauze', e.pause_end_text));
        }
        row.appendChild(times);
        if (row._hierna) { row.appendChild(row._hierna); }  // onder de tijden zetten
        inner.appendChild(row);
      });
    }
    showList(data.events || []);
    clearInterval(state.clockTimer);
    state.clockTimer = setInterval(function () { clock.textContent = hhmm(theaterNow()); }, 5000);

    // Verversen zonder knipperen: hetzelfde overzicht blijft staan en wordt alleen bijgewerkt als er
    // echt iets veranderd is (nieuwe gegevens, of een activiteit die begint/eindigt).
    function stand(evs) {
      var now = nowMs();
      return JSON.stringify(evs) + '|' + evs.map(function (e) {
        return (e.start && Date.parse(e.start) <= now ? 1 : 0) + '' + (e.end && Date.parse(e.end) < now ? 1 : 0) + '' + blokNu(e, now);
      }).join('');
    }
    var lastStand = stand(data.events || []);
    root._update = function () {
      var t = theaterNow();
      var datum = DAYS[t.getUTCDay()] + ' ' + t.getUTCDate() + ' ' + MONTHS[t.getUTCMonth()];
      if (dateEl.textContent !== datum) { dateEl.textContent = datum; footDate.textContent = datum; }
      var nieuw = state.overview || data;
      var evs = nieuw.events || [];
      var st = stand(evs);
      if (st === lastStand) { return; }
      lastStand = st;
      footLeft.textContent = nieuw.error ? 'Laatst bekende gegevens' : '';
      // In één keer opbouwen en op maat maken; de browser tekent pas daarna, dus geen tussenstap te zien.
      renderEvents(evs);
      fitOverview(list, inner, evs, renderEvents);
    };
    done(root);
  }

  /* ---------- overlay (PNG met transparantie en/of tekst over een dia) ---------- */

  function metOverlay(node, ov) {
    var wrap = el('div', 'full met-overlay');
    wrap.appendChild(node);
    if (ov.src) {
      var img = el('img', 'overlay-beeld');
      img.src = ov.src;
      wrap.appendChild(img);
    }
    if (ov.text) {
      wrap.appendChild(el('div', 'overlay-tekst ' + (ov.position || 'onder'), ov.text));
    }
    // Het dagoverzicht ververst zichzelf; die functies doorgeven aan de buitenste laag.
    if (node._update) { wrap._update = node._update; }
    return wrap;
  }

  /* ---------- afspeellus ---------- */

  function clearLayer(layer) {
    var vids = layer.getElementsByTagName('video');
    for (var i = 0; i < vids.length; i++) {
      try { vids[i].pause(); vids[i].removeAttribute('src'); vids[i].load(); } catch (e) { /* negeren */ }
    }
    layer.innerHTML = '';
  }

  // instant: hetzelfde item opnieuw tonen (verversen) zonder overvloei, zodat je er niets van ziet.
  function show(node, instant) {
    var back = layers[1 - state.front];
    var front = layers[state.front];
    clearLayer(back);
    back.appendChild(node);
    back.className = instant ? 'layer visible instant' : 'layer visible';
    front.className = instant ? 'layer instant' : 'layer';
    state.front = 1 - state.front;
    if (instant) { clearLayer(front); } else { setTimeout(function () { clearLayer(front); }, 1000); }
  }

  function schedule(ms) {
    clearTimeout(state.timer);
    ms = Math.max(3000, ms);
    verwachtBinnen(ms);
    state.timer = setTimeout(next, ms);
  }

  // Zelfherstel: loopt de afspeellus door een onverwachte fout vast, dan start de bewaker hem opnieuw.
  var SPEELRUIMTE_MS = 2 * 60 * 1000;
  function verwachtBinnen(ms) { state.verwachtTot = Date.now() + ms + SPEELRUIMTE_MS; }
  verwachtBinnen(0);

  function sameItem(a, b) { return a && b && a.id === b.id && a.modified === b.modified; }

  function next() {
    clearTimeout(state.timer);
    var items = playableItems();
    if (!items.length) {
      if (state.current) { show(el('div')); state.current = null; }
      return schedule(10000);
    }
    var idx = 0;
    if (state.current) {
      for (var i = 0; i < items.length; i++) {
        if (items[i].id === state.current.id) { idx = (i + 1) % items.length; break; }
      }
    }
    var item = items[idx];
    var single = items.length === 1;

    // Alleen het dagoverzicht: laten staan en ter plekke bijwerken (geen knipper).
    if (single && sameItem(item, state.current) && item.kind === 'dayoverview') {
      var huidig = layers[state.front].firstChild;
      if (huidig && huidig._update) { huidig._update(); return schedule(60000); }
    }

    // Eén statisch item: niet steeds opnieuw laden, alleen af en toe controleren.
    if (single && sameItem(item, state.current) && item.kind !== 'dayoverview' && item.kind !== 'template' && item.kind !== 'rss' && item.kind !== 'ov') {
      return schedule(15000);
    }

    var finished = false;
    var rendered = false;
    function advance() { if (!finished) { finished = true; next(); } }
    function done(node) {
      if (rendered) { return; }
      rendered = true;
      if (!node) {  // kapot of onbereikbaar bestand: overslaan
        finished = true;
        meld(naam(item) + ' kon niet worden getoond (bestand laadt niet) en is overgeslagen');
        return schedule(3000);
      }
      if (item.overlay) { node = metOverlay(node, item.overlay); }
      // Hard: direct wisselen zonder overvloeien (instelling 'overgang' van de slideshow).
      show(node, sameItem(item, state.current) || item.transition === 'hard');
      state.current = item;
      var secs = item.duration || 10;
      if (item.kind === 'video') {
        if (single) { return schedule(15000); }
        if (!item.duration) { secs = 30 * 60; }  // vangnet; normaal stopt hij bij 'ended'
      }
      if (item.kind === 'dayoverview') {
        secs = Math.max(secs, OVERVIEW_MIN_SECONDS);
        if (single) { secs = 60; }
      }
      clearTimeout(state.timer);
      verwachtBinnen(secs * 1000);
      state.timer = setTimeout(advance, secs * 1000);
    }

    if (item.kind !== 'dayoverview' && item.kind !== 'rss' && item.kind !== 'ov') { clearInterval(state.clockTimer); }
    try {
      if (item.kind === 'image') { renderImage(item, done); }
      else if (item.kind === 'video') { renderVideo(item, done, advance, single); }
      else if (item.kind === 'webpage') { renderWebpage(item, done); }
      else if (item.kind === 'template') { renderTemplate(item, done); }
      else if (item.kind === 'dayoverview') { renderOverview(item, done); }
      else if (item.kind === 'rss') { renderRss(item, done); }
      else if (item.kind === 'ov') { renderOv(item, done); }
      else { schedule(3000); }
    } catch (e) {
      meld('Fout bij ' + naam(item) + ': ' + (e && e.message ? e.message : e));
      schedule(5000);
    }
    // Als een bestand blijft hangen met laden: na 30 s door.
    setTimeout(function () {
      if (!rendered) { rendered = true; meld(naam(item) + ' laadde niet binnen 30 seconden'); advance(); }
    }, 30000);
  }

  /* ---------- verversen ---------- */

  function needsOverview() {
    var items = (state.playlist && state.playlist.items) || [];
    for (var i = 0; i < items.length; i++) { if (items[i].kind === 'dayoverview') { return true; } }
    return false;
  }

  function refreshOverview() {
    if (!needsOverview()) { return; }
    getJSON('/api/dagoverzicht/' + (cfg.screen.key ? '?scherm=' + encodeURIComponent(cfg.screen.key) : ''), function (data) {
      state.overview = data;
      save('overview', data);
    });
  }

  function markOnline(ok) {
    if (ok) {
      var weg = state.lastOk ? Date.now() - state.lastOk : 0;
      if (weg > 3 * POLL_MS) { meld('Had ' + Math.round(weg / 60000) + ' min geen verbinding met de server (speelde door uit het geheugen)'); }
      state.lastOk = Date.now();
    }
    offlineDot.className = (Date.now() - state.lastOk > OFFLINE_WARN_MS) ? 'show' : '';
  }

  /* ---------- testbeeld (scherm terugvinden) ---------- */

  var identifyEl = null, identifyTimer = null;

  function esc(t) {
    return String(t == null ? '' : t).replace(/[&<>"]/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
    });
  }

  // Testbeeld op ware grootte van het canvas (1080×1920 of 1920×1080), om geometrie, kleur, grijswaarden,
  // zwart/wit-niveau en scherpte van een scherm te beoordelen.
  function testbeeldSvg(landscape) {
    var W = landscape ? 1920 : 1080, H = landscape ? 1080 : 1920;
    var o = [];
    function r(x, y, w, h, fill, extra) {
      o.push('<rect x="' + x + '" y="' + y + '" width="' + w + '" height="' + h + '" fill="' + fill + '"' + (extra || '') + '/>');
    }
    function t(x, y, txt, size, fill, anchor) {
      o.push('<text x="' + x + '" y="' + y + '" font-size="' + size + '" fill="' + (fill || '#fff') +
        '" text-anchor="' + (anchor || 'middle') + '">' + txt + '</text>');
    }
    // Achtergrond 50% grijs met raster van 60 px (per 120 px iets sterker)
    r(0, 0, W, H, '#7f7f7f');
    for (var gx = 0; gx <= W; gx += 60) {
      o.push('<line x1="' + gx + '" y1="0" x2="' + gx + '" y2="' + H + '" stroke="#fff" stroke-opacity="' + (gx % 120 ? .18 : .4) + '" stroke-width="2"/>');
    }
    for (var gy = 0; gy <= H; gy += 60) {
      o.push('<line x1="0" y1="' + gy + '" x2="' + W + '" y2="' + gy + '" stroke="#fff" stroke-opacity="' + (gy % 120 ? .18 : .4) + '" stroke-width="2"/>');
    }
    // Rand van 1 px en hoekmarkeringen: zie je ze niet allemaal, dan valt er beeld buiten het scherm (overscan)
    r(0.5, 0.5, W - 1, H - 1, 'none', ' stroke="#fff" stroke-width="1"');
    [[0, 0, 1, 1], [W, 0, -1, 1], [0, H, 1, -1], [W, H, -1, -1]].forEach(function (c) {
      o.push('<path d="M' + c[0] + ' ' + (c[1] + c[3] * 80) + ' L' + c[0] + ' ' + c[1] + ' L' + (c[0] + c[2] * 80) + ' ' + c[1] +
        '" stroke="#ffd400" stroke-width="12" fill="none"/>');
    });
    // Midden: cirkel (moet rond zijn) en kruis
    var cx = W / 2, cy = H / 2, R = Math.min(W, H) * 0.45;
    o.push('<circle cx="' + cx + '" cy="' + cy + '" r="' + R + '" fill="none" stroke="#fff" stroke-width="4"/>');
    o.push('<line x1="' + cx + '" y1="0" x2="' + cx + '" y2="' + H + '" stroke="#fff" stroke-width="2"/>');
    o.push('<line x1="0" y1="' + cy + '" x2="' + W + '" y2="' + cy + '" stroke="#fff" stroke-width="2"/>');

    // Strook bovenin: kleurbalken 75% en 100%
    var m = 60, bw = (W - 2 * m) / 7, y = 60;
    var c75 = ['#bfbfbf', '#bfbf00', '#00bfbf', '#00bf00', '#bf00bf', '#bf0000', '#0000bf'];
    var c100 = ['#ffffff', '#ffff00', '#00ffff', '#00ff00', '#ff00ff', '#ff0000', '#0000ff'];
    var h75 = landscape ? 110 : 150, h100 = landscape ? 40 : 60;
    for (var i = 0; i < 7; i++) {
      r(m + i * bw, y, bw, h75, c75[i]);
      r(m + i * bw, y + h75, bw, h100, c100[i]);
    }
    t(m, y - 14, 'KLEURBALKEN 75% / 100%', 24, '#fff', 'start');
    t(W / 2, y + h75 + h100 + 42, '▲ BOVEN', 30, '#ffd400');
    if (landscape) { return testbeeldLiggend(o, r, t, W, H, m) + svgEnd(o, W, H); }

    // Strook onderin: grijstrappen, verloop, zwart- en witniveau, fijne lijnen
    var yb = H - (landscape ? 350 : 640);
    var steps = 11, sw = (W - 2 * m) / steps;
    for (var k = 0; k < steps; k++) {
      var v = Math.round(k * 255 / (steps - 1));
      r(m + k * sw, yb, sw, 90, 'rgb(' + v + ',' + v + ',' + v + ')');
      t(m + k * sw + sw / 2, yb + 120, (k * 10) + '%', 22);
    }
    t(m, yb - 14, 'GRIJSTRAPPEN 0–100%', 24, '#fff', 'start');
    o.push('<defs><linearGradient id="tb-ramp"><stop offset="0" stop-color="#000"/><stop offset="1" stop-color="#fff"/></linearGradient></defs>');
    r(m, yb + 140, W - 2 * m, 60, 'url(#tb-ramp)');
    t(m, yb + 230, 'VERLOOP (strepen = banding)', 22, '#fff', 'start');

    // PLUGE: 0 / 2 / 4% op zwart en 96 / 98 / 100% op wit; je moet de middelste net kunnen zien
    var yp = yb + 250, pw = (W - 2 * m - 40) / 2;
    r(m, yp, pw, 120, '#000');
    r(m + pw + 40, yp, pw, 120, '#fff');
    [[5, 'rgb(5,5,5)'], [10, 'rgb(10,10,10)']].forEach(function (p, n) {
      r(m + pw / 3 * (n + 1) - 40, yp + 20, 80, 80, p[1]);
    });
    [[250, 'rgb(250,250,250)'], [245, 'rgb(245,245,245)']].forEach(function (p, n) {
      r(m + pw + 40 + pw / 3 * (n + 1) - 40, yp + 20, 80, 80, p[1]);
    });
    t(m, yp + 150, 'ZWARTNIVEAU: 2% en 4% net zichtbaar', 22, '#fff', 'start');
    t(W - m, yp + 150, 'WITNIVEAU: 98% en 96% net zichtbaar', 22, '#fff', 'end');

    // Fijne lijnen (1 en 2 px): grijze waas of moiré = het beeld wordt geschaald
    if (!landscape) {
      var yl = yp + 190, lw = (W - 2 * m - 60) / 4, labels = ['1 px |', '1 px —', '2 px |', '2 px —'];
      o.push('<defs>' +
        '<pattern id="tb-v1" width="2" height="2" patternUnits="userSpaceOnUse"><rect width="1" height="2" fill="#fff"/><rect x="1" width="1" height="2" fill="#000"/></pattern>' +
        '<pattern id="tb-h1" width="2" height="2" patternUnits="userSpaceOnUse"><rect width="2" height="1" fill="#fff"/><rect y="1" width="2" height="1" fill="#000"/></pattern>' +
        '<pattern id="tb-v2" width="4" height="4" patternUnits="userSpaceOnUse"><rect width="2" height="4" fill="#fff"/><rect x="2" width="2" height="4" fill="#000"/></pattern>' +
        '<pattern id="tb-h2" width="4" height="4" patternUnits="userSpaceOnUse"><rect width="4" height="2" fill="#fff"/><rect y="2" width="4" height="2" fill="#000"/></pattern>' +
        '</defs>');
      ['tb-v1', 'tb-h1', 'tb-v2', 'tb-h2'].forEach(function (id, n) {
        r(m + n * (lw + 20), yl, lw, 90, 'url(#' + id + ')');
        t(m + n * (lw + 20) + lw / 2, yl + 120, labels[n], 22);
      });
    }
    return svgEnd(o, W, H);
  }

  function svgEnd(o, W, H) {
    o.push('<text x="' + (W - 20) + '" y="' + (H - 20) + '" font-size="22" fill="#fff" text-anchor="end">' + W + ' × ' + H + '</text>');
    return '<svg class="id-svg" xmlns="http://www.w3.org/2000/svg" width="' + W + '" height="' + H + '" viewBox="0 0 ' + W + ' ' + H +
      '" font-family="Source Sans 3, Arial, sans-serif" font-weight="700">' + o.join('') + '</svg>';
  }

  // Liggend: zwart- en witniveau links en rechts naast het infovak, grijstrappen en verloop onderin.
  function testbeeldLiggend(o, r, t, W, H, m) {
    var pw = 300, py = 330, ph = 380;
    r(m, py, pw, ph, '#000');
    r(m + pw / 2 - 50, py + 60, 100, 100, 'rgb(5,5,5)');
    r(m + pw / 2 - 50, py + 220, 100, 100, 'rgb(10,10,10)');
    t(m + pw / 2, py + ph + 34, 'ZWART 2% · 4%', 22);
    r(W - m - pw, py, pw, ph, '#fff');
    r(W - m - pw / 2 - 50, py + 60, 100, 100, 'rgb(250,250,250)');
    r(W - m - pw / 2 - 50, py + 220, 100, 100, 'rgb(245,245,245)');
    t(W - m - pw / 2, py + ph + 34, 'WIT 98% · 96%', 22);
    var yb = H - 230, steps = 11, sw = (W - 2 * m) / steps;
    for (var k = 0; k < steps; k++) {
      var v = Math.round(k * 255 / (steps - 1));
      r(m + k * sw, yb, sw, 70, 'rgb(' + v + ',' + v + ',' + v + ')');
      t(m + k * sw + sw / 2, yb + 96, (k * 10) + '%', 22);
    }
    t(m, yb - 14, 'GRIJSTRAPPEN 0–100%', 24, '#fff', 'start');
    o.push('<defs><linearGradient id="tb-ramp"><stop offset="0" stop-color="#000"/><stop offset="1" stop-color="#fff"/></linearGradient></defs>');
    r(m, yb + 115, W - 2 * m, 50, 'url(#tb-ramp)');
    t(m, H - 20, 'VERLOOP (strepen = banding)', 22, '#fff', 'start');
    return '';
  }

  function showIdentify(info) {
    var active = info && Date.parse(info.until) > nowMs();
    if (!active) {
      if (identifyEl) { identifyEl.parentNode.removeChild(identifyEl); identifyEl = null; }
      if (identifyTimer) { clearInterval(identifyTimer); identifyTimer = null; }
      return;
    }
    if (!identifyEl) {
      identifyEl = document.createElement('div');
      identifyEl.id = 'identify';
      stage.appendChild(identifyEl);
    }
    var rows = [
      ['Webadres', '/' + info.key],
      ['Schermgroep', info.group || '–'],
      ['Locatie', info.location || '–'],
      ['Stand', info.orientation],
      ['IP-adres', info.ip || '–'],
      ['Type', info.model || '–'],
      ['Browserbeeld', window.innerWidth + ' × ' + window.innerHeight + ' px' +
        (window.devicePixelRatio && window.devicePixelRatio !== 1 ? ' (×' + window.devicePixelRatio + ')' : '')]
    ];
    var html = testbeeldSvg(state.screen.orientation === 'landscape') +
      '<div class="id-box"><div class="id-label">TESTBEELD</div><div class="id-name">' + esc(info.name) + '</div>' +
      '<div class="id-clock"></div><table>';
    for (var i = 0; i < rows.length; i++) {
      html += '<tr><th>' + esc(rows[i][0]) + '</th><td>' + esc(rows[i][1]) + '</td></tr>';
    }
    html += '</table><div class="id-left"></div></div>';
    identifyEl.innerHTML = html;
    var left = identifyEl.querySelector('.id-left');
    var clockEl = identifyEl.querySelector('.id-clock');
    function tick() {
      var t = theaterNow();
      clockEl.textContent = hhmm(t) + ':' + pad(t.getUTCSeconds());
      var sec = Math.round((Date.parse(info.until) - nowMs()) / 1000);
      if (sec <= 0) { return showIdentify(null); }
      left.textContent = sec > 600 ? 'Uitzetten in het beheer: Schermen › Testbeeld uit'
        : 'Verdwijnt vanzelf over ' + Math.ceil(sec / 60) + ' min';
    }
    if (identifyTimer) { clearInterval(identifyTimer); }
    identifyTimer = setInterval(tick, 1000);
    tick();
  }

  function refreshPlaylist(first) {
    getJSON(cfg.api, function (data) {
      markOnline(true);
      if (data.player_version && data.player_version !== cfg.player_version) { return window.location.reload(); }
      if (data.screen && cfg.screen.reload_token && data.screen.reload_token !== cfg.screen.reload_token) {
        return window.location.reload();
      }
      setServerTime(data.server_time);
      var oldOrientation = state.screen.orientation + '/' + state.screen.rotation;
      state.screen = data.screen || state.screen;
      showIdentify(state.screen.identify);
      state.playlist = data;
      save('playlist', data);
      if (oldOrientation !== state.screen.orientation + '/' + state.screen.rotation) { layout(); }
      if (first) { refreshOverview(); }
    }, function (status) {
      if (status === 404) { /* scherm verwijderd: laatste playlist laten staan */ }
      markOnline(false);
    });
  }

  /* ---------- start ---------- */

  layout();
  showIdentify(cfg.screen.identify);
  refreshPlaylist(true);
  setInterval(refreshPlaylist, POLL_MS);
  setInterval(refreshOverview, OVERVIEW_POLL_MS);
  // Even wachten op de eerste playlist; zonder server start hij met de bewaarde versie.
  setTimeout(function () { refreshOverview(); next(); }, 1500);
  // Elke nacht om ~05:00 de pagina vers laden (geheugen van de schermbrowser schoon houden). Alleen als de
  // server net nog antwoordde: anders zou het scherm een foutpagina tonen in plaats van door te spelen.
  setInterval(function () {
    var t = theaterNow();
    if (t.getUTCHours() === 5 && t.getUTCMinutes() === 0 && Date.now() - state.lastOk < 2 * POLL_MS) {
      window.location.reload();
    }
  }, 60000);
  setInterval(function () {
    if (Date.now() > state.verwachtTot) { next(); }
  }, 30000);
})();
