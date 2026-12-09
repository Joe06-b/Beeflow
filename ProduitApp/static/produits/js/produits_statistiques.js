/* ==========================================================================
   BeeFlow — Statistiques des produits (back office + fenêtre du front office)
   Toutes les valeurs viennent du serveur (ProduitApp.services.statistiques_produits).
   window.BeeFlowStats.charger() : chargement / rafraîchissement.
   ========================================================================== */
(function () {
    "use strict";
    const racine = document.getElementById("ps");
    if (!racine) return;
    const reduit = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const COULEUR = { disponible: "#E9B949", rupture_stock: "#6B4A2B", archive: "#D8CCB6" };
    const MIEL = "#E9B949", BRUN = "#6B4A2B", GRILLE = "#F0EADF";
    const graphiques = {};
    let derniere = null;

    const nf = (v, dec) => Number(v).toLocaleString("fr-FR", { minimumFractionDigits: dec, maximumFractionDigits: dec });
    const decAuto = v => { const s = String(v); return s.includes(".") ? Math.min(6, s.split(".")[1].length) : 0; };
    function el(tag, cls, texte) { const n = document.createElement(tag); if (cls) n.className = cls; if (texte !== undefined) n.textContent = texte; return n; }

    /* ---------- graphiques (Chart.js), style sobre ---------- */
    if (typeof Chart !== "undefined") {
        Chart.defaults.font.family = "Figtree, 'Segoe UI', sans-serif";
        Chart.defaults.font.size = 12;
        Chart.defaults.color = "#8A7B6C";
        Object.assign(Chart.defaults.plugins.tooltip, { backgroundColor: "#2B1B0F", padding: 10, cornerRadius: 8, displayColors: false });
        Chart.defaults.animation.duration = reduit ? 0 : 450;
    }
    const axeX = { grid: { display: false }, border: { color: GRILLE } };
    const axeY = { beginAtZero: true, grid: { color: GRILLE }, border: { display: false } };
    const canvas = nom => racine.querySelector(`[data-chart="${nom}"]`);

    function definitions(d) {
        return {
            etat: { type: "doughnut",
                data: { labels: d.par_etat.labels, datasets: [{ data: d.par_etat.data, backgroundColor: d.par_etat.keys.map(k => COULEUR[k]), borderColor: "#fff", borderWidth: 2 }] },
                options: { maintainAspectRatio: false, cutout: "74%", plugins: { legend: { display: false }, tooltip: { callbacks: { label: c => ` ${c.label} : ${c.raw}` } } } } },
            categorie: { type: "bar",
                data: { labels: d.par_categorie.labels, datasets: d.par_categorie.series.map(s => ({ label: s.label, data: s.data, backgroundColor: COULEUR[s.key], borderRadius: 4, maxBarThickness: 18 })) },
                options: { indexAxis: "y", maintainAspectRatio: false,
                    plugins: { legend: { position: "bottom", labels: { usePointStyle: true, pointStyle: "circle", boxWidth: 7, boxHeight: 7, padding: 14 } } },
                    scales: { x: { ...axeY, stacked: true, ticks: { precision: 0 } }, y: { ...axeX, stacked: true } } } },
            valeur: { type: "bar",
                data: { labels: d.valeur_categorie.labels, datasets: [{ label: "Valeur (TND)", data: d.valeur_categorie.data, backgroundColor: MIEL, borderRadius: 4, maxBarThickness: 18 }] },
                options: { indexAxis: "y", maintainAspectRatio: false, plugins: { legend: { display: false }, tooltip: { callbacks: { label: c => ` ${nf(c.raw, 2)} TND` } } },
                    scales: { x: { ...axeY, ticks: { callback: v => nf(v, 0) } }, y: axeX } } },
            evolution: {
                data: { labels: d.evolution.labels, datasets: [
                    { type: "bar", label: "Ajoutés", data: d.evolution.ajoutes, backgroundColor: MIEL, borderRadius: 4, maxBarThickness: 20, yAxisID: "y" },
                    { type: "line", label: "Total cumulé", data: d.evolution.cumul, borderColor: BRUN, borderWidth: 2, pointRadius: 0, tension: .3, yAxisID: "y1" }] },
                options: { maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
                    plugins: { legend: { position: "bottom", labels: { usePointStyle: true, pointStyle: "circle", boxWidth: 7, boxHeight: 7, padding: 14 } } },
                    scales: { x: axeX, y: { ...axeY, ticks: { precision: 0 } }, y1: { position: "right", beginAtZero: true, ticks: { precision: 0 }, grid: { display: false }, border: { display: false } } } } },
        };
    }
    function graphiquesRendre(d) {
        if (typeof Chart === "undefined") return;
        Object.entries(definitions(d)).forEach(([nom, def]) => {
            const c = canvas(nom); if (!c) return;
            if (graphiques[nom]) { graphiques[nom].data = def.data; graphiques[nom].update(); }
            else graphiques[nom] = new Chart(c, def);
        });
    }

    /* ---------- listes ---------- */
    function listes(d) {
        const leg = racine.querySelector('[data-liste="etat"]');
        if (leg) leg.replaceChildren(...d.par_etat.keys.map((k, i) => {
            const li = el("li"), pastille = el("i"); pastille.style.background = COULEUR[k];
            const pct = d.total ? Math.round(d.par_etat.data[i] * 100 / d.total) : 0;
            li.append(pastille, el("span", "", d.par_etat.labels[i]), el("b", "", String(d.par_etat.data[i])), el("small", "", pct + " %"));
            return li;
        }));
        const ul = racine.querySelector('[data-liste="stocks"]');
        if (ul) {
            ul.replaceChildren();
            if (!d.stocks.length) ul.append(el("li", "ps-vide", "Aucun stock enregistré."));
            d.stocks.forEach(s => {
                const li = el("li"), tete = el("div", "ps-ligne-tete");
                tete.append(el("span", "", s.nom), el("b", "", `${nf(s.taux, s.taux > 0 && s.taux < 1 ? 2 : 1)} %`));
                const barre = el("div", "ps-bar"), rempli = el("i"); rempli.style.width = Math.min(100, s.taux) + "%";
                if (s.taux >= 90) rempli.classList.add("is-bad"); else if (s.taux >= 70) rempli.classList.add("is-warn");
                barre.append(rempli);
                li.append(tete, barre, el("small", "", `${nf(s.utilise, decAuto(s.utilise))} / ${nf(s.capacite, decAuto(s.capacite))} m³ · ${s.type}`));
                ul.append(li);
            });
        }
        const ol = racine.querySelector('[data-liste="top"]');
        if (ol) {
            ol.replaceChildren();
            if (!d.top_valeur.length) ol.append(el("li", "ps-vide", "Aucun produit disponible."));
            const max = Math.max(1, ...d.top_valeur.map(t => t.valeur));
            d.top_valeur.forEach(t => {
                const li = el("li"), tete = el("div", "ps-ligne-tete");
                tete.append(el("span", "", t.nom), el("b", "", nf(t.valeur, 2) + " TND"));
                const barre = el("div", "ps-bar"), rempli = el("i"); rempli.style.width = (t.valeur * 100 / max) + "%";
                barre.append(rempli); li.append(tete, barre, el("small", "", "Quantité : " + t.quantite)); ol.append(li);
            });
        }
    }

    /* ---------- rendu ---------- */
    function rendre(d) {
        const vide = !d.total;
        racine.querySelector(".ps-content").hidden = vide;
        racine.querySelector(".ps-kpis").hidden = vide;            // sans produit : uniquement le message
        racine.querySelector(".ps-stamp").hidden = vide;
        racine.querySelector(".ps-empty").hidden = !vide;
        const v = { total: d.total, disponibles: d.compteurs.disponibles, ruptures: d.compteurs.ruptures, valeur_stock: d.valeur_stock,
            prix_moyen: d.prix_moyen, volume_total: d.volume_total, taux_disponibilite: d.taux_disponibilite };
        racine.querySelectorAll("[data-k]").forEach(n => {
            if (!(n.dataset.k in v)) return;
            const val = v[n.dataset.k], dec = n.dataset.dec === "auto" ? decAuto(val) : parseInt(n.dataset.dec || "0", 10);
            n.textContent = nf(val, dec);
        });
        const plage = racine.querySelector('[data-k-texte="prix_plage"]');
        if (plage) plage.textContent = d.total ? `Min ${nf(d.prix_min, 2)} · Max ${nf(d.prix_max, 2)} TND` : "—";
        const st = racine.querySelector('[data-k-texte="stocks_utilises"]');
        if (st) st.textContent = d.nb_stocks_utilises ? `Réparti sur ${d.nb_stocks_utilises} stock${d.nb_stocks_utilises > 1 ? "s" : ""}` : "Aucun stock affecté";
        if (!vide) { listes(d); graphiquesRendre(d); }
        racine.querySelector(".ps-stamp").textContent = "Mis à jour à " + new Date().toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
    }

    async function charger() {
        const url = racine.dataset.url;
        if (!url) return;
        try {
            const r = await fetch(url, { cache: "no-store", headers: { Accept: "application/json" } });
            if (!r.ok) throw new Error(r.status);
            const d = await r.json(), sig = JSON.stringify(d);
            if (sig !== derniere) { derniere = sig; rendre(d); }
        } catch (e) {
            racine.querySelector(".ps-stamp").textContent = "Impossible de charger les statistiques pour le moment.";
        }
    }

    const initial = document.getElementById("ps-donnees");
    if (initial) { const d = JSON.parse(initial.textContent); derniere = JSON.stringify(d); rendre(d); }
    const periode = parseInt(racine.dataset.rafraichir || "0", 10);
    if (periode) {
        setInterval(() => { if (!document.hidden) charger(); }, periode);
        document.addEventListener("visibilitychange", () => { if (!document.hidden) charger(); });
    }
    window.BeeFlowStats = { charger, redimensionner: () => Object.values(graphiques).forEach(g => g.resize()) };
})();
