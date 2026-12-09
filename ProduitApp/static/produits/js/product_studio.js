/* Studio de conception 3D BeeFlow — interface de conception (module ES) */
import {
    THREE, OrbitControls, webglDisponible, creerScene, construireProduit, disposeObject,
    donneesEtiquette, chargerImage, chargerPolices,
} from "./product_3d_builder.js";

const DATA = JSON.parse(document.getElementById("studio-data").textContent);
const OPT = DATA.options;
const $ = s => document.querySelector(s);
const ico = (n, c) => (window.BeeFlow ? window.BeeFlow.icon(n, c) : "");
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const son = n => window.BeeFlowSons && window.BeeFlowSons.play(n);
const toast = (m, t = "success") => window.BeeFlow ? window.BeeFlow.toast(esc(m), t) : alert(m);
const csrf = () => (document.querySelector("[name=csrfmiddlewaretoken]") || {}).value || "";
const clone = o => JSON.parse(JSON.stringify(o));

/* ---------------- état ---------------- */
const P = DATA.produit;
const ficheVide = {
    nom_commercial: "", description_marketing: "", description_sensorielle: "", numero_lot: "", date_recolte: "",
    date_conditionnement: "", date_peremption: "", dates_confirmees: false, duree_conservation: "",
    conditions_conservation: "", conseils_utilisation: "", informations_complementaires: "", statut: null, logo_url: "",
};
const state = {
    produit: { categorie_produit: P.categorie_produit, origine_florale: P.origine_florale || "", quantite: P.quantite, unite: P.unite, prix: P.prix, etat: P.etat },
    fiche: Object.assign({}, ficheVide, DATA.fiche || {}),
    config: clone(DATA.config),
};
for (const k of ["date_recolte", "date_conditionnement", "date_peremption"]) state.fiche[k] = state.fiche[k] || "";
let dirty = false, section = "packaging", variante = 0, annulation = null, erreurs = {}, logoImg = null;

const SECTIONS = [
    { id: "packaging", t: "Packaging", d: "Contenant, couvercle et matériaux", i: "jar" },
    { id: "couleurs", t: "Couleurs", d: "Palette du produit et de l'étiquette", i: "droplet" },
    { id: "etiquette", t: "Étiquette", d: "Contenu, position et décor", i: "note" },
    { id: "typographie", t: "Typographie", d: "Police et taille du texte", i: "edit" },
    { id: "informations", t: "Informations", d: "Données commerciales du produit", i: "list" },
    { id: "conservation", t: "Conservation", d: "Conditions et conseils d'utilisation", i: "clock" },
    { id: "dates", t: "Dates", d: "Traçabilité saisie par vous", i: "calendar" },
    { id: "apercu", t: "Aperçu final", d: "Vérification et validation", i: "eye" },
];
const CHAMPS_SECTION = {
    informations: ["categorie_produit", "origine_florale", "quantite", "unite", "prix", "etat", "nom_commercial", "description_marketing", "description_sensorielle", "numero_lot", "informations_complementaires"],
    conservation: ["duree_conservation", "conditions_conservation", "conseils_utilisation"],
    dates: ["date_recolte", "date_conditionnement", "date_peremption", "dates_confirmees"],
};

const get = chemin => chemin.split(".").reduce((o, k) => (o == null ? o : o[k]), state);
function set(chemin, valeur, { reconstruire = true } = {}) {
    const ks = chemin.split("."), last = ks.pop();
    ks.reduce((o, k) => o[k], state)[last] = valeur;
    marquerModifie();
    if (chemin === "fiche.nom_commercial") $("#st-name").textContent = valeur || "Produit #" + P.id;
    if (chemin.startsWith("config.scene")) appliquerScene();
    else if (reconstruire) planifierReconstruction();
    delete erreurs[last];
}
function marquerModifie() { dirty = true; $("#st-dirty").hidden = false; }
window.addEventListener("beforeunload", e => { if (dirty) { e.preventDefault(); e.returnValue = ""; } });

/* ---------------- contrôles (DOM, sans injection) ---------------- */
function el(tag, attrs = {}, enfants = []) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
        if (k === "class") n.className = v; else if (k === "text") n.textContent = v;
        else if (k.startsWith("on")) n.addEventListener(k.slice(2), v); else if (v !== false && v != null) n.setAttribute(k, v === true ? "" : v);
    }
    [].concat(enfants).forEach(c => c && n.append(c));
    return n;
}
function groupe(titre, ...enfants) { return el("div", { class: "st-group" }, [el("div", { class: "st-group-title", text: titre }), ...enfants]); }
function champErreur(nom) { return erreurs[nom] ? el("span", { class: "x-error", role: "alert", text: erreurs[nom].join(" ") }) : null; }
function nomChamp(chemin) { return chemin.split(".").pop(); }

