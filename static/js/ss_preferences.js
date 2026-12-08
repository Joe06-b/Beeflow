/* Suivi sanitaire : bouton clair / sombre (le thème est appliqué dès le <head> par _preferences_tete.html). */
(function () {
  "use strict";
  var barre = document.getElementById("ss-prefs");
  if (!barre) return;
  document.body.appendChild(barre);          // hors du contenu : toujours au-dessus du pied de page
  var racine = document.documentElement;
  var bouton = barre.querySelector("[data-ss-theme-toggle]");

  function appliquer(theme) {
    racine.setAttribute("data-ss-theme", theme);
    var libelle = bouton.getAttribute(theme === "dark" ? "data-label-clair" : "data-label-sombre");
    bouton.setAttribute("aria-label", libelle);
    bouton.setAttribute("title", libelle);
    bouton.setAttribute("aria-pressed", theme === "dark" ? "true" : "false");
  }
  appliquer(racine.getAttribute("data-ss-theme") === "dark" ? "dark" : "light");

  bouton.addEventListener("click", function () {
    var theme = racine.getAttribute("data-ss-theme") === "dark" ? "light" : "dark";
    try { localStorage.setItem("ss_theme", theme); } catch (e) {}
    appliquer(theme);
  });
})();
