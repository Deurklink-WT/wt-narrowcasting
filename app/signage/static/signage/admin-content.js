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
      file: kind === 'image' || kind === 'video' || kind === 'template',
      url: kind === 'webpage',
      rss_feed: kind === 'rss',
      rss_count: kind === 'rss' || kind === 'ov'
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
  document.addEventListener('DOMContentLoaded', function () {
    var sel = document.getElementById('id_kind');
    if (sel) { sel.addEventListener('change', update); update(); }
  });
})();
