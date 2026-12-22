/* Module Environnement — préférences d'affichage (US 5.10, phase D).
   - Thème clair / sombre : attribut data-env-theme sur chaque [data-env-racine].
   - Langue FR / AR : dictionnaire propre au module (traductions_ar.js), appliqué
     au texte rendu par le serveur comme au texte produit ensuite par les scripts
     du module (MutationObserver). Direction RTL limitée aux racines du module :
     l'en-tête, le menu latéral et le pied de page globaux ne sont pas modifiés.
   Choix mémorisés dans localStorage (beeflow_env_theme, beeflow_env_langue). */
(function () {
  "use strict";

  var CLE_THEME = "beeflow_env_theme", CLE_LANGUE = "beeflow_env_langue";
  var ATTRIBUTS = ["placeholder", "title", "aria-label", "alt", "data-env-tooltip"];
  var EXCLUS = "script, style, noscript, textarea, code, pre, [data-env-sans-traduction]";

  function lire(cle, defaut) { try { return localStorage.getItem(cle) || defaut; } catch (e) { return defaut; } }
  function ecrire(cle, v) { try { localStorage.setItem(cle, v); } catch (e) {} }

  var langue = lire(CLE_LANGUE, "fr") === "ar" ? "ar" : "fr";
  var theme = lire(CLE_THEME, "clair") === "sombre" ? "sombre" : "clair";
  var DICO = window.ENV_TRADUCTIONS_AR || { exact: {}, motifs: [] };

  function racines() { return Array.prototype.slice.call(document.querySelectorAll("[data-env-racine]")); }

  /* ---------- Traduction ---------- */
  var LATIN = /[A-Za-zÀ-ÿ]/;
  function normaliser(t) { return t.replace(/[\s\u00a0\u202f]+/g, " ").trim(); }

  function exacte(cle) {
    return Object.prototype.hasOwnProperty.call(DICO.exact, cle) ? DICO.exact[cle] : null;
  }
  // Traduction exacte (y compris suivie de « : » ou « . ») ; null si inconnue.
  function exacteSouple(cle) {
    var r = exacte(cle), m;
    if (r !== null) return r;
    if ((m = /^(.*\S)\s*:$/.exec(cle)) && (r = exacte(m[1])) !== null) return r + ":";
    if ((m = /^(.*\S)\.$/.exec(cle)) && (r = exacte(m[1])) !== null) return r + ".";
    return null;
  }
  // Traduction exacte ou par motif ; null si inconnue.
  function direct(cle) {
    var e = exacteSouple(cle);
    if (e !== null) return e;
    for (var i = 0; i < DICO.motifs.length; i++) {
      var m = DICO.motifs[i][0].exec(cle);
      if (m) {
        var r = DICO.motifs[i][1];
        // Fonction : reçoit le résultat de exec() et la fonction de traduction (pour les fragments).
        return typeof r === "function" ? r(m, traduire) : cle.replace(DICO.motifs[i][0], r);
      }
    }
    return null;
  }

  // Fragment : traduit, ou conservé tel quel s'il ne contient pas de mot (nombre, date, unité).
  function fragment(x) {
    var r = traduireCle(x);
    if (r !== null) return r;
    return LATIN.test(x) ? null : x;
  }

  // Découpe sur un séparateur et traduit chaque morceau ; au moins un morceau doit être traduit.
  function decouper(cle, separateur, jonction) {
    var morceaux = cle.split(separateur);
    if (morceaux.length < 2) return null;
    var traduits = 0;
    var res = morceaux.map(function (m) {
      var r = fragment(m.trim());
      if (r !== null && r !== m.trim()) traduits++;
      return r === null ? m.trim() : r;
    });
    return traduits ? res.join(jonction) : null;
  }

  // Traduit une chaîne complète (espaces normalisés). null si rien n'est reconnu.
  function traduireCle(cle, profondeur) {
    if (!cle) return null;
    profondeur = (profondeur || 0) + 1;
    if (profondeur > 12) return null;
    var r = exacteSouple(cle), m;
    if (r !== null) return r;
    if (!LATIN.test(cle)) return null;
    // Plusieurs phrases : chacune est traduite séparément (avant les motifs, qui portent sur une phrase).
    var SEP_PHRASES = /(?<=[.!?…])\s+(?=[A-ZÉÈÀÂÎÔÛÇ«(0-9])/;
    if (cle.split(SEP_PHRASES).length > 1) {
      r = decouper(cle, SEP_PHRASES, " ");
      if (r !== null) return r;
    }
    r = direct(cle);
    if (r !== null) return r;
    // Étiquette suivie de « : », ponctuation finale, préfixes de liste.
    if ((m = /^(.*\S)\s*:$/.exec(cle)) && (r = fragment(m[1])) !== null) return r + ":";
    if ((m = /^(.*\S)\s*([.…])$/.exec(cle)) && (r = direct(m[1])) !== null) return r + (m[2] === "." ? "." : "…");
    if ((m = /^(:|\+|−|-|\?|←|→|·)\s+(.+)$/.exec(cle)) && (r = fragment(m[2])) !== null) return m[1] + " " + r;
    if ((m = /^(.+?)\s+(→|←)$/.exec(cle)) && (r = fragment(m[1])) !== null) return r + " " + m[2];
    if (cle.indexOf(" — ") !== -1) { r = decouper(cle, " — ", " — "); if (r !== null) return r; }
    if (cle.indexOf(" · ") !== -1) { r = decouper(cle, " · ", " · "); if (r !== null) return r; }
    if (cle.indexOf(" ; ") !== -1) { r = decouper(cle.replace(/\.$/, ""), " ; ", "؛ "); if (r !== null) return r + (/\.$/.test(cle) ? "." : ""); }
    if ((m = /^(.*\S)\.$/.exec(cle)) && (r = traduireCle(m[1], profondeur)) !== null) return r + ".";
    // « Étiquette : valeur »
    if ((m = /^([^:]+?) : (.+)$/.exec(cle))) {
      var a = fragment(m[1]), b = fragment(m[2]);
      if ((a !== null && a !== m[1]) || (b !== null && b !== m[2])) return (a === null ? m[1] : a) + ": " + (b === null ? m[2] : b);
    }
    // « Texte (précision) »
    if ((m = /^(.+?) \(([^()]+)\)$/.exec(cle))) {
      var c = fragment(m[1]), d = fragment(m[2]);
      if (c !== null) return c + " (" + (d === null ? m[2] : d) + ")";
    }
    // Listes « A, B et C »
    if (cle.indexOf(", ") !== -1 || cle.indexOf(" et ") !== -1) {
      var items = cle.split(/, | et /);
      var tr = items.map(fragment);
      if (tr.every(function (x) { return x !== null; })) {
        return tr.length > 1 ? tr.slice(0, -1).join("، ") + " و" + tr[tr.length - 1] : tr[0];
      }
    }
    // « Libellé N »
    if ((m = /^(.*[^\d\s]) (\d+(?:[,.]\d+)?)$/.exec(cle)) && (r = direct(m[1])) !== null) return r + " " + m[2];
    return null;
  }

  // API publique : traduit si la langue active est l'arabe, sinon renvoie le texte.
  function traduire(texte) {
    if (langue !== "ar" || texte === null || texte === undefined) return texte;
    var cle = normaliser(String(texte));
    var r = traduireCle(cle);
    return r === null ? texte : r;
  }

  function traduireTexte(noeud) {
    var brut = noeud.nodeValue;
    if (!brut || !/[A-Za-zÀ-ÿ]/.test(brut)) return;
    var cle = normaliser(brut);
    var r = traduire(cle);
    if (r === cle) return;
    var debut = brut.match(/^[\s ]*/)[0], fin = brut.match(/[\s ]*$/)[0];
    noeud.nodeValue = debut + r + fin;
  }

  function traduireAttributs(el) {
    for (var i = 0; i < ATTRIBUTS.length; i++) {
      var a = ATTRIBUTS[i];
      if (el.hasAttribute(a)) {
        var v = el.getAttribute(a), r = traduire(v);
        if (r !== v) el.setAttribute(a, r);
      }
    }
    if (el.tagName === "INPUT" && /^(submit|button|reset)$/i.test(el.type) && el.value) {
      var t = traduire(el.value);
      if (t !== el.value) el.value = t;
    }
  }

  function exclu(el) { return !el || !el.isConnected || (el.closest && el.closest(EXCLUS)); }

  function traduireArbre(base) {
    if (langue !== "ar" || !base) return;
    if (base.nodeType === 3) { if (!exclu(base.parentElement)) traduireTexte(base); return; }
    if (base.nodeType !== 1 || exclu(base)) return;
    traduireAttributs(base);
    var parcours = document.createTreeWalker(base, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {
      acceptNode: function (n) {
        if (n.nodeType === 1) return n.matches(EXCLUS) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT;
        return NodeFilter.FILTER_ACCEPT;
      }
    });
    var n;
    while ((n = parcours.nextNode())) {
      if (n.nodeType === 3) traduireTexte(n); else traduireAttributs(n);
    }
  }

  var observateur = null;
  function observer() {
    if (langue !== "ar" || !window.MutationObserver) return;
    observateur = new MutationObserver(function (mutations) {
      observateur.disconnect();
      mutations.forEach(function (m) {
        if (m.type === "childList") m.addedNodes.forEach(traduireArbre);
        else if (m.type === "characterData") { if (!exclu(m.target.parentElement)) traduireTexte(m.target); }
        else if (m.type === "attributes") traduireAttributs(m.target);
      });
      brancher();
    });
    brancher();
  }
  function brancher() {
    racines().forEach(function (r) {
      observateur.observe(r, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ATTRIBUTS });
    });
    // Infobulles et boîtes de dialogue du module rattachées hors des racines.
    document.querySelectorAll("[data-env-flottant]").forEach(function (el) {
      observateur.observe(el, { childList: true, subtree: true, characterData: true });
    });
  }

  /* ---------- Thème ---------- */
  function appliquerTheme() {
    racines().forEach(function (r) { if (!r.hasAttribute("data-env-theme-fixe")) r.setAttribute("data-env-theme", theme); });
    document.querySelectorAll("[data-env-flottant]").forEach(function (el) { el.setAttribute("data-env-theme", theme); });
    document.querySelectorAll("[data-env-choix-theme]").forEach(function (b) {
      b.setAttribute("aria-pressed", String(b.getAttribute("data-env-choix-theme") === theme));
    });
    document.dispatchEvent(new CustomEvent("env:theme", { detail: { theme: theme } }));
  }

  function appliquerLangue() {
    racines().forEach(function (r) {
      r.setAttribute("lang", langue);
      r.setAttribute("dir", langue === "ar" ? "rtl" : "ltr");
    });
    document.querySelectorAll("[data-env-flottant]").forEach(function (el) {
      el.setAttribute("lang", langue);
      el.setAttribute("dir", langue === "ar" ? "rtl" : "ltr");
    });
    document.querySelectorAll("[data-env-choix-langue]").forEach(function (b) {
      b.setAttribute("aria-pressed", String(b.getAttribute("data-env-choix-langue") === langue));
    });
    if (langue === "ar") {
      racines().forEach(traduireArbre);
      document.querySelectorAll("[data-env-flottant]").forEach(traduireArbre);
      var titre = document.title.match(/^(.*?)( \| BeeFlow.*)?$/);
      if (titre && titre[1]) document.title = traduire(titre[1]) + (titre[2] || "");
    }
    racines().forEach(function (r) { r.classList.remove("env-traduction-attente"); });
  }

  document.addEventListener("click", function (ev) {
    var b = ev.target.closest && ev.target.closest("[data-env-choix-theme], [data-env-choix-langue]");
    if (!b) return;
    if (b.hasAttribute("data-env-choix-theme")) {
      theme = b.getAttribute("data-env-choix-theme");
      ecrire(CLE_THEME, theme);
      appliquerTheme();
    } else {
      var choix = b.getAttribute("data-env-choix-langue");
      if (choix === langue) return;
      ecrire(CLE_LANGUE, choix);
      // Rechargement : les textes, graphiques et états des scripts sont reconstruits dans la langue choisie.
      window.location.reload();
    }
  });

  window.EnvPreferences = {
    langue: function () { return langue; },
    theme: function () { return theme; },
    t: traduire,
    traduireArbre: traduireArbre
  };

  appliquerTheme();
  appliquerLangue();
  observer();
})();