function cSelect(label, chemin, options) {
    const s = el("select", { class: "x-select", id: "f-" + chemin, "aria-invalid": erreurs[nomChamp(chemin)] ? "true" : null, onchange: e => set(chemin, e.target.value) });
    for (const [v, l] of (Array.isArray(options) ? options : Object.entries(options))) s.append(el("option", { value: v, text: l, selected: String(get(chemin)) === String(v) }));
    return el("label", { class: "x-field", for: "f-" + chemin }, [el("span", { text: label }), s, champErreur(nomChamp(chemin))]);
}
function cTuiles(label, chemin, options) {
    const box = el("div", { class: "st-tiles", role: "radiogroup", "aria-label": label });
    for (const [v, l] of Object.entries(options)) {
        const b = el("button", { type: "button", class: "st-tile" + (get(chemin) === v ? " is-active" : ""), role: "radio", "aria-checked": String(get(chemin) === v), text: l,
            onclick: () => { set(chemin, v); box.querySelectorAll(".st-tile").forEach(x => { x.classList.toggle("is-active", x === b); x.setAttribute("aria-checked", String(x === b)); }); } });
        box.append(b);
    }
    return el("div", {}, [el("div", { class: "x-label", text: label, style: "margin-bottom:8px" }), box]);
}
function cRange(label, chemin, min, max, pas, fmt = v => v) {
    const out = el("output", { text: fmt(get(chemin)) });
    const maj = i => i.style.setProperty("--p", ((i.value - min) / (max - min) * 100) + "%");
    const r = el("input", { type: "range", class: "x-range", min, max, step: pas, value: get(chemin), "aria-label": label,
        oninput: e => { const v = parseFloat(e.target.value); out.textContent = fmt(v); maj(e.target); set(chemin, v); } });
    maj(r);
    return el("div", { class: "x-field" }, [el("div", { class: "x-range-row" }, [el("span", { text: label }), out]), r]);
}
function cTexte(label, chemin, { max = 120, multi = false, type = "text", aide = "", placeholder = "" } = {}) {
    const attrs = { class: multi ? "x-textarea" : "x-input", id: "f-" + chemin, maxlength: max, placeholder, "aria-invalid": erreurs[nomChamp(chemin)] ? "true" : null,
        oninput: e => set(chemin, e.target.value, { reconstruire: !chemin.startsWith("fiche.description") && !chemin.includes("conservation") && !chemin.includes("conseils") && !chemin.includes("complementaires") }) };
    if (!multi) attrs.type = type;
    if (type === "number") { attrs.step = "0.01"; attrs.min = "0"; delete attrs.maxlength; }
    const champ = el(multi ? "textarea" : "input", attrs);
    champ.value = get(chemin) ?? "";
    return el("label", { class: "x-field", for: "f-" + chemin }, [el("span", { text: label }), champ, aide ? el("span", { class: "x-help", text: aide }) : null, champErreur(nomChamp(chemin))]);
}
function cSwitch(label, chemin) {
    const i = el("input", { type: "checkbox", checked: !!get(chemin), onchange: e => set(chemin, e.target.checked) });
    return el("label", { class: "x-switch" }, [el("span", { text: label }), i]);
}
function cCouleur(label, chemin) {
    const code = el("code", { text: get(chemin) });
    const i = el("input", { type: "color", value: get(chemin), "aria-label": label, oninput: e => { code.textContent = e.target.value.toUpperCase(); set(chemin, e.target.value.toUpperCase()); } });
    return el("div", { class: "st-color" }, [i, el("span", { text: label }), code]);
}

const PALETTES = [   // déclinaisons de la charte BeeFlow
    ["Propolis", { principale: "#E9B949", secondaire: "#654321", etiquette: "#2B1B0F", texte: "#F4D27E", decor: "#E9B949" }],
    ["Cire", { principale: "#855C0B", secondaire: "#E9B949", etiquette: "#FFF9ED", texte: "#2E2219", decor: "#E9B949" }],
    ["Miel", { principale: "#654321", secondaire: "#2B1B0F", etiquette: "#E9B949", texte: "#2B1B0F", decor: "#654321" }],
    ["Brun", { principale: "#E9B949", secondaire: "#F4D27E", etiquette: "#654321", texte: "#FFF9ED", decor: "#F4D27E" }],
    ["Papier", { principale: "#8A5A2B", secondaire: "#E9B949", etiquette: "#F7F2E7", texte: "#654321", decor: "#C98E1A" }],
];

