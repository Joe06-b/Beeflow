/* =====================================================================
   BeeFlow — Seuils intelligents (formulaire d'un stock)
   Le bouton « Suggérer les seuils » interroge le serveur (JSON),
   remplit les champs seuil min / seuil max et affiche l'explication.
   ===================================================================== */
(function () {
  "use strict";

  var bouton = document.getElementById("btn-suggerer-seuils");
  var zone = document.getElementById("resultat-seuils");
  if (!bouton || !zone) return;

  var champCapacite = document.getElementById("id_capacite_max");
  var champType = document.getElementById("id_type_stock");
  var champMin = document.getElementById("id_seuil_alerte_min");
  var champMax = document.getElementById("id_seuil_alerte_max");

  function afficher(html, erreur) {
    zone.innerHTML = html;
    zone.classList.toggle("is-erreur", !!erreur);
    zone.hidden = false;
  }

  function echapper(texte) {
    var div = document.createElement("div");
    div.textContent = texte;
    return div.innerHTML;
  }

  bouton.addEventListener("click", function () {
    var params = new URLSearchParams({
      capacite: champCapacite ? champCapacite.value : "",
      type_stock: champType ? champType.value : "",
      stock: bouton.dataset.stock || ""
    });

    bouton.disabled = true;
    afficher("Analyse en cours…");

    fetch(bouton.dataset.url + "?" + params.toString(), { headers: { "Accept": "application/json" } })
      .then(function (reponse) {
        if (!reponse.ok) throw new Error("HTTP " + reponse.status);
        return reponse.json();
      })
      .then(function (d) {
        if (!d.ok) {
          afficher(echapper(d.erreur), true);
          return;
        }
        champMin.value = d.seuil_min;
        champMax.value = d.seuil_max;
        var titre = d.methode === "historique" ? "Seuils calculés à partir de l'historique" : "Seuils proposés selon le type de produit";
        var liste = d.explications.map(function (e) { return "<li>" + echapper(e) + "</li>"; }).join("");
        afficher(
          "<strong>" + titre + " :</strong> min " + String(d.seuil_min).replace(".", ",") +
          " m³ · max " + String(d.seuil_max).replace(".", ",") + " m³" +
          "<ul>" + liste + "</ul>" +
          "<span class=\"muted small\">Vous pouvez encore modifier les valeurs avant d'enregistrer.</span>"
        );
      })
      .catch(function () {
        afficher("Impossible de calculer les seuils pour le moment.", true);
      })
      .finally(function () {
        bouton.disabled = false;
      });
  });
})();