/* US 5.11 — Anomalies environnementales : graphiques, confirmations et
   contrôles des formulaires de décision. Aucun calcul métier ici : les
   données viennent du serveur (json_script). Thème et langue du module
   (preferences.js) respectés. */
(function () {
  "use strict";

  const P = window.EnvPreferences;
  const t = s => (P ? P.t(s) : s);
  const sombre = () => !!P && P.theme() === "sombre";

  // ---------------------------------------------------------------------
  // Panneaux dépliables (bouton natif : clavier Entrée / Espace inclus)
  // ---------------------------------------------------------------------
  document.querySelectorAll("[data-ano-depliant]").forEach(bouton => {
    const panneau = document.getElementById(bouton.getAttribute("aria-controls"));
    if (!panneau) return;
    bouton.addEventListener("click", () => {
      const ouvrir = bouton.getAttribute("aria-expanded") !== "true";
      bouton.setAttribute("aria-expanded", String(ouvrir));
      panneau.setAttribute("data-ouvert", String(ouvrir));
    });
  });

  // ---------------------------------------------------------------------
  // Formulaires : confirmation, double envoi, commentaires obligatoires
  // ---------------------------------------------------------------------
  document.querySelectorAll("form[data-ano-confirmer]").forEach(form => {
    form.addEventListener("submit", e => {
      if (!window.confirm(t(form.getAttribute("data-ano-confirmer")))) {
        e.preventDefault();
        return;
      }
      const bouton = form.querySelector("[data-ano-envoi]");
      if (bouton) {
        // Après l'envoi : évite un second lancement pendant le calcul.
        setTimeout(() => {
          bouton.disabled = true;
          bouton.setAttribute("aria-busy", "true");
          bouton.textContent = t("Analyse en cours…");
        }, 0);
      }
    });
  });

  function exigerCommentaire(form, estRequis) {
    const zone = form.querySelector("textarea[name=commentaire]");
    const erreur = form.querySelector("[data-ano-erreur]");
    form.addEventListener("submit", e => {
      if (estRequis() && !zone.value.trim()) {
        e.preventDefault();
        if (erreur) erreur.hidden = false;
        zone.setAttribute("aria-invalid", "true");
        zone.focus();
      }
    });
    zone.addEventListener("input", () => {
      if (zone.value.trim()) {
        if (erreur) erreur.hidden = true;
        zone.removeAttribute("aria-invalid");
      }
    });
  }

  const decision = document.querySelector("form[data-ano-decision]");
  if (decision) {
    const indice = decision.querySelector("[data-ano-commentaire-requis]");
    const choix = () => (decision.querySelector("input[name=statut]:checked") || {}).value;
    const majIndice = () => {
      const requis = choix() === "artefact";
      if (indice) indice.hidden = !requis;
      const zone = decision.querySelector("textarea[name=commentaire]");
      if (requis) zone.setAttribute("aria-required", "true"); else zone.removeAttribute("aria-required");
    };
    decision.querySelectorAll("input[name=statut]").forEach(r => r.addEventListener("change", majIndice));
    majIndice();
    exigerCommentaire(decision, () => choix() === "artefact");
  }
  document.querySelectorAll("form[data-ano-rejet-modele]").forEach(f => exigerCommentaire(f, () => true));

  // ---------------------------------------------------------------------
  // Graphiques (détail d'une anomalie)
  // ---------------------------------------------------------------------
  const noeud = document.getElementById("ano-donnees-graphiques");
  if (!noeud || typeof Chart === "undefined") return;
  const g = JSON.parse(noeud.textContent);

  const couleurs = () => sombre() ? {
    texte: "#C2B4A3", grille: "#3A3129", observe: "#F2C95E", mediane: "#C2B4A3",
    bande: "rgba(138, 203, 152, .22)", episode: "rgba(244, 161, 150, .16)",
    score: "#F0C062", seuil: "#F4A196"
  } : {
    texte: "#6A5A4C", grille: "#EFE6D6", observe: "#9C5A2E", mediane: "#7A6A5B",
    bande: "rgba(63, 122, 74, .16)", episode: "rgba(178, 59, 43, .10)",
    score: "#C98A00", seuil: "#B23B2B"
  };

  const etiquettes = g.dates.map(d => d.slice(8, 10) + "/" + d.slice(5, 7));
  const iDebut = g.dates.indexOf(g.debut);
  const iFin = g.dates.indexOf(g.fin);

  // Zone colorée de l'épisode (plugin local au graphique).
  const periode = {
    id: "anoPeriode",
    beforeDatasetsDraw(chart) {
      if (iDebut < 0 || iFin < 0) return;
      const x = chart.scales.x, zone = chart.chartArea, c = chart.ctx;
      const pas = (x.getPixelForValue(1) - x.getPixelForValue(0)) / 2;
      c.save();
      c.fillStyle = couleurs().episode;
      c.fillRect(x.getPixelForValue(iDebut) - pas, zone.top,
                 x.getPixelForValue(iFin) - x.getPixelForValue(iDebut) + 2 * pas, zone.bottom - zone.top);
      c.restore();
    }
  };

  Chart.defaults.font.family = "Figtree, 'Segoe UI', sans-serif";
  Chart.defaults.font.size = 12.5;

  function options(unite) {
    const c = couleurs();
    return {
      responsive: true, maintainAspectRatio: false, animation: false,
      interaction: { mode: "index", intersect: false },
      scales: {
        x: { ticks: { color: c.texte, maxRotation: 0, autoSkip: true }, grid: { color: c.grille } },
        y: { ticks: { color: c.texte, callback: v => v + (unite ? " " + t(unite) : "") }, grid: { color: c.grille } }
      },
      plugins: {
        legend: { labels: { color: c.texte, boxWidth: 14 } },
        tooltip: {
          backgroundColor: "#2B1B0F", titleColor: "#E9B949", padding: 10, cornerRadius: 10,
          callbacks: {
            label: ctx => ctx.dataset.label + " : " + (ctx.parsed.y === null ? "—" :
              ctx.parsed.y.toLocaleString(P && P.langue() === "ar" ? "ar-TN-u-nu-latn" : "fr-FR",
                { maximumFractionDigits: 2 }) + (unite ? " " + t(unite) : ""))
          }
        }
      }
    };
  }

  let variable = "t_max";
  const graphiques = [];

  function donneesVariable(v) {
    const d = g.variables[v], c = couleurs();
    return {
      labels: etiquettes,
      datasets: [
        { label: t("Intervalle habituel (p10)"), data: d.p10, borderWidth: 0, pointRadius: 0, fill: false },
        { label: t("Intervalle habituel (p90)"), data: d.p90, borderWidth: 0, pointRadius: 0,
          backgroundColor: c.bande, fill: "-1" },
        { label: t("Normale saisonnière"), data: d.mediane, borderColor: c.mediane, borderDash: [5, 4],
          borderWidth: 1.5, pointRadius: 0, fill: false },
        { label: t("Valeur observée"), data: d.observee, borderColor: c.observe, backgroundColor: c.observe,
          borderWidth: 2.5, pointRadius: 2.5, fill: false, spanGaps: false }
      ]
    };
  }

  const zoneVariable = document.getElementById("ano-graphique-variable");
  const graphiqueVariable = new Chart(zoneVariable, {
    type: "line", data: donneesVariable(variable), options: options(g.unites[variable]), plugins: [periode]
  });
  graphiques.push(graphiqueVariable);

  const scores = new Chart(document.getElementById("ano-graphique-score"), {
    type: "bar",
    data: {
      labels: etiquettes,
      datasets: [
        { type: "line", label: t("Seuil de signalement"), data: g.dates.map(() => g.seuil),
          borderColor: couleurs().seuil, borderDash: [6, 4], borderWidth: 1.5, pointRadius: 0 },
        { label: t("Score d'anomalie"), data: g.scores, backgroundColor: couleurs().score }
      ]
    },
    options: options(""),
    plugins: [periode]
  });
  graphiques.push(scores);

  function libelleAccessible() {
    zoneVariable.setAttribute("aria-label",
      t(g.libelles[variable]) + " : " + t("valeurs observées et intervalle habituel de la saison"));
  }
  libelleAccessible();

  document.querySelectorAll("[data-ano-variable]").forEach(bouton => {
    bouton.addEventListener("click", () => {
      variable = bouton.getAttribute("data-ano-variable");
      document.querySelectorAll("[data-ano-variable]").forEach(b =>
        b.setAttribute("aria-pressed", String(b === bouton)));
      graphiqueVariable.data = donneesVariable(variable);
      graphiqueVariable.options = options(g.unites[variable]);
      graphiqueVariable.update();
      libelleAccessible();
    });
  });

  // Changement de thème du module : couleurs mises à jour sans rechargement.
  document.addEventListener("env:theme", () => {
    const c = couleurs();
    graphiqueVariable.data = donneesVariable(variable);
    graphiqueVariable.options = options(g.unites[variable]);
    scores.options = options("");
    scores.data.datasets[0].borderColor = c.seuil;
    scores.data.datasets[1].backgroundColor = c.score;
    graphiques.forEach(ch => ch.update());
  });
})();