function rendreSection() {
    const s = SECTIONS.find(x => x.id === section), idx = SECTIONS.indexOf(s);
    $("#st-props-step").textContent = `Étape ${idx + 1} / ${SECTIONS.length}`;
    $("#st-props-title").textContent = s.t; $("#st-props-desc").textContent = s.d;
    const body = $("#st-props"); body.replaceChildren();
    if (body.animate) body.animate([{ opacity: 0, transform: "translateY(8px)" }, { opacity: 1, transform: "none" }], { duration: 320, easing: "cubic-bezier(.2,.8,.2,1)" });
    const c = "config.";
    if (section === "packaging") {
        body.append(
            cTuiles("Type de contenant", c + "packaging.type", OPT.types),
            groupe("Forme et dimensions",
                cRange("Hauteur", c + "packaging.hauteur", .7, 1.4, .01, v => Math.round(v * 100) + " %"),
                cRange("Largeur", c + "packaging.largeur", .7, 1.4, .01, v => Math.round(v * 100) + " %")),
            groupe("Couvercle", cSelect("Style du couvercle", c + "packaging.couvercle", OPT.couvercles)),
            groupe("Matériau",
                cSelect("Matériau", c + "packaging.materiau", OPT.materiaux),
                cSelect("Apparence du verre", c + "packaging.verre", OPT.verres),
                cRange("Transparence", c + "packaging.transparence", 0, 1, .01, v => Math.round(v * 100) + " %")),
            groupe("Contenu",
                cSelect("Apparence du contenu", c + "packaging.contenu", OPT.contenus),
                cRange("Niveau de remplissage", c + "packaging.remplissage", .3, .98, .01, v => Math.round(v * 100) + " %")),
        );
    } else if (section === "couleurs") {
        const sw = el("div", { class: "st-swatches" });
        PALETTES.forEach(([nom, pal]) => {
            const b = el("button", { type: "button", class: "st-swatch", title: "Palette " + nom, "aria-label": "Appliquer la palette " + nom,
                onclick: () => { Object.assign(state.config.couleurs, pal); marquerModifie(); planifierReconstruction(); rendreSection(); } });
            Object.values(pal).slice(0, 4).forEach(h => b.append(el("i", { style: "background:" + h })));
            sw.append(b);
        });
        body.append(groupe("Palettes rapides", sw), groupe("Couleurs personnalisées", el("div", { class: "st-colors" }, [
            cCouleur("Couleur principale", c + "couleurs.principale"), cCouleur("Couleur secondaire", c + "couleurs.secondaire"),
            cCouleur("Fond de l'étiquette", c + "couleurs.etiquette"), cCouleur("Texte", c + "couleurs.texte"),
            cCouleur("Couvercle", c + "couleurs.couvercle"), cCouleur("Contenu", c + "couleurs.contenu"),
            cCouleur("Éléments décoratifs", c + "couleurs.decor"),
        ])));
    } else if (section === "etiquette") {
        const logo = el("div", { class: "st-logo" }, [
            state.fiche.logo_url ? el("img", { src: state.fiche.logo_url, alt: "Logo actuel" }) : el("span", { class: "x-hex", style: "width:46px;height:52px" }),
            el("div", {}, [el("strong", { text: "Logo ou image", style: "display:block;font-size:13px" }), el("span", { class: "x-help", text: "PNG, JPG ou WEBP · 2 Mo max." })]),
            el("label", { class: "x-btn x-btn-sm", style: "margin-left:auto" }, [document.createTextNode("Importer"), el("input", { type: "file", accept: "image/png,image/jpeg,image/webp", hidden: true, onchange: e => envoyerLogo(e.target.files[0]) })]),
        ]);
        body.append(
            groupe("Contenu", cTexte("Nom affiché", c + "etiquette.nom", { max: 60, placeholder: state.fiche.nom_commercial || "Nom commercial" }),
                cTexte("Sous-titre", c + "etiquette.sous_titre", { max: 80 })),
            groupe("Logo", logo, cSwitch("Afficher le logo / l'emblème", c + "etiquette.afficher_logo")),
            cTuiles("Style", c + "etiquette.style", OPT.styles),
            groupe("Décoration", cSelect("Décoration", c + "etiquette.decoration", OPT.decorations)),
            groupe("Position et taille",
                cRange("Position verticale", c + "etiquette.position", -.3, .3, .01, v => (v > 0 ? "+" : "") + Math.round(v * 100)),
                cRange("Hauteur", c + "etiquette.hauteur", .3, .8, .01, v => Math.round(v * 100) + " %"),
                cRange("Largeur (tour du pot)", c + "etiquette.largeur", .35, 1, .01, v => Math.round(v * 100) + " %")),
            groupe("Mentions", cSwitch("Afficher le prix", c + "etiquette.afficher_prix"), cSwitch("Afficher le numéro de lot", c + "etiquette.afficher_lot"),
                cSwitch("Afficher la date de péremption", c + "etiquette.afficher_dates")),
        );
    } else if (section === "typographie") {
        body.append(cTuiles("Police", c + "etiquette.police", OPT.polices),
            cRange("Taille du texte", c + "etiquette.taille_texte", .6, 1.6, .01, v => Math.round(v * 100) + " %"),
            groupe("Couleur", el("div", { class: "st-colors" }, [cCouleur("Texte", c + "couleurs.texte"), cCouleur("Fond", c + "couleurs.etiquette")])));
    } else if (section === "informations") {
        body.append(
            groupe("Produit (enregistré dans la fiche produit)",
                cSelect("Catégorie", "produit.categorie_produit", DATA.choix_produit.categories),
                cTexte("Origine florale", "produit.origine_florale", { max: 100, aide: "Jamais déduite automatiquement." }),
                el("div", { class: "st-row2" }, [cTexte("Quantité", "produit.quantite", { type: "number" }), cSelect("Unité", "produit.unite", DATA.choix_produit.unites)]),
                el("div", { class: "st-row2" }, [cTexte("Prix (TND)", "produit.prix", { type: "number" }), cSelect("État", "produit.etat", DATA.choix_produit.etats)])),
            groupe("Textes de la fiche",
                cTexte("Nom commercial", "fiche.nom_commercial", { max: 120 }),
                cTexte("Description", "fiche.description_marketing", { max: 1500, multi: true }),
                cTexte("Description sensorielle", "fiche.description_sensorielle", { max: 1500, multi: true, aide: P.description_sensorielle ? "Texte source : « " + P.description_sensorielle.slice(0, 120) + " »" : "" })),
            groupe("Traçabilité", cTexte("Numéro de lot", "fiche.numero_lot", { max: 40, aide: "Saisi par vous uniquement." })),
            groupe("Complément", cTexte("Informations complémentaires", "fiche.informations_complementaires", { max: 1000, multi: true })),
        );
    } else if (section === "conservation") {
        body.append(cTexte("Durée de conservation", "fiche.duree_conservation", { max: 80, placeholder: "Ex. 24 mois" }),
            cTexte("Conditions de conservation", "fiche.conditions_conservation", { max: 600, multi: true }),
            cTexte("Conseils d'utilisation", "fiche.conseils_utilisation", { max: 600, multi: true }));
    } else if (section === "dates") {
        const msg = el("div", { id: "st-dates-msg" });
        body.append(
            el("p", { class: "x-help", style: "margin-bottom:14px", text: "Les dates ne sont jamais proposées automatiquement : saisissez-les puis confirmez-les." }),
            cTexte("Date de récolte", "fiche.date_recolte", { type: "date" }),
            cTexte("Date de conditionnement", "fiche.date_conditionnement", { type: "date" }),
            cTexte("Date de péremption (DDM)", "fiche.date_peremption", { type: "date" }),
            msg, cSwitch("Je confirme l'exactitude de ces dates", "fiche.dates_confirmees"), champErreur("dates_confirmees"));
        const verifier = () => { const m = controleDates(); msg.replaceChildren(...m.map(t => el("p", { class: "x-error", text: t }))); };
        body.addEventListener("input", verifier); verifier();
    } else if (section === "apercu") {
        const ch = checklist();
        const f = state.fiche, pr = state.produit;
        const lignes = [["Nom commercial", f.nom_commercial || "—"], ["Catégorie", (DATA.choix_produit.categories.find(c => c[0] === pr.categorie_produit) || [, ""])[1]],
            ["Origine", pr.origine_florale || "—"], ["Quantité", `${pr.quantite} ${pr.unite}`], ["Prix", `${pr.prix} TND`], ["Lot", f.numero_lot || "—"],
            ["Contenant", OPT.types[state.config.packaging.type]], ["Étiquette", OPT.styles[state.config.etiquette.style]]];
        const dl = el("dl", { class: "st-summary" }); lignes.forEach(([k, v]) => dl.append(el("dt", { text: k }), el("dd", { text: v })));
        body.append(
            groupe("Vérifications", el("ul", { class: "st-check" }, ch.map(([ok, t]) => el("li", { class: ok ? "" : "is-ko", text: t })))),
            groupe("Récapitulatif", dl),
            groupe("Mise en page de la fiche", cSelect("Modèle", "config.mise_en_page.modele", OPT.modeles),
                cSwitch("Description", "config.mise_en_page.afficher_description"), cSwitch("Conservation", "config.mise_en_page.afficher_conservation"),
                cSwitch("Conseils d'utilisation", "config.mise_en_page.afficher_conseils")),
            groupe("Scène 3D", cSelect("Éclairage", "config.scene.eclairage", OPT.eclairages), cSelect("Arrière-plan", "config.scene.fond", OPT.fonds),
                cSwitch("Rotation automatique", "config.scene.rotation_auto")),
            el("div", { style: "display:grid;gap:8px" }, [
                el("button", { type: "button", class: "x-btn x-btn-primary", onclick: () => enregistrer("valider") }, [document.createTextNode("Valider la conception")]),
                state.fiche.statut ? el("a", { class: "x-btn", href: DATA.urls.fiche, target: "_blank", rel: "noopener" }, [document.createTextNode("Ouvrir la fiche imprimable")]) : null,
                state.fiche.statut ? el("button", { type: "button", class: "x-btn x-btn-danger", onclick: supprimerFiche }, [document.createTextNode("Supprimer la fiche 3D")]) : null,
            ]),
        );
    }
    document.querySelectorAll("#st-nav button").forEach(b => b.classList.toggle("is-active", b.dataset.section === section));
}

