/* Live voorbeeld (staand en liggend) in het formulier van een sjabloon en van inhoud. */
(function () {
  'use strict';
  function val(id) { var e = document.getElementById(id); return e ? e.value : null; }
  function chk(id) { var e = document.getElementById(id); return e ? (e.checked ? '1' : '0') : null; }

  document.addEventListener('DOMContentLoaded', function () {
    var form = document.querySelector('#sjabloon_form, #contentitem_form');
    if (!form) { return; }
    var isInhoud = form.id === 'contentitem_form';
    var m = /\/sjabloon\/(\d+)\/change\//.exec(location.pathname);
    var eigenPk = m ? m[1] : '0';

    var box = document.createElement('div');
    box.className = 'wt-voorbeeld';
    box.innerHTML = '<div class="wt-voorbeeld-kop">Voorbeeld <span>verandert mee terwijl je typt · voorbeeldtekst in plaats van lege velden</span></div>' +
      '<div class="wt-voorbeeld-schermen">' +
      '<div><iframe class="staand" title="Voorbeeld staand"></iframe><small>staand</small></div>' +
      '<div><iframe class="liggend" title="Voorbeeld liggend"></iframe><small>liggend</small></div></div>' +
      '<div class="wt-voorbeeld-leeg">Kies een sjabloon om het voorbeeld te zien.</div>';
    var anker = form.querySelector('fieldset');
    anker.parentNode.insertBefore(box, anker.nextSibling);
    var frames = box.querySelectorAll('iframe');
    var leeg = box.querySelector('.wt-voorbeeld-leeg');

    function url() {
      var pk = eigenPk, p = new URLSearchParams();
      p.set('live', '1');
      if (isInhoud) {
        if (val('id_kind') !== 'template') { return null; }
        pk = val('id_sjabloon');
        if (!pk) { return ''; }
        p.set('inhoud', '1');
        ['kicker', 'heading', 'subheading', 'info_rows', 'arrow', 'media', 'voorstelling'].forEach(function (f) {
          var v = val('id_' + f); if (v !== null) { p.set(f, v); }
        });
      } else {
        ['layout', 'color', 'kicker', 'heading', 'subheading', 'info_rows', 'media'].forEach(function (f) {
          var v = val('id_' + f); if (v !== null) { p.set(f, v); }
        });
        p.set('logo', chk('id_show_logo')); p.set('bar', chk('id_show_bar'));
      }
      return '/voorbeeld/sjabloon/' + pk + '/?' + p.toString();
    }

    var timer = null, laatste = '';
    function ververs() {
      var u = url();
      box.hidden = u === null;
      if (u === null) { return; }
      leeg.hidden = !!u;
      box.querySelector('.wt-voorbeeld-schermen').hidden = !u;
      if (!u || u === laatste) { return; }
      laatste = u;
      frames[0].src = u + '&orientation=portrait';
      frames[1].src = u + '&orientation=landscape';
    }
    function later() { clearTimeout(timer); timer = setTimeout(ververs, 600); }
    form.addEventListener('input', later);
    form.addEventListener('change', later);
    // Keuzes via de zoeklijst (Media) geven een jQuery-event.
    if (window.django && django.jQuery) { django.jQuery(form).on('select2:select select2:clear', later); }
    ververs();
  });
})();
