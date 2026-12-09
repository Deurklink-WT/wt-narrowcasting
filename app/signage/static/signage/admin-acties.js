/* Acties in lijsten: in plaats van Django's keuzelijst "Actie: ---" met een knop "Uitvoeren"
   verschijnt een balk met losse knoppen zodra je één of meer regels aanvinkt.
   Het oude formulier blijft onzichtbaar bestaan; een knop kiest de actie en verstuurt het. */
(function () {
  "use strict";

  function start() {
    var form = document.getElementById("changelist-form");
    if (!form) { return; }
    var balken = form.querySelectorAll(".actions");
    if (!balken.length) { return; }

    var select = form.querySelector('.actions select[name="action"]');
    var verstuur = form.querySelector('.actions button[name="index"]');
    if (!select || !verstuur) { return; }

    var acties = [];
    Array.prototype.forEach.call(select.options, function (o) {
      if (o.value) { acties.push({ waarde: o.value, tekst: o.value === "delete_selected" ? "Verwijderen" : o.textContent.trim() }); }
    });
    // Verwijderen altijd achteraan, los van de rest.
    acties.sort(function (a, b) { return (a.waarde === "delete_selected") - (b.waarde === "delete_selected"); });

    // In de lijst zelf (boven en eventueel onder): één regel uitleg of "2 geselecteerd", altijd even hoog,
    // zodat de lijst niet verspringt als je iets aanvinkt.
    var regels = [];
    Array.prototype.forEach.call(balken, function (balk) {
      balk.classList.add("wt-actiebalk");
      var regel = document.createElement("span");
      regel.className = "wt-actie-hint";
      balk.insertBefore(regel, balk.firstChild);
      regels.push(regel);
    });

    // De knoppen staan in een zwevende balk onderin beeld.
    var zwevend = document.createElement("div");
    zwevend.className = "wt-actie-zwevend";
    zwevend.setAttribute("role", "toolbar");
    zwevend.setAttribute("aria-label", "Acties voor de selectie");
    var teller = document.createElement("strong");
    teller.className = "wt-actie-teller";
    zwevend.appendChild(teller);
    acties.forEach(function (a) {
      var k = document.createElement("button");
      k.type = "button";
      k.className = "wt-actie-knop" + (a.waarde === "delete_selected" ? " wt-actie-gevaar" : "");
      k.textContent = a.tekst;
      k.addEventListener("click", function () {
        // Elke balk heeft z'n eigen keuzelijst (boven/onder): zet ze allemaal gelijk.
        Array.prototype.forEach.call(form.querySelectorAll('.actions select[name="action"]'), function (s) { s.value = a.waarde; });
        verstuur.click();
      });
      zwevend.appendChild(k);
    });
    var wis = document.createElement("button");
    wis.type = "button";
    wis.className = "wt-actie-wis";
    wis.textContent = "Selectie wissen";
    wis.addEventListener("click", function () {
      Array.prototype.forEach.call(form.querySelectorAll("#action-toggle, input.action-select"), function (c) {
        if (c.checked) { c.click(); }
      });
      var clear = form.querySelector(".actions .clear a");
      if (clear) { clear.click(); }
      bijwerken();
    });
    zwevend.appendChild(wis);
    form.appendChild(zwevend);

    var counter = form.querySelector(".action-counter");
    var totaal = counter ? parseInt(counter.getAttribute("data-actions-icnt"), 10) || 0 : 0;

    function bijwerken() {
      var n = form.querySelectorAll("input.action-select:checked").length;
      var alles = form.querySelector('input[name="select_across"]');
      if (alles && alles.value === "1" && totaal) { n = totaal; }
      var tekst = n + " geselecteerd";
      teller.textContent = tekst;
      regels.forEach(function (r) { r.textContent = n ? tekst + ": kies hieronder wat je ermee wilt doen." : "Vink regels aan om er iets mee te doen."; });
      Array.prototype.forEach.call(balken, function (b) { b.classList.toggle("wt-iets-gekozen", n > 0); });
      zwevend.classList.toggle("wt-zichtbaar", n > 0);
      document.body.classList.toggle("wt-actiebalk-open", n > 0);
    }

    // Django zet vinkjes soms zelf (alles aanvinken, shift-klik): daarom na elke klik even opnieuw tellen.
    form.addEventListener("click", function () { setTimeout(bijwerken, 0); });
    form.addEventListener("change", function () { setTimeout(bijwerken, 0); });
    bijwerken();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
})();