function controleDates() {
    const f = state.fiche, m = [];
    if (f.date_recolte && f.date_conditionnement && f.date_conditionnement < f.date_recolte) m.push("Le conditionnement précède la récolte.");
    const ref = f.date_conditionnement || f.date_recolte;
    if (ref && f.date_peremption && f.date_peremption <= ref) m.push("La date de péremption doit être postérieure.");
    return m;
}
function checklist() {
    const f = state.fiche, aDates = f.date_recolte || f.date_conditionnement || f.date_peremption;
    return [
        [!!f.nom_commercial.trim(), "Nom commercial renseigné"],
        [!aDates || f.dates_confirmees, aDates ? "Dates saisies et confirmées" : "Aucune date saisie (facultatif)"],
        [controleDates().length === 0, "Dates cohérentes"],
        [!!f.numero_lot, f.numero_lot ? "Numéro de lot renseigné" : "Numéro de lot non renseigné (facultatif)"],
        [parseFloat(state.produit.prix) >= 0, "Prix valide"],
    ];
}

function rendreNav() {
    const nav = $("#st-nav"); nav.replaceChildren();
    SECTIONS.forEach((s, i) => {
        const b = el("button", { type: "button", "data-section": s.id, onclick: () => { section = s.id; rendreSection(); } });
        b.innerHTML = `<span class="st-nav-ico">${ico(s.i)}</span><span>${esc(s.t)}<small>${String(i + 1).padStart(2, "0")}</small></span>`;
        const champs = CHAMPS_SECTION[s.id] || [];
        if (champs.some(c => erreurs[c])) b.classList.add("has-error");
        nav.append(b);
    });
}

