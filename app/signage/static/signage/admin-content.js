/* Toont in het content-formulier alleen de velden die bij de gekozen soort horen. */
(function () {
  'use strict';
  function row(name) { return document.querySelector('.field-' + name); }
  function fieldset(name) { var r = row(name); return r ? r.closest('fieldset') : null; }
  function update() {
    var sel = document.getElementById('id_kind');
    if (!sel) { return; }
    var kind = sel.value;
    var show = {
      sjabloon: kind === 'template',
      voorstelling: kind === 'template',
      media: kind === 'image' || kind === 'video' || kind === 'template',
      url: kind === 'webpage',
      rss_feed: kind === 'rss',
      rss_count: kind === 'rss' || kind === 'ov',
      slideshow: kind === 'slideshow',
      duration: kind !== 'slideshow',
      orientation: true
    };
    Object.keys(show).forEach(function (k) { var r = row(k); if (r) { r.style.display = show[k] ? '' : 'none'; } });
    var tpl = fieldset('heading');
    if (tpl) {
      // Bij RSS is alleen de kop nodig (titel boven het nieuws).
      tpl.style.display = (kind === 'template' || kind === 'rss' || kind === 'ov') ? '' : 'none';
      ['kicker', 'subheading', 'info_rows', 'arrow'].forEach(function (k) { var r = row(k); if (r) { r.style.display = (kind === 'rss' || kind === 'ov') ? 'none' : ''; } });
      var d = row('heading').closest('details');
      if (kind === 'template' || kind === 'rss' || kind === 'ov') { tpl.classList.remove('collapsed'); if (d) { d.open = true; } }
    }
  }
  /* Bovenaan een samenvatting van wanneer en waar, zodat je (bijv. na slepen in de agenda) meteen
     ziet welke dag en tijd zijn ingevuld. Verandert mee als je de velden aanpast. */
  var DAGEN = ['zondag', 'maandag', 'dinsdag', 'woensdag', 'donderdag', 'vrijdag', 'zaterdag'];
  var MAANDEN = ['januari', 'februari', 'maart', 'april', 'mei', 'juni', 'juli', 'augustus', 'september',
    'oktober', 'november', 'december'];
  function v(id) { var e = document.getElementById(id); return e ? e.value.trim() : ''; }
  function datum(d) {
    var m = /^(\d{1,2})-(\d{1,2})-(\d{4})$/.exec(d);
    if (!m) { return d; }
    var dt = new Date(+m[3], +m[2] - 1, +m[1]);
    return DAGEN[dt.getDay()] + ' ' + dt.getDate() + ' ' + MAANDEN[dt.getMonth()];
  }
  function tijd(t) { return t ? t.slice(0, 5) : ''; }
  function gekozen(id) {
    var e = document.getElementById(id + '_to') || document.getElementById(id);
    if (!e) { return []; }
    if (!e.options) {  // vinkjes
      return Array.prototype.map.call(e.querySelectorAll('input:checked'), function (i) {
        return i.parentNode.textContent.trim();
      });
    }
    return Array.prototype.filter.call(e.options, function (o) { return e.id.slice(-3) === '_to' || o.selected; })
      .map(function (o) { return o.text; });
  }
  /* Een item met begin en eind op dezelfde dag (zoals uit de agenda) heeft geen weekdagen of
     dagelijkse tijden nodig: die rijen verdwijnen zolang ze op de standaard staan. */
  function vasteDag() {
    var s0 = v('id_start_0'), e0 = v('id_end_0');
    // Gekoppelde voorstelling zonder eigen datum: vanaf/tot worden bij opslaan op die dag gezet.
    var show = row('voorstelling') && row('voorstelling').style.display !== 'none' && v('id_voorstelling');
    var eenDag = !!((s0 && e0 && s0 === e0) || (show && !s0 && !e0));
    var alle = document.querySelectorAll('input[name=weekdays]');
    var aan = document.querySelectorAll('input[name=weekdays]:checked');
    var rows = { weekdays: alle.length === aan.length, time_from: !v('id_time_from'), time_to: !v('id_time_to') };
    Object.keys(rows).forEach(function (k) { var r = row(k); if (r) { r.style.display = eenDag && rows[k] ? 'none' : ''; } });
  }
  function samenvatting() {
    vasteDag();
    var box = document.getElementById('wt-wanneer');
    if (!box) { return; }
    var s0 = v('id_start_0'), s1 = v('id_start_1'), e0 = v('id_end_0'), e1 = v('id_end_1');
    var wanneer;
    if (s0 && e0 && s0 === e0) { wanneer = datum(s0) + ', ' + tijd(s1) + ' – ' + tijd(e1); }
    else if (s0 || e0) { wanneer = (s0 ? 'vanaf ' + datum(s0) + ' ' + tijd(s1) : 'vanaf nu') + (e0 ? ' tot ' + datum(e0) + ' ' + tijd(e1) : ''); }
    else { wanneer = 'altijd (geen begin- of einddatum)'; }
    var van = v('id_time_from'), tot = v('id_time_to');
    if (van || tot) { wanneer += ' · dagelijks ' + (tijd(van) || '00:00') + ' – ' + (tijd(tot) || '24:00'); }
    var waar = gekozen('id_groups').concat(gekozen('id_screens'));
    box.innerHTML = '';
    var a = document.createElement('div'); a.innerHTML = '<b>Wanneer:</b> '; a.appendChild(document.createTextNode(wanneer));
    var b = document.createElement('div'); b.innerHTML = '<b>Waar:</b> ';
    b.appendChild(document.createTextNode(waar.length ? waar.join(', ') : 'nog geen schermgroep of scherm gekozen'));
    box.appendChild(a); box.appendChild(b);
  }

  document.addEventListener('DOMContentLoaded', function () {
    var sel = document.getElementById('id_kind');
    if (sel) { sel.addEventListener('change', update); update(); }
    var form = document.getElementById('contentitem_form');
    if (form && document.getElementById('id_start_0')) {
      var box = document.createElement('div');
      box.id = 'wt-wanneer';
      box.className = 'wt-wanneer';
      var first = form.querySelector('fieldset');
      first.parentNode.insertBefore(box, first);
      form.addEventListener('input', samenvatting);
      form.addEventListener('change', samenvatting);
      form.addEventListener('click', function () { setTimeout(samenvatting, 50); });
      setTimeout(samenvatting, 300);  // na het opbouwen van de kieslijsten
    }
  });
})();
