/* =====================================================================
   BeeFlow — Prévision du remplissage (fiche d'un stock, front office)
   Historique (trait plein) + prévision IA (pointillés) + seuils.
   ===================================================================== */
(function () {
  "use strict";

  var canvas = document.getElementById("chart-prevision");
  var source = document.getElementById("donnees-prevision");
  if (typeof Chart === "undefined" || !canvas || !source) return;

  var c = JSON.parse(source.textContent);
  if (!c) return;

  function ligne(valeur) {
    return c.labels.map(function () { return valeur; });
  }
  function m3(v) {
    return Number(v).toLocaleString("fr-FR", { maximumFractionDigits: 4 }) + " m³";
  }

  new Chart(canvas, {
    type: "line",
    data: {
      labels: c.labels,
      datasets: [
        { label: "Historique", data: c.historique, borderColor: "#E8A317", backgroundColor: "rgba(232,163,23,.15)",
          fill: true, tension: 0.3, pointRadius: 0, borderWidth: 2, spanGaps: false },
        { label: "Prévision IA", data: c.prevision, borderColor: "#2B1D0E", borderDash: [6, 5],
          fill: false, pointRadius: 2, borderWidth: 2, spanGaps: true },
        { label: "Capacité", data: ligne(c.capacite), borderColor: "#8A8F98", borderWidth: 1,
          pointRadius: 0, fill: false },
        { label: "Seuil max", data: ligne(c.seuil_max), borderColor: "#D9822B", borderDash: [2, 3],
          borderWidth: 1, pointRadius: 0, fill: false },
        { label: "Seuil min", data: ligne(c.seuil_min), borderColor: "#B23A3A", borderDash: [2, 3],
          borderWidth: 1, pointRadius: 0, fill: false }
      ]
    },
    options: {
      maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { position: "bottom", labels: { boxWidth: 14 } },
        tooltip: {
          filter: function (item) { return item.raw !== null; },
          callbacks: { label: function (i) { return i.dataset.label + " : " + m3(i.parsed.y); } }
        }
      },
      scales: {
        x: { ticks: { maxTicksLimit: 10 } },
        y: { beginAtZero: true, suggestedMax: c.capacite, ticks: { callback: function (v) { return m3(v); } } }
      }
    }
  });
})();