/* ---------------- scène 3D ---------------- */
let stage = null, controls = null, produit3d = null, rebuildPrevu = false, intro = 0, enPause = false;
const canvasEl = $("#st-canvas");

function donnees() {
    const pr = state.produit;
    return donneesEtiquette({ categorie_libelle: (DATA.choix_produit.categories.find(c => c[0] === pr.categorie_produit) || [, ""])[1], origine_florale: pr.origine_florale, quantite: pr.quantite, unite: pr.unite, prix: pr.prix }, state.fiche);
}
function planifierReconstruction() {
    if (!stage || rebuildPrevu) return;
    rebuildPrevu = true;
    requestAnimationFrame(() => { rebuildPrevu = false; reconstruire(); });
}
function reconstruire() {
    const ancien = produit3d;
    const rot = ancien ? ancien.rotation.y : 0;
    produit3d = construireProduit(state.config, donnees(), logoImg);
    produit3d.rotation.y = rot;
    stage.scene.add(produit3d);
    if (ancien) {
        const h0 = ancien.userData.hauteur || 1, h1 = produit3d.userData.hauteur || 1;
        disposeObject(ancien);
        if (Math.abs(h1 - h0) / h0 > .12 && controls) vueParDefaut();   // recadrage si la taille change nettement
    }
}
function appliquerScene() {
    if (!stage) return;
    stage.appliquerAmbiance(state.config.scene.eclairage, state.config.scene.fond);
    controls.autoRotate = state.config.scene.rotation_auto;
    const b = document.querySelector('[data-tool="rotate"]');
    b.classList.toggle("is-on", controls.autoRotate); b.setAttribute("aria-pressed", String(controls.autoRotate));
}
function vueParDefaut(anime = true) {
    // cadrage adapté à la taille réelle du produit ET au format de l'écran (mobile compris)
    const boite = new THREE.Box3().setFromObject(produit3d), taille = boite.getSize(new THREE.Vector3()), centre = boite.getCenter(new THREE.Vector3());
    const tanV = Math.tan(THREE.MathUtils.degToRad(stage.camera.fov / 2)), aspect = Math.max(.35, stage.camera.aspect);
    const d = Math.max((taille.y * .5 + .35) / tanV, (Math.max(taille.x, taille.z) * .5 + .35) / (tanV * aspect)) * 1.12;
    const dir = new THREE.Vector3(.32, .3, .9).normalize();
    const pos = centre.clone().add(dir.multiplyScalar(d)), cible = centre.clone();
    if (!anime) { stage.camera.position.copy(pos); controls.target.copy(cible); controls.update(); return; }
    animerCamera(pos, cible);
}
function animerCamera(pos, cible, duree = 900) {
    const p0 = stage.camera.position.clone(), c0 = controls.target.clone(), t0 = performance.now();
    function pas(t) {
        const k = Math.min(1, (t - t0) / duree), e = 1 - Math.pow(1 - k, 3);
        stage.camera.position.lerpVectors(p0, pos, e); controls.target.lerpVectors(c0, cible, e);
        if (k < 1) requestAnimationFrame(pas);
    }
    requestAnimationFrame(pas);
}

async function initScene() {
    if (!webglDisponible()) { $("#st-loading").hidden = true; $("#st-fallback").hidden = false; return; }
    await chargerPolices();
    logoImg = await chargerImage(state.fiche.logo_url);
    stage = creerScene(canvasEl);
    controls = new OrbitControls(stage.camera, canvasEl);
    Object.assign(controls, { enableDamping: true, dampingFactor: .08, minDistance: 1.4, maxDistance: 9, maxPolarAngle: Math.PI * .52, autoRotateSpeed: 1.2, screenSpacePanning: true });
    stage.redimensionner();
    reconstruire();
    const s = state.config.scene;
    if (DATA.fiche && s.camera && stage.camera.aspect > 1) { stage.camera.position.set(...s.camera); controls.target.set(...s.cible); controls.update(); }
    else vueParDefaut(false);
    appliquerScene();
    new ResizeObserver(() => stage.redimensionner()).observe(canvasEl);
    intro = performance.now();
    produit3d.scale.setScalar(.001);
    const boucle = t => {
        if (enPause) return;
        const k = Math.min(1, (t - intro) / 900);
        if (produit3d && k < 1) produit3d.scale.setScalar(.001 + (1 - Math.pow(1 - k, 3)) * .999);
        else if (produit3d && produit3d.scale.x !== 1) produit3d.scale.setScalar(1);
        controls.update();
        stage.renderer.render(stage.scene, stage.camera);
        requestAnimationFrame(boucle);
    };
    requestAnimationFrame(boucle);
    document.addEventListener("visibilitychange", () => { enPause = document.hidden; if (!enPause) requestAnimationFrame(boucle); });
    setTimeout(() => $("#st-loading").classList.add("is-done"), 250);
}
window.addEventListener("pagehide", () => { if (stage) { disposeObject(produit3d); controls.dispose(); stage.liberer(); stage = null; } });

