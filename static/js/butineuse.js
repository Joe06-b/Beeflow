/* Butineuse — abeille assistante du Suivi sanitaire (front office).
   Discute avec /suivis/butineuse/ : texte, valeur de bouton ou photo ; la réponse JSON contient
   messages, boutons (réponses rapides), liens, barres de probabilité, image et attente_photo. */
(function () {
  "use strict";
  function T(cle, defaut) { return (window.SS_TEXTES && window.SS_TEXTES[cle]) || defaut; }
  var racine = document.getElementById("butineuse");
  if (!racine) return;
  // Sortir le widget du contenu de la page : la zone principale crée un contexte d'empilement
  // (z-index) sous le pied de page, qui masquerait l'abeille.
  document.body.appendChild(racine);

  var url = racine.getAttribute("data-url");
  var lanceur = racine.querySelector(".bn-lanceur");
  var panneau = racine.querySelector(".bn-panneau");
  var fil = racine.querySelector(".bn-fil");
  var choix = racine.querySelector(".bn-choix");
  var form = racine.querySelector(".bn-saisie");
  var champ = form.querySelector("input[type=text]");
  var fichier = form.querySelector("input[type=file]");
  var envoyer = form.querySelector(".bn-envoyer");
  var csrf = racine.querySelector(".bn-csrf input[name=csrfmiddlewaretoken]").value;
  var demarre = false, occupe = false;

  function echapper(t) {
    return String(t).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }
  function miseEnForme(t) {           // **gras** et *italique* seulement, après échappement
    return echapper(t).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>").replace(/\*(.+?)\*/g, "<em>$1</em>");
  }
  function defiler() { fil.scrollTop = fil.scrollHeight; }
  function ajouter(el) { fil.appendChild(el); defiler(); return el; }
  function bulle(texte, qui) {
    var d = document.createElement("div");
    d.className = "bn-msg " + qui;
    d.innerHTML = qui === "bot" ? miseEnForme(texte) : echapper(texte);
    return ajouter(d);
  }

  function afficher(r) {
    (r.messages || []).forEach(function (m, i) {
      bulle(m, "bot");
      if (i === 0 && r.image) {         // la carte suit directement le résultat de la photo
        var d = bulle(T("bn_zones", "Zones qui ont fait penser au varroa (en rouge) :"), "bot");
        var img = document.createElement("img");
        img.src = r.image; img.alt = T("bn_carte", "Carte des zones décisives sur la photo");
        img.addEventListener("load", defiler);
        d.appendChild(img);
      }
    });
    if (r.barres && r.barres.length) {
      var carte = document.createElement("div");
      carte.className = "bn-carte";
      r.barres.forEach(function (b) {
        var ligne = document.createElement("div");
        ligne.className = "bn-barre";
        ligne.innerHTML = "<div><span>" + echapper(b.label) + "</span><span>" + Number(b.pct) + " %</span></div>"
          + '<div class="bn-piste"><i style="width:' + Math.max(0, Math.min(100, Number(b.pct))) + '%"></i></div>';
        carte.appendChild(ligne);
      });
      ajouter(carte);
    }
    if (r.liens && r.liens.length) {
      var liens = document.createElement("div");
      liens.className = "bn-liens";
      r.liens.forEach(function (l) {
        var a = document.createElement("a");
        a.href = l.url; a.textContent = l.label;
        liens.appendChild(a);
      });
      ajouter(liens);
    }
    choix.innerHTML = "";
    (r.boutons || []).forEach(function (b) {
      var btn = document.createElement("button");
      btn.type = "button"; btn.textContent = b.label;
      btn.addEventListener("click", function () { parler(b.valeur, b.label); });
      choix.appendChild(btn);
    });
    racine.classList.toggle("attend-photo", !!r.attente_photo);
  }

  function appeler(options) {
    occupe = true; envoyer.disabled = true; choix.innerHTML = "";
    var ecrit = ajouter(Object.assign(document.createElement("div"), { className: "bn-ecrit", innerHTML: "<i></i><i></i><i></i>" }));
    return fetch(url, Object.assign({ credentials: "same-origin", headers: { "X-CSRFToken": csrf } }, options))
      .then(function (rep) { if (!rep.ok) throw new Error(rep.status); return rep.json(); })
      .then(function (r) { ecrit.remove(); afficher(r); })
      .catch(function () { ecrit.remove(); bulle(T("bn_erreur", "Oups, je n'ai pas pu répondre. Réessayez dans un instant."), "bot"); })
      .finally(function () { occupe = false; envoyer.disabled = false; champ.focus(); });
  }

  function parler(valeur, affiche) {
    if (occupe || !valeur) return;
    bulle(affiche || valeur, "moi");
    var donnees = new FormData();
    donnees.append("message", valeur);
    appeler({ method: "POST", body: donnees });
  }

  function ouvrir() {
    panneau.hidden = false;
    racine.classList.add("is-ouvert");
    racine.classList.remove("is-aide");
    lanceur.setAttribute("aria-expanded", "true");
    if (!demarre) { demarre = true; appeler({ method: "GET" }); }
    champ.focus();
  }
  function fermer() {
    panneau.hidden = true;
    racine.classList.remove("is-ouvert");
    lanceur.setAttribute("aria-expanded", "false");
    lanceur.focus();
  }

  lanceur.addEventListener("click", ouvrir);
  racine.querySelector("[data-bn=fermer]").addEventListener("click", fermer);
  racine.querySelector("[data-bn=reset]").addEventListener("click", function () {
    if (occupe) return;
    fil.innerHTML = ""; appeler({ method: "GET" });
  });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape" && !panneau.hidden) fermer(); });

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var t = champ.value.trim();
    if (!t) return;
    champ.value = "";
    parler(t);
  });

  fichier.addEventListener("change", function () {
    var f = fichier.files && fichier.files[0];
    if (!f || occupe) return;
    var apercu = document.createElement("img");
    apercu.className = "bn-photo-envoyee"; apercu.alt = T("bn_photo", "Photo envoyée");
    apercu.src = URL.createObjectURL(f);
    ajouter(apercu);
    var donnees = new FormData();
    donnees.append("photo", f);
    fichier.value = "";
    appeler({ method: "POST", body: donnees });
  });

  // Petite bulle « Besoin d'aide ? » quelques secondes après l'arrivée sur la page
  setTimeout(function () { if (!demarre) racine.classList.add("is-aide"); }, 1500);
  setTimeout(function () { racine.classList.remove("is-aide"); }, 7000);
})();
