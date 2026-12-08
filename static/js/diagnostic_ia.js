/* Diagnostic IA (Suivi sanitaire) : aperçu de la photo, compteur de symptômes,
   état « analyse en cours » et animation des barres de probabilité. */
(function () {
  "use strict";

  // Aperçu de la photo choisie (ou glissée-déposée)
  document.querySelectorAll("[data-ia-drop]").forEach(function (zone) {
    var input = zone.querySelector("input[type=file]");
    var apercu = zone.querySelector(".ia-drop-preview");
    var nom = zone.querySelector(".ia-drop-name");
    if (!input) return;
    input.addEventListener("change", function () {
      var f = input.files && input.files[0];
      if (!f) return;
      if (nom) nom.textContent = f.name + " (" + Math.round(f.size / 1024) + " Ko)";
      var lecteur = new FileReader();
      lecteur.onload = function (e) {
        apercu.style.backgroundImage = "url('" + e.target.result + "')";
        apercu.classList.add("has-img");
      };
      lecteur.readAsDataURL(f);
    });
    ["dragenter", "dragover"].forEach(function (t) { zone.addEventListener(t, function () { zone.classList.add("is-over"); }); });
    ["dragleave", "drop"].forEach(function (t) { zone.addEventListener(t, function () { zone.classList.remove("is-over"); }); });
  });

  // Nombre de symptômes cochés
  var compteur = document.getElementById("ia-nb-symptomes");
  function compter() {
    if (compteur) compteur.textContent = document.querySelectorAll(".ia-symptomes input:checked").length;
  }
  document.querySelectorAll(".ia-symptomes input").forEach(function (c) { c.addEventListener("change", compter); });
  compter();

  // Bouton « analyse en cours » (la carte des zones prend une à deux secondes)
  var form = document.getElementById("ia-form");
  if (form) form.addEventListener("submit", function () {
    form.classList.add("is-busy");
    document.querySelectorAll("[data-ia-submit]").forEach(function (b) { b.classList.add("is-busy"); b.setAttribute("aria-disabled", "true"); });
  });

  // Barres animées (largeur lue dans data-w)
  requestAnimationFrame(function () {
    document.querySelectorAll(".ia-fill[data-w]").forEach(function (b) { b.style.width = b.getAttribute("data-w") + "%"; });
  });
})();