/* outils de la caméra */
document.querySelector(".st-tools").addEventListener("click", e => {
    const b = e.target.closest("[data-tool]"); if (!b || !stage) return;
    const outil = b.dataset.tool;
    if (outil === "rotate") set("config.scene.rotation_auto", !controls.autoRotate);
    if (outil === "reset") vueParDefaut();
    if (outil === "zoom-in" || outil === "zoom-out") {
        const dir = stage.camera.position.clone().sub(controls.target), f = outil === "zoom-in" ? .8 : 1.25;
        const d = THREE.MathUtils.clamp(dir.length() * f, controls.minDistance, controls.maxDistance);
        animerCamera(controls.target.clone().add(dir.setLength(d)), controls.target.clone(), 350);
    }
    if (outil === "light") {
        const modes = Object.keys(OPT.eclairages), i = (modes.indexOf(state.config.scene.eclairage) + 1) % modes.length;
        set("config.scene.eclairage", modes[i]); toast("Éclairage : " + OPT.eclairages[modes[i]], "info");
        if (section === "apercu") rendreSection();
    }
    if (outil === "fullscreen") basculerPleinEcran();
});

/* plein écran : API native (avec préfixe Safari), sinon plein écran de secours en CSS */
const ICO_FS = "M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5", ICO_FS_SORTIE = "M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5";
const elementPlein = () => document.fullscreenElement || document.webkitFullscreenElement || null;
function majBoutonPleinEcran() {
    const st = $("#st-stage"), actif = elementPlein() === st || st.classList.contains("is-pseudo-fs");
    const b = document.querySelector('[data-tool="fullscreen"]'); if (!b) return;
    b.classList.toggle("is-on", actif); b.setAttribute("aria-pressed", String(actif));
    b.title = actif ? "Quitter le plein écran (Échap)" : "Plein écran";
    const chemin = b.querySelector("path"); if (chemin) chemin.setAttribute("d", actif ? ICO_FS_SORTIE : ICO_FS);
    if (stage) requestAnimationFrame(() => stage.redimensionner());
}
function pleinEcranSecours(actif) {
    $("#st-stage").classList.toggle("is-pseudo-fs", actif);
    document.documentElement.classList.toggle("st-no-scroll", actif);
    majBoutonPleinEcran();
}
function basculerPleinEcran() {
    const st = $("#st-stage");
    if (elementPlein()) { (document.exitFullscreen || document.webkitExitFullscreen).call(document); return; }
    if (st.classList.contains("is-pseudo-fs")) { pleinEcranSecours(false); return; }
    const demander = st.requestFullscreen || st.webkitRequestFullscreen;
    if (!demander) { pleinEcranSecours(true); return; }
    try {
        const r = demander.call(st);
        if (r && typeof r.catch === "function") r.catch(() => pleinEcranSecours(true));
    } catch (e) { pleinEcranSecours(true); }
}
document.addEventListener("fullscreenchange", majBoutonPleinEcran);
document.addEventListener("webkitfullscreenchange", majBoutonPleinEcran);
document.addEventListener("keydown", e => { if (e.key === "Escape" && $("#st-stage").classList.contains("is-pseudo-fs")) pleinEcranSecours(false); });

/* ---------------- génération intelligente ---------------- */
async function generer({ silencieux = false } = {}) {
    const bouton = $("#st-regen"); bouton.disabled = true;
    try {
        const r = await fetch(DATA.urls.generer, { method: "POST", headers: { "Content-Type": "application/json", "X-CSRFToken": csrf() }, body: JSON.stringify({ variante, config: state.config }) });
        const j = await r.json();
        if (!r.ok || !j.ok) throw new Error(j.message || "Génération impossible.");
        annulation = { fiche: clone(state.fiche), config: clone(state.config) };
        Object.assign(state.fiche, j.textes);
        state.config = j.config;
        variante = j.variante + 1;
        abeille.proposer(j.suggestions, silencieux);
        $("#st-name").textContent = state.fiche.nom_commercial;
        if (!silencieux) marquerModifie();
        planifierReconstruction(); appliquerScene(); rendreSection();

    } catch (err) { toast(err.message, "error"); }
    finally { bouton.disabled = false; }
}
$("#st-regen").addEventListener("click", () => generer());

