/* Inspecteur qualité IA BeeFlow — interface (importation, inférence côté serveur, rapport visuel) */
(function () {
    "use strict";
    const $ = s => document.querySelector(s);
    const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
    const ico = n => (window.BeeFlow ? window.BeeFlow.icon(n) : "");
    const toast = (m, t) => window.BeeFlow && window.BeeFlow.toast(esc(m), t);
    const csrf = () => (document.querySelector("[name=csrfmiddlewaretoken]") || {}).value || "";
    const FORMATS = ["image/jpeg", "image/png", "image/webp"], MAX = 8 * 1024 * 1024;
    const GRAVITE = { faible: "Gravité faible", moyenne: "Gravité moyenne", elevee: "Gravité élevée" };
    const SOURCE = {
        reel: ["Appris sur photos réelles", "x-badge-info"],
        synthetique: ["Expérimental · données synthétiques", "x-badge-dim"],
        deduction: ["Déduction", "x-badge-dim"],
        hors_domaine: ["Hors domaine appris · à confirmer", "x-badge-warn"],
    };
    let fichier = null, rapport = null, urlApercu = null;

    const drop = $("#qi-drop"), input = $("#qi-file"), img = $("#qi-img"), svg = $("#qi-boxes");

    function choisir(f) {
        if (!f) return;
        if (!FORMATS.includes(f.type)) return toast("Format non pris en charge : JPG, PNG ou WEBP uniquement.", "error");
        if (f.size > MAX) return toast("Image trop lourde (8 Mo maximum).", "error");
        fichier = f; rapport = null;
        if (urlApercu) URL.revokeObjectURL(urlApercu);
        urlApercu = URL.createObjectURL(f);
        img.src = urlApercu;
        $("#qi-empty").hidden = true; $("#qi-preview").hidden = false; $("#qi-change").hidden = false;
        $("#qi-run").disabled = false; $("#qi-toggle-wrap").hidden = true;
        svg.innerHTML = "";
        $("#qi-report").innerHTML = `<div class="x-empty qi-wait"><span class="x-hex">${ico("search")}</span><h3>Prêt pour l'analyse</h3><p>${esc(f.name)} · ${(f.size / 1024).toFixed(0)} Ko</p></div>`;
    }
    drop.addEventListener("click", e => { if (!fichier || e.target.closest(".qi-drop-empty")) input.click(); });
    drop.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); } });
    input.addEventListener("change", () => choisir(input.files[0]));
    $("#qi-change").addEventListener("click", () => input.click());
    ["dragenter", "dragover"].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add("is-over"); }));
    ["dragleave", "drop"].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.remove("is-over"); }));
    drop.addEventListener("drop", e => choisir(e.dataTransfer.files[0]));
    $("#qi-toggle").addEventListener("change", e => svg.classList.toggle("hide-elements", !e.target.checked));

    async function analyser() {
        if (!fichier) return;
        const bouton = $("#qi-run"); bouton.disabled = true; $("#qi-scan").hidden = false; document.body.classList.add("qi-busy");
        const fd = new FormData(); fd.append("image", fichier);
        try {
            const r = await fetch(window.QI_URL, { method: "POST", headers: { "X-CSRFToken": csrf() }, body: fd });
            const j = await r.json().catch(() => ({ ok: false, message: "Réponse inattendue du serveur." }));
            if (!r.ok || !j.ok) {
                $("#qi-report").innerHTML = `<div class="qi-status st-non_exploitable"><span class="qi-orb">${ico("alert")}</span><div><h2>${j.code === "image_invalide" ? "Image non exploitable" : "Analyse impossible"}</h2><p>${esc(j.message)}</p></div></div>`;
                toast(j.message || "Analyse impossible.", "error");
                return;
            }
            rapport = j.rapport; afficher(rapport);
        } catch (err) { toast("Erreur réseau : l'analyse n'a pas pu être lancée.", "error"); }
        finally { $("#qi-scan").hidden = true; bouton.disabled = false; document.body.classList.remove("qi-busy"); }
    }
    $("#qi-run").addEventListener("click", analyser);

    function cadres(rap) {
        const w = img.clientWidth, h = img.clientHeight;
        svg.setAttribute("width", w); svg.setAttribute("height", h); svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
        svg.style.left = img.offsetLeft + "px"; svg.style.top = img.offsetTop + "px";
        const items = [];
        rap.elements.forEach(e => items.push([e, "element", e.libelle]));
        rap.anomalies.forEach((a, i) => { if (a.classe !== "etiquette_absente") items.push([a, a.niveau, a.libelle, i]); });
        svg.innerHTML = items.map(([d, n, l, i]) => {
            const [x0, y0, x1, y1] = d.boite, x = x0 * w, y = y0 * h, bw = (x1 - x0) * w, bh = (y1 - y0) * h;
            return `<rect class="b-${n}" data-i="${i ?? ""}" x="${x}" y="${y}" width="${bw}" height="${bh}" rx="4"></rect>` +
                `<text class="t-${n}" x="${x + 4}" y="${Math.max(12, y - 5)}">${esc(l)} ${Math.round(d.confiance * 100)} %</text>`;
        }).join("");
        svg.classList.toggle("hide-elements", !$("#qi-toggle").checked);
    }
    window.addEventListener("resize", () => rapport && cadres(rapport));

    function afficher(r) {
        const orb = { conforme: "check", a_verifier: "alert", defaut: "alert", incertain: "search", non_exploitable: "x" }[r.statut];
        const zonesEtat = { pot: "ok", couvercle: "ok", etiquette: "ok" };
        r.anomalies.forEach(a => { zonesEtat[a.zone] = a.niveau === "rouge" ? "bad" : (zonesEtat[a.zone] === "bad" ? "bad" : "warn"); });
        const libZone = { pot: "Pot", couvercle: "Couvercle", etiquette: "Étiquette" };
        const zones = Object.keys(libZone).map(z => {
            const vis = r.zones[z] === "inspectee", e = zonesEtat[z];
            const txt = !vis ? "Non visible / non reconnu" : (e === "ok" ? "Aucun défaut détecté" : (e === "bad" ? "Défaut détecté" : "À vérifier"));
            return `<div class="qi-zone ${vis ? "is-" + e : ""}"><strong>${libZone[z]}</strong>${txt}</div>`;
        }).join("");
        const anomalies = r.anomalies.map((a, i) => {
            const [src, cls] = SOURCE[a.source] || ["", "x-badge-dim"];
            return `<article class="qi-anom n-${a.niveau}" data-i="${i}">
              <div class="qi-anom-top"><h3>${esc(a.libelle)}</h3>
                <span class="x-badge ${a.niveau === "rouge" ? "x-badge-bad" : "x-badge-warn"}">${a.niveau === "rouge" ? "Défaut détecté" : "À vérifier"}</span></div>
              <div class="qi-tags"><span class="x-badge x-badge-dim">Zone : ${esc(a.zone_libelle)}</span><span class="x-badge x-badge-dim">${GRAVITE[a.gravite] || ""}</span><span class="x-badge ${cls}">${src}</span></div>
              <div class="qi-conf"><span>Confiance</span><span class="bar"><i style="width:${Math.round(a.confiance * 100)}%"></i></span><b>${Math.round(a.confiance * 100)} %</b></div>
              <p>${esc(a.explication)}</p><p class="qi-reco">${esc(a.recommandation)}</p></article>`;
        }).join("");
        const incert = r.incertaines.length ? `<div class="qi-sub">Indices sous le seuil de décision (${r.incertaines.length})</div><p class="x-help">${r.incertaines.map(x => `${esc(x.libelle)} (${Math.round(x.confiance * 100)} %)`).join(" · ")}</p>` : "";
        const q = r.qualite;
        $("#qi-report").innerHTML = `
          <div class="qi-status st-${r.statut} x-rise"><span class="qi-orb">${ico(orb)}</span><div><h2>${esc(r.titre)}</h2><p>${esc(r.resume)}</p></div></div>
          <div class="qi-zones">${zones}</div>
          ${anomalies ? `<div class="qi-sub">Anomalies (${r.anomalies.length})</div><div class="qi-list">${anomalies}</div>` : ""}
          ${incert}
          <div class="qi-sub">Qualité de l'image</div>
          <div class="qi-quality"><div><b>${q.luminosite}</b>Luminosité</div><div><b>${q.contraste}</b>Contraste</div><div><b>${q.nettete}</b>Netteté</div></div>
          ${(q.avertissements || []).length ? `<p class="x-help" style="margin-top:8px">⚠ ${q.avertissements.map(esc).join(" · ")}</p>` : ""}
          <div class="qi-sub">Non couvert par le modèle</div><p class="x-help">${r.non_couverts.map(esc).join(" · ")}</p>
          <p class="qi-note">${esc(r.avertissement)}</p>`;
        $("#qi-toggle-wrap").hidden = !(r.elements.length);
        if (img.complete) cadres(r); else img.onload = () => cadres(r);
        document.querySelectorAll(".qi-anom").forEach(c => {
            const surligner = on => { const rect = svg.querySelector(`rect[data-i="${c.dataset.i}"]`); if (rect) rect.classList.toggle("b-hl", on); };
            c.addEventListener("mouseenter", () => surligner(true)); c.addEventListener("mouseleave", () => surligner(false));
        });
        const msg = { conforme: ["Aucun défaut détecté dans les catégories connues.", "success"], defaut: ["Défaut détecté : consultez le rapport.", "error"],
            a_verifier: ["Anomalie à vérifier.", "warning"], incertain: ["Résultat incertain.", "warning"], non_exploitable: [r.titre, "warning"] }[r.statut];
        toast(msg[0], msg[1]);
    }

    /* Inclinaison douce des blocs vers le pointeur (désactivée si mouvement réduit) */
    if (!window.matchMedia("(prefers-reduced-motion: reduce)").matches && window.matchMedia("(pointer: fine)").matches) {
        document.querySelectorAll(".qi-orbit").forEach(bloc => {
            bloc.classList.add("qi-tilt");
            bloc.addEventListener("pointermove", e => {
                const r = bloc.getBoundingClientRect(), x = (e.clientX - r.left) / r.width - .5, y = (e.clientY - r.top) / r.height - .5;
                bloc.style.setProperty("--ry", (x * 3).toFixed(2) + "deg"); bloc.style.setProperty("--rx", (-y * 3).toFixed(2) + "deg");
            });
            bloc.addEventListener("pointerleave", () => { bloc.style.setProperty("--ry", "0deg"); bloc.style.setProperty("--rx", "0deg"); });
        });
    }
})();
