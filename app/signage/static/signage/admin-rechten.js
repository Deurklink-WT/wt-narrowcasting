/* Groepen: vinkjes in de rechtentabel. Wijzigen/toevoegen/verwijderen zet "zien" aan; "zien" uit zet de rest uit. */
(function () {
  'use strict';
  document.addEventListener('DOMContentLoaded', function () {
    var tabel = document.querySelector('table.wt-rechten');
    if (!tabel) { return; }
    tabel.addEventListener('change', function (e) {
      var v = e.target;
      if (v.dataset.kolom) {
        tabel.querySelectorAll('input[data-actie="' + v.dataset.kolom + '"]').forEach(function (c) {
          c.checked = v.checked;
          c.dispatchEvent(new Event('change', { bubbles: true }));
        });
        return;
      }
      var rij = v.closest('tr');
      if (!rij || !v.dataset.actie) { return; }
      if (v.checked && v.dataset.actie !== 'view') {
        rij.querySelector('input[data-actie="view"]').checked = true;
      }
      if (!v.checked && v.dataset.actie === 'view') {
        rij.querySelectorAll('input[data-actie]').forEach(function (c) { c.checked = false; });
      }
    });
  });
})();