/* ---------------- abeille assistante (✓ garder / ✕ rejeter) ---------------- */
const abeille = (() => {
    const bulle = $("#st-assistant"), btn = $("#st-bee-btn"), boite = $("#st-bee");
    let ctx = null;
    function sonActif() { try { return localStorage.getItem("beeflow_son") !== "0"; } catch (e) { return true; } }
    /* « bzzzz » synthétisé (Web Audio) : dent de scie + vibrato rapide + filtre passe-bande */
    function bzz(duree = .7) {
        if (!sonActif()) return;
        try {
            ctx = ctx || new (window.AudioContext || window.webkitAudioContext)();
            if (ctx.state === "suspended") ctx.resume();
            const t = ctx.currentTime, osc = ctx.createOscillator(), osc2 = ctx.createOscillator(), lfo = ctx.createOscillator(), lfoGain = ctx.createGain();
            const trem = ctx.createOscillator(), tremGain = ctx.createGain(), filtre = ctx.createBiquadFilter(), gain = ctx.createGain(), mod = ctx.createGain();
            osc.type = "sawtooth"; osc2.type = "square";
            osc.frequency.setValueAtTime(205, t); osc.frequency.linearRampToValueAtTime(240, t + duree * .4); osc.frequency.linearRampToValueAtTime(195, t + duree);
            osc2.frequency.setValueAtTime(207, t); osc2.frequency.linearRampToValueAtTime(242, t + duree * .4); osc2.frequency.linearRampToValueAtTime(197, t + duree);
            lfo.frequency.value = 26; lfoGain.gain.value = 9; lfo.connect(lfoGain); lfoGain.connect(osc.frequency); lfoGain.connect(osc2.frequency);
            trem.frequency.value = 38; tremGain.gain.value = .35; trem.connect(tremGain); mod.gain.value = .65; tremGain.connect(mod.gain);
            filtre.type = "bandpass"; filtre.frequency.value = 900; filtre.Q.value = 1.4;
            gain.gain.setValueAtTime(0, t); gain.gain.linearRampToValueAtTime(.09, t + .06); gain.gain.setValueAtTime(.09, t + duree - .18); gain.gain.exponentialRampToValueAtTime(.0001, t + duree);
            const mix = ctx.createGain(); mix.gain.value = .5;
            osc.connect(mix); osc2.connect(mix); mix.connect(filtre); filtre.connect(mod); mod.connect(gain); gain.connect(ctx.destination);
            [osc, osc2, lfo, trem].forEach(o => { o.start(t); o.stop(t + duree + .05); });
        } catch (e) { /* audio indisponible : silencieux */ }
    }
    function bourdonner() { boite.classList.remove("is-buzzing"); void boite.offsetWidth; boite.classList.add("is-buzzing"); bzz(); }
    function ouvrir(son = true) { bulle.hidden = false; btn.setAttribute("aria-expanded", "true"); $("#st-bee-dot").hidden = true; if (son) bourdonner(); }
    function fermer() { bulle.hidden = true; btn.setAttribute("aria-expanded", "false"); }
    function etatAccueil() {
        $("#st-bee-title").textContent = "Bzzz ! Besoin d'une idée ?";
        $("#st-bee-text").textContent = "Je peux proposer un packaging, une étiquette et des textes à partir des données réelles du produit. Vous gardez ou rejetez ma proposition.";
        $("#st-suggestions").replaceChildren(); $("#st-bee-actions").hidden = true; $("#st-bee-ask").hidden = false;
    }
    function proposer(suggestions, silencieux) {
        $("#st-bee-title").textContent = silencieux ? "Bzzz ! J'ai préparé une première conception" : "Bzzz ! Voici ma proposition";
        $("#st-bee-text").textContent = silencieux ? "Proposée à partir des informations du produit. Tout reste modifiable." : "Gardez-la (✓) ou revenez à la conception précédente (✕).";
        $("#st-suggestions").replaceChildren(...suggestions.map(t => el("li", { text: t })));
        $("#st-bee-actions").hidden = false; $("#st-bee-ask").hidden = true;
        $("#st-reject").hidden = !annulation || silencieux;
        $("#st-bee-actions").style.gridTemplateColumns = $("#st-reject").hidden ? "1fr" : "";
        if (silencieux) { $("#st-bee-dot").hidden = false; boite.classList.add("is-buzzing"); }
        else ouvrir();
    }
    btn.addEventListener("click", () => {
        if (!bulle.hidden) { fermer(); return; }
        if (!$("#st-suggestions").children.length) etatAccueil();
        ouvrir();
    });
    $("#st-accept").addEventListener("click", () => {
        annulation = null; fermer(); $("#st-suggestions").replaceChildren();
        toast("Proposition gardée. Tout reste modifiable.", "success");
    });
    $("#st-reject").addEventListener("click", () => {
        if (!annulation) return fermer();
        state.fiche = annulation.fiche; state.config = annulation.config; annulation = null;
        $("#st-name").textContent = state.fiche.nom_commercial || "Produit #" + P.id;
        planifierReconstruction(); appliquerScene(); rendreSection(); fermer(); $("#st-suggestions").replaceChildren();
        toast("Proposition rejetée : conception précédente restaurée.", "info");
    });
    $("#st-bee-ask").addEventListener("click", () => generer());
    document.addEventListener("keydown", e => { if (e.key === "Escape" && !bulle.hidden) fermer(); });
    return { proposer, fermer };
})();

/* ---------------- logo ---------------- */
async function envoyerLogo(fichier) {
    if (!fichier) return;
    if (fichier.size > 2 * 1024 * 1024) return toast("Logo trop lourd (2 Mo maximum).", "error");
    const fd = new FormData(); fd.append("logo", fichier);
    const r = await fetch(DATA.urls.logo, { method: "POST", headers: { "X-CSRFToken": csrf() }, body: fd });
    const j = await r.json().catch(() => ({}));
    if (!r.ok || !j.ok) return toast(j.message || "Import du logo impossible.", "error");
    state.fiche.logo_url = j.logo_url; if (!state.fiche.statut) state.fiche.statut = "brouillon";
    logoImg = await chargerImage(j.logo_url); state.config.etiquette.afficher_logo = true;
    planifierReconstruction(); rendreSection(); toast(j.message);
}

