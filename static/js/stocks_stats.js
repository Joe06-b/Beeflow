/* =====================================================================
   BeeFlow — Statistiques des stocks (back office)
   Dessine les 4 graphiques à partir du JSON "donnees-graphiques".
   ===================================================================== */
(function () {
  "use strict";

  if (typeof Chart === "undefined") return;
  var source = document.getElementById("donnees-graphiques");
  if (!source || !document.getElementById("chart-evolution")) return;

  var d = JSON.parse(source.textContent);

  var MIEL = "#E8A317";
  var MIEL_FOND = "rgba(232, 163, 23, 0.18)";
  var GRIS = "#8A8F98";

  Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
  Chart.defaults.maintainAspectRatio = false;

  function m3(v) {
    return Number(v).toLocaleString("fr-FR", { maximumFractionDigits: 4 }) + " m³";
  }

  /* 1. Évolution du volume occupé vs capacité */
  new Chart(document.getElementById("chart-evolution"), {
    type: "line",
    data: {
      labels: d.evolution.labels,
      datasets: [
        {
          label: "Volume occupé",
          data: d.evolution.occupe,
          borderColor: MIEL,
          backgroundColor: MIEL_FOND,
          fill: true,
          tension: 0.3,
          pointRadius: 0,
          borderWidth: 2
        },
        {
          label: "Capacité totale",
          data: d.evolution.capacite,
          borderColor: GRIS,
          borderDash: [6, 4],
          stepped: true,
          fill: false,
          pointRadius: 0,
          borderWidth: 1.5
        }
      ]
    },
    options: {
      interaction: { mode: "index", intersect: false },
      plugins: {
        tooltip: { callbacks: { label: function (c) { return c.dataset.label + " : " + m3(c.parsed.y); } } }
      },
      scales: {
        x: { ticks: { maxTicksLimit: 8 } },
        y: { beginAtZero: true, ticks: { callback: function (v) { return m3(v); } } }
      }
    }
  });

  /* 2. Répartition par statut */
  new Chart(document.getElementById("chart-statut"), {
    type: "doughnut",
    data: {
      labels: d.statut.labels,
      datasets: [{ data: d.statut.data, backgroundColor: d.statut.couleurs, borderWidth: 2 }]
    },
    options: {
      cutout: "60%",
      plugins: { legend: { position: "bottom" } }
    }
  });

  /* 3. Volume occupé et capacité par type */
  new Chart(document.getElementById("chart-type"), {
    type: "bar",
    data: {
      labels: d.type.labels,
      datasets: [
        { label: "Volume occupé", data: d.type.occupe, backgroundColor: MIEL, borderRadius: 4 },
        { label: "Capacité", data: d.type.capacite, backgroundColor: "rgba(138, 143, 152, 0.35)", borderRadius: 4 }
      ]
    },
    options: {
      plugins: {
        tooltip: { callbacks: { label: function (c) { return c.dataset.label + " : " + m3(c.parsed.y); } } }
      },
      scales: { y: { beginAtZero: true } }
    }
  });

  /* 4. Taux de remplissage par stock */
  new Chart(document.getElementById("chart-stocks"), {
    type: "bar",
    data: {
      labels: d.stocks.labels,
      datasets: [{ label: "Taux de remplissage", data: d.stocks.taux, backgroundColor: d.stocks.couleurs, borderRadius: 4 }]
    },
    options: {
      indexAxis: "y",
      plugins: {
        legend: { display: false },
        tooltip: { callbacks: { label: function (c) { return c.parsed.x + " %"; } } }
      },
      scales: { x: { min: 0, max: 100, ticks: { callback: function (v) { return v + " %"; } } } }
    }
  });
})();