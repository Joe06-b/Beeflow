/* =====================================================================
   BeeFlow — Mouvements inhabituels (fiche d'un stock, front office)
   Volume sur 6 mois (trait doré) + anomalies détectées par l'IA (points rouges).
   ===================================================================== */
(function () {
  "use strict";

  var canvas = document.getElementById("chart-anomalies");
  var source = document.getElementById("donnees-anomalies");
  if (typeof Chart === "undefined" || !canvas || !source) return;

  var c = JSON.parse(source.textContent);
  if (!c) return;

  function m3(v) {
    return Number(v).toLocaleString("fr-FR", { maximumFractionDigits: 4 }) + " m³";
  }

  new Chart(canvas, {
    type: "line",
    data: {
      labels: c.labels,
      datasets: [
        { label: "Volume occupé", data: c.volumes, borderColor: "#E8A317", backgroundColor: "rgba(232,163,23,.12)",
          fill: true, tension: 0.25, pointRadius: 0, borderWidth: 2, order: 2 },
        { label: "Mouvement inhabituel", data: c.anomalies, showLine: false, pointRadius: 7, pointHoverRadius: 9,
          pointBackgroundColor: "#B23A3A", pointBorderColor: "#fff", pointBorderWidth: 2, order: 1 }
      ]
    },
    options: {
      maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { position: "bottom", labels: { boxWidth: 14 } },
        tooltip: {
          filter: function (item) { return item.raw !== null; },
          callbacks: {
            label: function (i) {
              if (i.datasetIndex === 1) return c.messages[i.dataIndex];
              return i.dataset.label + " : " + m3(i.parsed.y);
            }
          }
        }
      },
      scales: {
        x: { ticks: { maxTicksLimit: 8 } },
        y: { beginAtZero: true, ticks: { callback: function (v) { return m3(v); } } }
      }
    }
  });
})();