/* ---------------- confirmation ---------------- */
function confirmer(titre, texte) {
    return new Promise(res => {
        const m = $("#st-modal"); $("#st-modal-title").textContent = titre; $("#st-modal-text").textContent = texte; m.hidden = false;
        const ok = m.querySelector('[data-modal="ok"]'); ok.focus();
        const fin = v => { m.hidden = true; m.removeEventListener("click", clic); document.removeEventListener("keydown", touche); res(v); };
        const clic = e => { const a = e.target.closest("[data-modal]"); if (a) fin(a.dataset.modal === "ok"); else if (e.target === m) fin(false); };
        const touche = e => { if (e.key === "Escape") fin(false); };
        m.addEventListener("click", clic); document.addEventListener("keydown", touche);
    });
}

/* ---------------- sauvegarde ---------------- */
async function capturerRendu() {
    if (!stage) return null;
    const pos = stage.camera.position.clone(), cible = controls.target.clone(), rot = produit3d.rotation.y;
    produit3d.rotation.y = 0; produit3d.scale.setScalar(1);
    const boite = new THREE.Box3().setFromObject(produit3d), taille = boite.getSize(new THREE.Vector3()), centre = boite.getCenter(new THREE.Vector3());
    const rayon = Math.max(taille.y, taille.x * 1.05) * .62, dist = rayon / Math.tan(THREE.MathUtils.degToRad(stage.camera.fov / 2)) + taille.z * .5;
    stage.camera.position.set(centre.x + dist * .3, centre.y + dist * .3, centre.z + dist * .92); stage.camera.lookAt(centre);
    const blob = await stage.capturer(1024, "image/jpeg");
    stage.camera.position.copy(pos); controls.target.copy(cible); produit3d.rotation.y = rot; controls.update();
    return blob;
}
async function enregistrer(action) {
    if (action === "valider") {
        const ko = checklist().filter(([ok], i) => !ok && i < 3);
        if (ko.length) { section = "apercu"; rendreSection(); son("erreur"); return toast("Complétez les vérifications avant de valider.", "warning"); }
        const ok = await confirmer("Valider la conception ?", "La fiche sera enregistrée et publiée dans la Galerie 3D des produits. Vous pourrez toujours la modifier ensuite.");
        if (!ok) return;
    }
    const boutons = [$("#st-save"), $("#st-validate")]; boutons.forEach(b => b.disabled = true);
    try {
        if (stage) { state.config.scene.camera = stage.camera.position.toArray().map(v => +v.toFixed(3)); state.config.scene.cible = controls.target.toArray().map(v => +v.toFixed(3)); }
        const fiche = {}; for (const k of Object.keys(ficheVide)) if (!["statut", "logo_url"].includes(k)) fiche[k] = state.fiche[k] ?? "";
        const fd = new FormData();
        fd.append("payload", JSON.stringify({ action, produit: state.produit, fiche, config: state.config }));
        const rendu = await capturerRendu(); if (rendu) fd.append("rendu", rendu, "rendu.jpg");
        const r = await fetch(DATA.urls.sauvegarder, { method: "POST", headers: { "X-CSRFToken": csrf() }, body: fd });
        const j = await r.json().catch(() => ({ message: "Réponse inattendue du serveur." }));
        if (!r.ok || !j.ok) {
            erreurs = j.erreurs || {}; rendreNav();
            const premier = Object.keys(erreurs)[0];
            const cible = Object.entries(CHAMPS_SECTION).find(([, champs]) => champs.includes(premier));
            if (cible) section = cible[0];
            rendreSection(); son("erreur");
            return toast(j.message || "Enregistrement impossible.", "error");
        }
        erreurs = {}; dirty = false; $("#st-dirty").hidden = true;
        state.fiche.statut = j.fiche.statut; state.fiche.logo_url = j.fiche.logo_url;
        const badge = $("#st-statut");
        badge.className = "x-badge " + (j.fiche.statut === "validee" ? "x-badge-good" : "x-badge-warn");
        badge.textContent = j.fiche.statut === "validee" ? "Validée" : "Brouillon";
        $("#st-validate").lastChild.textContent = j.fiche.statut === "validee" ? " Mettre à jour la fiche" : " Valider la conception";
        rendreNav(); rendreSection(); son("valide");
        toast(j.message, "success");
        if (action === "valider") {
            const go = await confirmer("Fiche publiée", "Voulez-vous ouvrir la Galerie 3D des produits ?");
            if (go) window.location.href = DATA.urls.galerie;
        }
    } catch (err) { toast("Erreur réseau : la fiche n'a pas été enregistrée.", "error"); }
    finally { boutons.forEach(b => b.disabled = false); }
}
async function supprimerFiche() {
    const ok = await confirmer("Supprimer la fiche 3D ?", "La conception et son rendu seront supprimés. Le produit lui-même n'est pas modifié.");
    if (!ok) return;
    const url = DATA.urls.sauvegarder.replace("sauvegarder/", "supprimer/");
    const r = await fetch(url, { method: "POST", headers: { "X-CSRFToken": csrf() } });
    const j = await r.json().catch(() => ({}));
    if (r.ok && j.ok) { dirty = false; window.location.href = DATA.urls.detail; } else toast(j.message || "Suppression impossible.", "error");
}
$("#st-save").addEventListener("click", () => enregistrer("brouillon"));
$("#st-validate").addEventListener("click", () => enregistrer("valider"));
if (state.fiche.statut === "validee") $("#st-validate").lastChild.textContent = " Mettre à jour la fiche";

/* ---------------- démarrage ---------------- */
rendreNav(); rendreSection();
initScene().then(() => { if (!DATA.fiche) generer({ silencieux: true }); });
