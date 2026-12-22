/* Plan intelligent des zones (US 5.10).
   - Clic, Entrée ou Espace sur un hexagone : fiche de la zone (résumé, puis
     « Voir le détail de l'analyse »).
   - Flèches : zone visible suivante / précédente (ordre du score) ; Échap : synthèse.
   - Survol ou focus : fiche rapide ; tactile : 1er toucher = fiche rapide,
     2e toucher = fiche détaillée.
   - Filtres combinés (classe, végétation, risque, état) et nombres mis à jour ;
     recherche par nom avec mise en évidence et centrage de la zone.
   Données lues dans le JSON généré par le serveur (résultats enregistrés et
   résumé déterministe) ; aucun appel réseau, aucune valeur estimée. Texte
   inséré par textContent uniquement (aucune injection de HTML). */
(function () {
  "use strict";
  var donnees = document.getElementById("env-points-plan");
  var fiche = document.querySelector("[data-fiche-zone]");
  var plan = document.querySelector("[data-plan-zones]");
  if (!donnees || !fiche || !plan) return;
  var SVG = "http://www.w3.org/2000/svg";
  var reduireAnimations = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var points = {};
  JSON.parse(donnees.textContent).forEach(function (p) { points[p.id] = p; });
  var synthese = fiche.querySelector("[data-synthese-plan]");
  var figure = document.querySelector("[data-figure-plan]");
  var bulle = document.querySelector("[data-infobulle-plan]");
  var etatFiltre = document.querySelector("[data-etat-filtre-texte]");
  var toutAfficher = document.querySelector("[data-tout-afficher]");
  var filtres = Array.prototype.slice.call(document.querySelectorAll("[data-filtre-classe]"));
  var carte = el("div", null, "env-plan-carte");
  carte.hidden = true;
  fiche.appendChild(carte);
  var courant = null;

  function el(tag, texte, classe) {
    var n = document.createElement(tag);
    if (texte !== undefined && texte !== null) n.textContent = texte;
    if (classe) n.className = classe;
    return n;
  }
  function svgEl(tag, attributs, parent) {
    var n = document.createElementNS(SVG, tag);
    Object.keys(attributs || {}).forEach(function (a) { n.setAttribute(a, attributs[a]); });
    if (parent) parent.appendChild(n);
    return n;
  }
  function fr(valeur, decimales) { return Number(valeur).toFixed(decimales).replace(".", ","); }
  function hexagones() { return Array.prototype.slice.call(plan.querySelectorAll(".env-eval-point")); }
  function hexagone(id) { return plan.querySelector('.env-eval-point[data-zone="' + String(id) + '"]'); }
  function liens(id) {
    return plan.querySelectorAll('[data-lien-zone="' + id + '"], [data-position-reelle="' + id + '"]');
  }

  function resume(p) {
    var e = p.evaluation;
    if (!e) return "Non évaluée";
    if (e.score === null) return e.classe;
    return fr(e.score, 1) + "/100 · " + e.classe + (e.partielle ? " · évaluation partielle" : "");
  }

  /* ---- Fiche de la zone ---- */
  function anneau(p) {
    var e = p.evaluation, r = 40, longueur = 2 * Math.PI * r;
    var css = e ? e.css : "non-evaluee";
    var s = svgEl("svg", { width: "104", height: "104", viewBox: "0 0 104 104", "class": "env-fiche-anneau env-classe-" + css, "aria-hidden": "true" });
    svgEl("circle", { cx: "52", cy: "52", r: String(r), "class": "env-anneau-fond" }, s);
    if (e && e.score !== null) {
      svgEl("circle", { cx: "52", cy: "52", r: String(r), "class": "env-anneau-valeur",
        "stroke-dasharray": (longueur * Math.min(Math.max(e.score, 0), 100) / 100).toFixed(1) + " " + longueur.toFixed(1),
        transform: "rotate(-90 52 52)" }, s);
    }
    svgEl("text", { x: "52", y: "56", "text-anchor": "middle", "class": "env-anneau-score" }, s).textContent =
      !e ? "?" : (e.score === null ? "—" : fr(e.score, 1));
    svgEl("text", { x: "52", y: "73", "text-anchor": "middle", "class": "env-anneau-unite" }, s).textContent =
      e && e.score !== null ? "/ 100" : "";
    return s;
  }
  function jauge(libelle, valeur, classe) {
    var d = el("div", null, "env-fiche-jauge" + (classe ? " " + classe : ""));
    d.appendChild(document.createTextNode(libelle + " "));
    d.appendChild(el("strong", Math.round(valeur) + "\u00a0%"));
    var barre = el("div", null, "env-barre");
    var remplissage = el("span");
    remplissage.style.width = Math.min(Math.max(valeur, 0), 100) + "%";
    barre.appendChild(remplissage);
    d.appendChild(barre);
    return d;
  }
  function puces(titre, valeurs, classe, signe) {
    if (!valeurs || !valeurs.length) return null;
    var bloc = el("div", null, "env-fiche-facteurs");
    bloc.appendChild(el("p", titre));
    var liste = el("div", null, "env-fiche-puces");
    valeurs.forEach(function (v) { liste.appendChild(el("span", signe + " " + v, "env-fiche-puce " + classe)); });
    bloc.appendChild(liste);
    return bloc;
  }
  // Une phrase courte par critère (ia/resume_zone.py), l'état est aussi annoncé en texte.
  var ETATS = { favorable: "Atout", intermediaire: "Moyen", defavorable: "Frein", absent: "Non évalué" };
  function lectures(liste) {
    var bloc = el("div", null, "env-fiche-lectures");
    bloc.setAttribute("data-lectures-criteres", "");
    bloc.appendChild(el("h4", "Critères en bref"));
    var ul = el("ul", null, "env-lectures");
    liste.forEach(function (c) {
      var li = el("li", null, "env-lecture is-" + c.etat);
      li.setAttribute("data-critere", c.nom);
      li.appendChild(el("span", ETATS[c.etat] || "", "env-lecture-etat"));
      var texte = el("span", c.phrase, "env-lecture-texte");
      if (c.prudence) texte.appendChild(el("span", " " + c.prudence, "env-lecture-prudence"));
      li.appendChild(texte);
      ul.appendChild(li);
    });
    bloc.appendChild(ul);
    return bloc;
  }
  function criteres(e) {
    var ul = el("ul", null, "env-eval-fiche-criteres");
    ul.setAttribute("aria-label", "Critères (poids), notes et valeurs utilisées");
    e.criteres.forEach(function (c) {
      var li = el("li");
      var nom = el("span", c.libelle + " ");
      nom.appendChild(el("span", "(poids " + c.poids + ")", "env-poids"));
      li.appendChild(nom);
      if (c.note === null) {
        li.appendChild(el("span", "non évalué", "is-absent"));
        li.appendChild(el("span", "", "env-note"));
      } else {
        var barre = el("span", null, "env-barre");
        var remplissage = el("span");
        remplissage.style.width = Math.min(Math.max(c.note, 0), 100) + "%";
        barre.appendChild(remplissage);
        li.appendChild(barre);
        li.appendChild(el("span", c.note + "\u00a0%", "env-note"));
      }
      var valeur = c.note === null ? c.motif : c.detail;
      if (valeur) li.appendChild(el("span", valeur, "env-critere-valeur" + (c.note === null ? " is-absent" : "")));
      ul.appendChild(li);
    });
    return ul;
  }

  function detailAnalyse(p) {
    var e = p.evaluation;
    var d = el("details", null, "env-fiche-detail");
    d.setAttribute("data-detail-analyse", "");
    d.appendChild(el("summary", "Voir le détail de l'analyse"));
    var corps = el("div", null, "env-fiche-detail-corps");
    corps.appendChild(jauge("Complétude", e.completude, "is-completude"));
    corps.appendChild(jauge("Fiabilité", e.fiabilite, "is-fiabilite"));
    corps.appendChild(el("p", "Fiabilité = complétude × fraîcheur du relevé de terrain.", "muted env-fiche-note"));
    corps.appendChild(el("h4", "Critères et pondérations"));
    corps.appendChild(criteres(e));
    [puces("Facteurs favorables", e.favorables, "is-plus", "+"),
     puces("Facteurs défavorables", e.defavorables, "is-moins", "−"),
     puces("Données manquantes", e.manquants, "is-manque", "?")]
      .forEach(function (n) { if (n) corps.appendChild(n); });
    if (e.risques && e.risques.length) {
      corps.appendChild(el("h4", "Limites de l'évaluation"));
      var ul = el("ul", null, "env-eval-risques");
      e.risques.forEach(function (r) { ul.appendChild(el("li", r)); });
      corps.appendChild(ul);
    }
    if (e.climat) {
      corps.appendChild(el("p", "Référence climatique : réanalyse " + e.climat.source + " " + e.climat.periode +
        ", cellule à " + fr(e.climat.distance_km, 1) + " km du point de la zone" +
        (e.climat.ancienne ? " (référence ancienne, terminée depuis plus de 15 ans)." : "."), "env-fiche-climat"));
    } else {
      corps.appendChild(el("p", "Aucune référence climatique exploitable : critères climatiques non évalués.", "env-fiche-climat"));
    }
    if (e.explication) {
      corps.appendChild(el("h4", "Explication complète"));
      corps.appendChild(el("p", e.explication, "env-fiche-explication"));
    }
    d.appendChild(corps);
    return d;
  }

  function afficher(id, options) {
    var p = points[id];
    if (!p) return;
    courant = String(id);
    var e = p.evaluation;
    carte.replaceChildren();
    var retour = el("button", "← Synthèse de l'évaluation", "env-fiche-retour");
    retour.type = "button";
    retour.addEventListener("click", function () { revenir(true); });
    carte.appendChild(retour);
    var titre = el("h3", p.nom);
    titre.setAttribute("data-env-sans-traduction", "");  // nom de zone : jamais traduit
    carte.appendChild(titre);

    var tete = el("div", null, "env-fiche-tete");
    tete.appendChild(anneau(p));
    var notes = el("div", null, "env-fiche-notes");
    if (!e) {
      notes.appendChild(el("span", "Non évaluée", "badge env-classe-non-evaluee"));
      notes.appendChild(el("span", "Aucun score n'a encore été calculé pour cette zone.", "muted"));
    } else {
      notes.appendChild(el("span", e.classe, "badge env-classe-" + e.css));
      if (e.partielle) notes.appendChild(el("span", "Évaluation partielle : complétude " + Math.round(e.completude) + "\u00a0%", "env-eval-partielle"));
      if (e.plafond_critique) notes.appendChild(el("span", "Risque critique : score plafonné.", "env-fiche-alerte"));
      notes.appendChild(el("span", "Fiabilité " + Math.round(e.fiabilite) + "\u00a0%", "muted"));
    }
    tete.appendChild(notes);
    carte.appendChild(tete);

    if (e && e.resume) {
      carte.appendChild(el("p", e.resume.texte, "env-fiche-resume"));
      carte.appendChild(lectures(e.resume.criteres));
      if (e.resume.recommandations.length) {
        var reco = el("div", null, "env-fiche-reco");
        reco.appendChild(el("h4", "Recommandations"));
        var ul = el("ul");
        e.resume.recommandations.forEach(function (r) { ul.appendChild(el("li", r)); });
        reco.appendChild(ul);
        carte.appendChild(reco);
      }
    }
    if (!e && p.surface !== null && p.surface !== undefined) {
      carte.appendChild(el("p", "Surface déclarée : " + Number(p.surface).toLocaleString("fr-FR", { maximumFractionDigits: 2 }) + " ha", "muted"));
    }
    if (e) carte.appendChild(detailAnalyse(p));
    var a = el("a", "Ouvrir la fiche de la zone →", "env-eval-lien");
    a.href = p.url;
    carte.appendChild(a);

    if (synthese) synthese.hidden = true;
    carte.hidden = false;
    hexagones().forEach(function (g) {
      var choisi = g.getAttribute("data-zone") === courant;
      g.classList.toggle("is-selected", choisi);
      liens(g.getAttribute("data-zone")).forEach(function (n) { n.classList.toggle("is-actif", choisi); });
    });
    // Panneau sous la carte (petits écrans) : l'amener à l'écran.
    if (options && options.defiler) {
      var cadre = fiche.getBoundingClientRect();
      if (cadre.top > window.innerHeight - 80 || cadre.bottom < 0) {
        fiche.scrollIntoView({ behavior: reduireAnimations ? "auto" : "smooth", block: "start" });
      }
    }
  }

  function revenir(rendreFocus) {
    var precedent = courant;
    courant = null;
    carte.hidden = true;
    carte.replaceChildren();
    if (synthese) synthese.hidden = false;
    hexagones().forEach(function (g) { g.classList.remove("is-selected"); });
    plan.querySelectorAll(".is-actif").forEach(function (n) { n.classList.remove("is-actif"); });
    if (rendreFocus && precedent && hexagone(precedent)) hexagone(precedent).focus();
  }

  /* ---- Fiche rapide (survol, focus, premier toucher) ---- */
  var minuterieBulle = null;
  var bulleZone = null;      // zone dont la fiche rapide est affichée
  function ligneFiche(dl, terme, valeur) {
    dl.appendChild(el("dt", terme));
    dl.appendChild(el("dd", valeur));
  }
  function montrerBulle(g, tactile) {
    if (!bulle) return;
    var p = points[g.getAttribute("data-zone")];
    if (!p) return;
    var e = p.evaluation;
    var dl = el("dl", null, "env-fiche-rapide-liste");
    ligneFiche(dl, "Végétation", p.vegetation || "Non renseignée");
    ligneFiche(dl, "Surface", p.surface !== null && p.surface !== undefined
      ? Number(p.surface).toLocaleString("fr-FR", { maximumFractionDigits: 2 }) + " ha" : "Non renseignée");
    ligneFiche(dl, "Score", !e ? "Non évaluée"
      : (e.score === null ? "Aucun score (" + e.classe.toLowerCase() + ")" : fr(e.score, 1) + "/100 · " + e.classe));
    ligneFiche(dl, "Risque", p.risque || "Non renseigné");
    if (e) ligneFiche(dl, "Fiabilité", Math.round(e.fiabilite) + "\u00a0%");
    var nomZone = el("strong", p.nom, "env-fiche-rapide-nom");
    nomZone.setAttribute("data-env-sans-traduction", "");  // nom de zone : jamais traduit
    var contenu = [nomZone, dl];
    if (e && e.partielle) contenu.push(el("p", "Évaluation partielle : complétude " + Math.round(e.completude) + "\u00a0%", "env-fiche-rapide-note"));
    contenu.push(el("p", tactile ? "Touchez à nouveau la zone pour ouvrir la fiche détaillée."
                                 : "Cliquez pour ouvrir la fiche détaillée.", "env-fiche-rapide-aide"));
    bulle.replaceChildren.apply(bulle, contenu);
    clearTimeout(minuterieBulle);
    bulle.hidden = false;
    // Position (fenêtre) : au-dessus de l'hexagone, sinon en dessous ; jamais hors de l'écran.
    var zone = g.querySelector(".env-eval-forme").getBoundingClientRect();
    var l = bulle.offsetWidth, h = bulle.offsetHeight, marge = 8;
    var gauche = Math.min(Math.max(zone.left + zone.width / 2 - l / 2, marge), window.innerWidth - l - marge);
    var haut = zone.top - h - 10;
    if (haut < marge) haut = Math.min(zone.bottom + 10, window.innerHeight - h - marge);
    bulle.style.left = Math.max(gauche, marge) + "px";
    bulle.style.top = Math.max(haut, marge) + "px";
    bulle.classList.add("is-visible");
    bulleZone = g.getAttribute("data-zone");
    bulleTactile = !!tactile;
  }
  function cacherBulle() {
    if (!bulle || bulle.hidden) return;
    bulle.classList.remove("is-visible");
    bulleZone = null;
    clearTimeout(minuterieBulle);
    minuterieBulle = setTimeout(function () { bulle.hidden = true; }, reduireAnimations ? 0 : 160);
  }
  // Défilement : la fiche suit la zone ayant le focus clavier ou l'aperçu tactile ; sinon elle se ferme.
  var bulleTactile = false;
  function suivreDefilement() {
    if (!bulle || bulle.hidden || bulleZone === null) return;
    var g = hexagone(bulleZone);
    if (g && (document.activeElement === g || apercu === bulleZone)) montrerBulle(g, bulleTactile);
    else cacherBulle();
  }
  window.addEventListener("scroll", suivreDefilement, { passive: true });
  if (figure) {
    var defilement = figure.querySelector(".env-eval-defilement");
    if (defilement) defilement.addEventListener("scroll", suivreDefilement, { passive: true });
  }

  /* ---- Interactions du plan ---- */
  // Tactile : premier toucher = fiche rapide, second toucher sur la même zone = fiche détaillée.
  var pointeur = "mouse";
  var apercu = null;
  function finirApercu() {
    if (apercu !== null && hexagone(apercu)) hexagone(apercu).classList.remove("is-apercu");
    apercu = null;
  }
  plan.addEventListener("pointerdown", function (ev) { pointeur = ev.pointerType || "mouse"; });
  plan.addEventListener("click", function (ev) {
    var g = ev.target.closest(".env-eval-point");
    if (!g || g.classList.contains("is-estompe")) return;
    var id = g.getAttribute("data-zone");
    if (pointeur === "touch" && apercu !== id) {
      finirApercu();
      apercu = id;
      g.classList.add("is-apercu");
      montrerBulle(g, true);
      return;
    }
    finirApercu();
    cacherBulle();
    afficher(id, { defiler: true });
  });
  document.addEventListener("pointerdown", function (ev) {
    if (!ev.target.closest || !ev.target.closest("[data-plan-zones]")) { finirApercu(); cacherBulle(); }
  });
  plan.addEventListener("keydown", function (ev) {
    var g = ev.target.closest(".env-eval-point");
    if (!g) return;
    if (ev.key === "Enter" || ev.key === " ") {
      ev.preventDefault();
      cacherBulle();
      afficher(g.getAttribute("data-zone"), { defiler: true });
    } else if (["ArrowRight", "ArrowDown", "ArrowLeft", "ArrowUp"].indexOf(ev.key) !== -1) {
      ev.preventDefault();
      var visibles = hexagones().filter(function (h) { return !h.classList.contains("is-estompe"); });
      if (!visibles.length) return;
      var pas = (ev.key === "ArrowRight" || ev.key === "ArrowDown") ? 1 : -1;
      var i = visibles.indexOf(g);
      visibles[(i + pas + visibles.length) % visibles.length].focus();
    } else if (ev.key === "Escape") {
      ev.preventDefault();
      cacherBulle();
      revenir(false);
    }
  });
  fiche.addEventListener("keydown", function (ev) {
    if (ev.key === "Escape" && courant !== null) { ev.preventDefault(); revenir(true); }
  });
  plan.addEventListener("mouseover", function (ev) {
    var g = ev.target.closest(".env-eval-point");
    if (g && pointeur !== "touch" && !g.classList.contains("is-estompe")) {
      montrerBulle(g, false);
      liens(g.getAttribute("data-zone")).forEach(function (n) { n.classList.add("is-survol"); });
    }
  });
  plan.addEventListener("mouseout", function (ev) {
    var g = ev.target.closest(".env-eval-point");
    if (g && !g.contains(ev.relatedTarget)) {
      var focusZone = document.activeElement && document.activeElement.getAttribute
        ? document.activeElement.getAttribute("data-zone") : null;
      if (apercu === null && (focusZone === null || focusZone !== bulleZone)) cacherBulle();
      liens(g.getAttribute("data-zone")).forEach(function (n) { n.classList.remove("is-survol"); });
    }
  });
  // Après un défilement (fiche rapide masquée), le moindre mouvement sur la zone la réaffiche.
  plan.addEventListener("mousemove", function (ev) {
    if (pointeur === "touch") return;
    var g = ev.target.closest(".env-eval-point");
    if (g && !g.classList.contains("is-estompe") && bulleZone !== g.getAttribute("data-zone")) montrerBulle(g, false);
  });
  plan.addEventListener("focusin", function (ev) {
    var g = ev.target.closest(".env-eval-point");
    if (g && pointeur !== "touch") montrerBulle(g, false);
  });
  plan.addEventListener("focusout", function () { if (apercu === null) cacherBulle(); });
  // Retour à la souris après un usage tactile (appareils hybrides).
  document.addEventListener("pointermove", function (ev) { if (ev.pointerType === "mouse") pointeur = "mouse"; });

  /* Indicateur « zone la plus favorable », meilleures zones et liste complète. */
  document.addEventListener("click", function (ev) {
    var bouton = ev.target.closest("[data-selectionner-zone], [data-ouvrir-zone]");
    if (!bouton) return;
    var id = bouton.getAttribute("data-selectionner-zone") || bouton.getAttribute("data-ouvrir-zone");
    var g = hexagone(id);
    if (g && g.classList.contains("is-estompe")) reinitialiserFiltres();   // zone masquée : on la rend visible
    afficher(id, { defiler: true });
    if (g) g.focus({ preventScroll: true });
  });

  /* ---- Mise en évidence et centrage d'une zone ---- */
  var minuterieTrouvee = null;
  function mettreEnEvidence(id) {
    var g = hexagone(id);
    if (!g) return;
    hexagones().forEach(function (h) { h.classList.remove("is-trouvee"); });
    void g.getBoundingClientRect();          // relance l'animation si la même zone est retrouvée
    g.classList.add("is-trouvee");
    clearTimeout(minuterieTrouvee);
    minuterieTrouvee = setTimeout(function () { g.classList.remove("is-trouvee"); }, 2600);
  }
  function centrer(id) {
    var g = hexagone(id);
    if (!g || !figure) return;
    var cadre = figure.querySelector(".env-eval-defilement");
    if (cadre && cadre.scrollWidth > cadre.clientWidth) {   // plan plus large que l'écran
      var r = g.getBoundingClientRect(), c = cadre.getBoundingClientRect();
      cadre.scrollTo({ left: cadre.scrollLeft + (r.left + r.width / 2) - (c.left + c.width / 2),
                       behavior: reduireAnimations ? "auto" : "smooth" });
    }
    var rf = figure.getBoundingClientRect();
    if (rf.top < 0 || rf.bottom > window.innerHeight) {
      figure.scrollIntoView({ behavior: reduireAnimations ? "auto" : "smooth", block: "nearest" });
    }
  }

  /* ---- Filtres combinés : classes (légende), végétation, risque, état ---- */
  var selecteurs = Array.prototype.slice.call(document.querySelectorAll("[data-filtre-critere]"));
  var comptes = {};
  Array.prototype.forEach.call(document.querySelectorAll("[data-compte]"), function (n) {
    comptes[n.getAttribute("data-compte")] = n;
  });
  function valeurCritere(p, critere) {
    if (critere === "vegetation") return p.vegetation_code || "-";
    if (critere === "risque") return p.risque_code || "-";
    return p.etat;
  }
  function correspondCriteres(p) {
    return selecteurs.every(function (s) { return !s.value || valeurCritere(p, s.getAttribute("data-filtre-critere")) === s.value; });
  }
  function libelleFiltre(b) {
    return b.textContent.replace(/\s+\d+\s*$/, "").trim();
  }
  function libelleOption(s) {
    return s.options[s.selectedIndex].textContent.replace(/\s*\(\d+\)\s*$/, "");
  }
  function appliquerFiltres() {
    var masquees = {};
    filtres.forEach(function (b) {
      if (b.getAttribute("aria-pressed") === "false") masquees[b.getAttribute("data-filtre-classe")] = libelleFiltre(b);
    });
    var parClasse = {}, total = 0, affichees = 0, evaluees = 0, nonEvaluees = 0;
    hexagones().forEach(function (g) {
      var id = g.getAttribute("data-zone");
      var p = points[id];
      if (!p) return;
      total += 1;
      var criteres = correspondCriteres(p);
      if (criteres) parClasse[p.css] = (parClasse[p.css] || 0) + 1;
      var estompe = !criteres || !!masquees[p.css];
      if (!estompe) {
        affichees += 1;
        if (p.evaluation) evaluees += 1; else nonEvaluees += 1;
      }
      g.classList.toggle("is-estompe", estompe);
      g.setAttribute("tabindex", estompe ? "-1" : "0");
      g.setAttribute("aria-hidden", estompe ? "true" : "false");
      liens(id).forEach(function (n) { n.classList.toggle("is-estompe", estompe); });
      if (estompe && apercu === id) { finirApercu(); cacherBulle(); }
    });
    // Nombres de la légende : zones de chaque classe qui respectent les autres filtres.
    filtres.forEach(function (b) {
      var n = b.querySelector(".env-plan-filtre-nombre");
      if (n) n.textContent = String(parClasse[b.getAttribute("data-filtre-classe")] || 0);
    });
    if (comptes.affichees) comptes.affichees.textContent = String(affichees);
    if (comptes.evaluees) comptes.evaluees.textContent = String(evaluees);
    if (comptes["non-evaluees"]) comptes["non-evaluees"].textContent = String(nonEvaluees);
    // La zone affichée ne correspond plus aux filtres : retour à la synthèse.
    if (courant !== null && hexagone(courant) && hexagone(courant).classList.contains("is-estompe")) revenir(false);
    var parties = [];
    var noms = Object.keys(masquees).map(function (k) { return masquees[k]; });
    if (noms.length) parties.push("classe(s) masquée(s) : " + noms.join(", "));
    selecteurs.forEach(function (s) {
      if (s.value) parties.push(s.closest("label").querySelector(".env-plan-outil-libelle").textContent + " : " + libelleOption(s));
    });
    var actif = parties.length > 0;
    plan.classList.toggle("is-filtre", actif);
    if (etatFiltre) {
      etatFiltre.textContent = actif
        ? "Filtre actif — " + parties.join(" ; ") + " — " + affichees + " zone(s) affichée(s) sur " + total + "." +
          (affichees === 0 ? " Aucune zone ne correspond aux filtres." : "")
        : "Toutes les zones sont affichées. Cliquez sur une classe pour la masquer ou l'afficher.";
      etatFiltre.parentNode.classList.toggle("is-actif", actif);
    }
    if (toutAfficher) toutAfficher.hidden = !actif;
  }
  function reinitialiserFiltres() {
    filtres.forEach(function (b) { b.setAttribute("aria-pressed", "true"); });
    selecteurs.forEach(function (s) { s.value = ""; });
    appliquerFiltres();
  }
  filtres.forEach(function (bouton) {
    bouton.addEventListener("click", function () {
      if (bouton.disabled) return;
      bouton.setAttribute("aria-pressed", bouton.getAttribute("aria-pressed") === "true" ? "false" : "true");
      appliquerFiltres();
    });
  });
  selecteurs.forEach(function (s) { s.addEventListener("change", appliquerFiltres); });
  if (toutAfficher) toutAfficher.addEventListener("click", reinitialiserFiltres);

  /* ---- Recherche par nom (zones réellement présentes sur le plan) ---- */
  var saisie = document.querySelector("[data-recherche-zone]");
  var resultats = document.querySelector("[data-resultats-recherche]");
  var etatRecherche = document.querySelector("[data-etat-recherche]");
  var effacer = document.querySelector("[data-effacer-recherche]");
  var MAX_RESULTATS = 8;
  function normaliser(t) {
    return String(t).normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/\s+/g, " ").trim();
  }
  function choisir(id) {
    var p = points[id], g = hexagone(id);
    if (!p || !g) return;
    var message = "Zone affichée : " + p.nom + ".";
    if (g.classList.contains("is-estompe")) {
      reinitialiserFiltres();
      message = "Filtres réinitialisés pour afficher « " + p.nom + " ».";
    }
    resultats.hidden = true;
    afficher(id, { defiler: false });
    mettreEnEvidence(id);
    centrer(id);
    g.focus({ preventScroll: true });
    if (etatRecherche) etatRecherche.textContent = message;
  }
  function rechercher() {
    var q = normaliser(saisie.value);
    hexagones().forEach(function (h) { h.classList.remove("is-correspond"); });
    resultats.replaceChildren();
    if (effacer) effacer.hidden = !saisie.value;
    if (!q) {
      resultats.hidden = true;
      if (etatRecherche) etatRecherche.textContent = "";
      return;
    }
    var trouves = Object.keys(points).map(function (k) { return points[k]; })
      .filter(function (p) { return normaliser(p.nom).indexOf(q) !== -1; })
      .sort(function (a, b) {
        var da = normaliser(a.nom).indexOf(q) === 0 ? 0 : 1, db = normaliser(b.nom).indexOf(q) === 0 ? 0 : 1;
        return da - db || a.nom.localeCompare(b.nom, "fr");
      });
    trouves.forEach(function (p) { var h = hexagone(p.id); if (h) h.classList.add("is-correspond"); });
    trouves.slice(0, MAX_RESULTATS).forEach(function (p) {
      var li = el("li");
      var b = el("button", null, "env-plan-resultat");
      b.type = "button";
      b.setAttribute("data-resultat-zone", p.id);
      b.appendChild(el("span", "", "env-pastille env-classe-" + p.css));
      b.appendChild(el("span", p.nom, "env-plan-resultat-nom"));
      b.appendChild(el("span", resume(p), "env-plan-resultat-info"));
      li.appendChild(b);
      resultats.appendChild(li);
    });
    resultats.hidden = trouves.length === 0;
    if (etatRecherche) {
      etatRecherche.textContent = trouves.length
        ? trouves.length + " zone(s) correspondante(s)" + (trouves.length > MAX_RESULTATS ? " (" + MAX_RESULTATS + " premières affichées)" : "") + "."
        : "Aucune zone ne correspond à « " + saisie.value.trim() + " ».";
    }
  }
  function viderRecherche(rendreFocus) {
    saisie.value = "";
    rechercher();
    if (rendreFocus) saisie.focus();
  }
  if (saisie && resultats) {
    saisie.addEventListener("input", rechercher);
    saisie.addEventListener("keydown", function (ev) {
      var premier = resultats.querySelector("button");
      if (ev.key === "Enter") {
        ev.preventDefault();
        if (premier) choisir(premier.getAttribute("data-resultat-zone"));
      } else if (ev.key === "ArrowDown" && premier && !resultats.hidden) {
        ev.preventDefault();
        premier.focus();
      } else if (ev.key === "Escape" && saisie.value) {
        ev.preventDefault();
        viderRecherche(true);
      }
    });
    resultats.addEventListener("click", function (ev) {
      var b = ev.target.closest("[data-resultat-zone]");
      if (b) choisir(b.getAttribute("data-resultat-zone"));
    });
    resultats.addEventListener("keydown", function (ev) {
      var boutons = Array.prototype.slice.call(resultats.querySelectorAll("button"));
      var i = boutons.indexOf(document.activeElement);
      if (ev.key === "ArrowDown" && i < boutons.length - 1) { ev.preventDefault(); boutons[i + 1].focus(); }
      else if (ev.key === "ArrowUp") { ev.preventDefault(); if (i > 0) boutons[i - 1].focus(); else saisie.focus(); }
      else if (ev.key === "Escape") { ev.preventDefault(); resultats.hidden = true; saisie.focus(); }
    });
    if (effacer) effacer.addEventListener("click", function () { viderRecherche(true); });
  }
  appliquerFiltres();
})();
