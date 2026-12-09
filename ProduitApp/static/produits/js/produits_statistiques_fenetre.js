/* BeeFlow — ouverture de la fenêtre « Statistiques » de la liste des produits. */
(function () {
    "use strict";
    const dlg = document.getElementById("ps-dialog"), btn = document.getElementById("ps-ouvrir");
    if (!dlg || !btn) return;
    btn.addEventListener("click", () => {
        if (typeof dlg.showModal === "function") dlg.showModal(); else dlg.setAttribute("open", "");
        if (window.BeeFlowSons) window.BeeFlowSons.play("statistiques");
        if (window.BeeFlowStats) window.BeeFlowStats.charger().then(() => setTimeout(window.BeeFlowStats.redimensionner, 80));
    });
    const fermer = () => { if (typeof dlg.close === "function") dlg.close(); else dlg.removeAttribute("open"); btn.focus(); };
    document.getElementById("ps-fermer").addEventListener("click", fermer);
    dlg.addEventListener("click", e => { if (e.target === dlg) fermer(); });   // clic sur le fond
})();
