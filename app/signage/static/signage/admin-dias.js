/* Slideshow: dia's verslepen om de volgorde te wijzigen. Het veld 'volgorde' wordt vanzelf bijgewerkt. */
(function () {
  'use strict';
  function init() {
    var tbody = document.querySelector('.wt-dias tbody');
    if (!tbody) { return; }
    function rows() {
      return Array.prototype.filter.call(tbody.querySelectorAll('tr.form-row'), function (r) {
        return !r.classList.contains('empty-form');
      });
    }
    function nummer() {
      rows().forEach(function (r, i) {
        var v = r.querySelector('input[name$="-volgorde"]');
        var inh = r.querySelector('select[name$="-inhoud"]');
        var med = r.querySelector('select[name$="-media"]');
        var gevuld = (inh && inh.value) || (med && med.value);
        if (v && (r.classList.contains('has_original') || gevuld)) { v.value = (i + 1) * 10; }
      });
    }
    var sleep = null;
    function maak(r) {
      if (r.dataset.sleepbaar) { return; }
      r.dataset.sleepbaar = '1';
      r.draggable = true;
      var greep = document.createElement('span');
      greep.textContent = '☰ ';
      greep.title = 'Slepen om de volgorde te wijzigen';
      greep.style.cursor = 'grab';
      var cel = r.querySelector('td.field-volgorde') || r.querySelector('td');
      cel.insertBefore(greep, cel.firstChild);
      r.addEventListener('dragstart', function () { sleep = r; r.style.opacity = '0.4'; });
      r.addEventListener('dragend', function () { r.style.opacity = ''; sleep = null; nummer(); });
      r.addEventListener('dragover', function (e) {
        e.preventDefault();
        if (!sleep || sleep === r) { return; }
        var box = r.getBoundingClientRect();
        tbody.insertBefore(sleep, (e.clientY - box.top) > box.height / 2 ? r.nextSibling : r);
      });
    }
    rows().forEach(maak);
    // Nieuwe rijen (via 'dia toevoegen') ook sleepbaar maken
    new MutationObserver(function () { rows().forEach(maak); }).observe(tbody, { childList: true });
    var form = tbody.closest('form');
    if (form) { form.addEventListener('submit', nummer); }
  }
  if (document.readyState === 'loading') { document.addEventListener('DOMContentLoaded', init); } else { init(); }
})();
