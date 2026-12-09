/* ==========================================================================
   L'Univers de la Ruche — Galerie 3D des produits (module ES)
   Parcours :
   1. entrée : un rideau de miel coule et dévoile le catalogue
   2. un filet de miel tombe, forme une goutte qui se transforme en pot
   3. les produits apparaissent par transitions liquides (remplissage par le bas)
   4. des éléments naturels tournent autour du produit au premier plan
   5. le décor change à chaque changement d'univers (catégorie)
   6. le produit choisi apparaît avec un zoom cinématographique, rotation 360°
   ========================================================================== */
import { THREE, webglDisponible, creerScene, construireProduit, disposeObject, chargerImage, chargerPolices } from "./product_3d_builder.js";

const DATA = JSON.parse(document.getElementById("galerie-data").textContent);
const PRODUITS = DATA.produits;
const $ = s => document.querySelector(s);
const HW = $("#hw");
const REDUIT = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const LIBELLES = Object.fromEntries(DATA.categories || []);
/* sons (produits_sons.js) ; l'ambiance d'ouverture attend le premier geste si le navigateur bloque l'audio */
const son = n => window.BeeFlowSons ? window.BeeFlowSons.play(n) : false;
let ambianceEnAttente = 0;
["pointerdown", "keydown", "wheel"].forEach(ev => window.addEventListener(ev, () => {
    if (ambianceEnAttente && performance.now() < ambianceEnAttente) { ambianceEnAttente = 0; son("ouverture"); }
}, { passive: true }));

/* ---------- univers visuels par catégorie ---------- */
const UNIVERS = {
    "":           { kicker: "L'Univers de la Ruche", nom: "Tous les trésors de la ruche", texte: "Miel, pollen, propolis, gelée royale et cire réunis. Faites défiler les produits ou choisissez un univers.", haut: "#4A2E14", bas: "#140A04", lueur: "#E9B949", clair: false, rideau: ["#F6C453", "#E39A12", "#B86A00"] },
    miel:         { kicker: "Univers doré", nom: "Le miel", texte: "Un environnement doré, entre alvéoles de cire, gouttes de miel et fleurs butinées.", haut: "#D99A1E", bas: "#5C2F04", lueur: "#FFE08A", clair: true, rideau: ["#FFD36B", "#E8A317", "#A85F00"] },
    pollen:       { kicker: "Univers naturel", nom: "Le pollen", texte: "Un univers jaune et végétal : grains de pollen, pétales et feuillage.", haut: "#F0D45A", bas: "#5E7224", lueur: "#FFF6B0", clair: true, rideau: ["#FFF08A", "#E9C93A", "#8DA236"] },
    propolis:     { kicker: "Univers ambré", nom: "La propolis", texte: "Un environnement ambré de résine et de rameaux, chaud et profond.", haut: "#9A4612", bas: "#220E04", lueur: "#F08A3A", clair: false, rideau: ["#E9893A", "#B5521B", "#6A2A08"] },
    gelee_royale: { kicker: "Univers nacré", nom: "La gelée royale", texte: "Un écrin crème et nacré, ponctué de perles et d'alvéoles claires.", haut: "#FBF1DC", bas: "#CDB78C", lueur: "#FFFFFF", clair: true, rideau: ["#FFFBF0", "#F1DFB8", "#C9AE78"] },
    cire:         { kicker: "Univers de cire", nom: "La cire", texte: "La douceur des rayons de cire, alvéole après alvéole.", haut: "#F5E2A8", bas: "#9F7A2E", lueur: "#FFF4CF", clair: true, rideau: ["#FFF1C2", "#EDCB6E", "#A9812F"] },
};
const NATURE = {
    miel: [["alveole", 5], ["goutte", 6], ["fleur", 3]],
    pollen: [["grain", 10], ["fleur", 4], ["feuille", 3]],
    propolis: [["resine", 6], ["rameau", 3], ["feuille", 3], ["goutteAmbre", 2]],
    gelee_royale: [["perle", 8], ["alveoleClaire", 4], ["fleur", 2]],
    cire: [["alveoleClaire", 8], ["goutte", 4]],
};

/* ---------- état ---------- */
let filtreCat = "", recherche = "", selection = new Set();
let vis = [];              // indices des produits visibles, dans l'ordre du carrousel
let actif = 0, posCarrousel = 0;
let detail = null;         // { idx, rot, phase }
let intro = null;          // séquence du filet de miel
let pret = false;
const visiblesFiltre = () => PRODUITS.map((_, i) => i).filter(i => {
    const p = PRODUITS[i], q = recherche.toLowerCase();
    return (!filtreCat || p.categorie === filtreCat) && (!q || [p.nom, p.origine, p.lot, p.categorie_libelle].some(v => (v || "").toLowerCase().includes(q)));
});

/* ---------- export Word et compteurs (fonctionnent aussi sans WebGL) ---------- */
document.querySelectorAll("[data-count]").forEach(s => { const c = s.dataset.count; s.textContent = PRODUITS.filter(p => !c || p.categorie === c).length; });
function majExport() {   // un seul bouton : la sélection si elle existe, sinon les produits affichés
    const lien = $("#ga-export-all");
    if (selection.size) { lien.href = DATA.urls.export + "?ids=" + [...selection].join(","); $("#ga-export-txt").textContent = `Exporter la sélection (${selection.size})`; return; }
    const params = new URLSearchParams(); if (filtreCat) params.set("categorie", filtreCat); if (recherche) params.set("q", recherche);
    lien.href = DATA.urls.export + (params.toString() ? "?" + params : ""); $("#ga-export-txt").textContent = "Exporter en Word";
}
majExport();

/* ---------- rideaux de miel (SVG) ---------- */
function cheminGoutte(graine, n) {
    let s = graine; const rnd = () => (s = (s * 9301 + 49297) % 233280) / 233280;
    const w = 100 / n; let d = "M0,0 H100 V100";
    for (let i = n - 1; i >= 0; i--) {
        const cx = (i + .5) * w + (rnd() - .5) * w * .3, hw = w * (.16 + rnd() * .16), L = 100 + 6 + rnd() * 26;
        d += ` L${(cx + hw).toFixed(2)},100 C${(cx + hw).toFixed(2)},${(L - hw * 1.2).toFixed(2)} ${(cx + hw * .6).toFixed(2)},${(L + hw * .8).toFixed(2)} ${cx.toFixed(2)},${(L + hw * .8).toFixed(2)}`
           + ` C${(cx - hw * .6).toFixed(2)},${(L + hw * .8).toFixed(2)} ${(cx - hw).toFixed(2)},${(L - hw * 1.2).toFixed(2)} ${(cx - hw).toFixed(2)},100`;
    }
    return d + " L0,100 Z";
}
$("#hw-drip-a").setAttribute("d", cheminGoutte(7, 13));
function couleursRideau(el, u) { const [a, b, c] = UNIVERS[u].rideau; el.style.setProperty("--hw-c1", a); el.style.setProperty("--hw-c2", b); el.style.setProperty("--hw-c3", c); }
couleursRideau($("#hw-curtain"), "");
let graineWipe = 11;
function vaguePleine(u, auMilieu) {
    const w = $("#hw-wipe"); couleursRideau(w, u);
    $("#hw-drip-b").setAttribute("d", cheminGoutte(graineWipe += 17, 11));
    w.classList.remove("is-on"); void w.offsetWidth; w.classList.add("is-on");
    setTimeout(auMilieu, REDUIT ? 0 : 560);
}

/* ---------- repli sans WebGL ---------- */
if (!webglDisponible()) {
    HW.hidden = true; $("#ga-fallback").hidden = false;
    throw new Error("WebGL indisponible : affichage de repli.");
}

/* ---------- scène ---------- */
const canvasEl = $("#hw-canvas");
const stage = creerScene(canvasEl, { podium: false, ombres: false });
const { scene, camera, renderer } = stage;
stage.appliquerAmbiance("chaud", "propolis");
scene.background = null;
renderer.localClippingEnabled = true;
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
camera.near = .05; camera.far = 200;

/* fond d'univers : sphère dégradée + halo, couleurs interpolées */
const fondU = { uHaut: { value: new THREE.Color(UNIVERS[""].haut) }, uBas: { value: new THREE.Color(UNIVERS[""].bas) }, uLueur: { value: new THREE.Color(UNIVERS[""].lueur) }, uTemps: { value: 0 }, uClair: { value: 0 } };
const fond = new THREE.Mesh(new THREE.SphereGeometry(80, 48, 24), new THREE.ShaderMaterial({
    uniforms: fondU, side: THREE.BackSide, depthWrite: false, fog: false,
    vertexShader: "varying vec3 vDir; void main(){ vDir = normalize(position); gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }",
    fragmentShader: `uniform vec3 uHaut; uniform vec3 uBas; uniform vec3 uLueur; uniform float uTemps; uniform float uClair; varying vec3 vDir;
      float h(vec2 p){ return fract(sin(dot(p, vec2(12.9898,78.233))) * 43758.5453); }
      void main(){
        float t = smoothstep(-.55, .7, vDir.y);
        vec3 c = mix(uBas, uHaut, t);
        float face = max(dot(vDir, normalize(vec3(.12, .08, -1.0))), 0.0);
        c += uLueur * pow(face, 7.0) * mix(.55, .35, uClair);
        float rayons = pow(max(sin(atan(vDir.x, -vDir.z) * 9.0 + uTemps * .15), 0.0), 6.0) * pow(face, 3.0) * .08;
        c += uLueur * rayons;
        c += (h(gl_FragCoord.xy + uTemps) - .5) * .018;
        gl_FragColor = vec4(c, 1.0);
        #include <colorspace_fragment>
      }`,
}));
scene.add(fond);
let uCible = "";

/* matériaux naturels partagés */
const matMiel = new THREE.MeshPhysicalMaterial({ color: 0xE8A317, roughness: .1, metalness: 0, clearcoat: 1, clearcoatRoughness: .05, transmission: .3, thickness: 1, ior: 1.49, attenuationColor: new THREE.Color(0xB86A00), attenuationDistance: .7, emissive: 0x6a3400, emissiveIntensity: .35 });
const MATS = {
    miel: matMiel,
    ambre: new THREE.MeshPhysicalMaterial({ color: 0xC0601E, roughness: .15, clearcoat: 1, transmission: .25, thickness: .8, emissive: 0x4a1a00, emissiveIntensity: .35 }),
    cire: new THREE.MeshStandardMaterial({ color: 0xF0C445, roughness: .45, emissive: 0x3a2300, emissiveIntensity: .25 }),
    cireClaire: new THREE.MeshStandardMaterial({ color: 0xF7E3A4, roughness: .55, emissive: 0x2a1c00, emissiveIntensity: .15 }),
    petale: new THREE.MeshStandardMaterial({ color: 0xFFFBF1, roughness: .6, side: THREE.DoubleSide }),
    coeur: new THREE.MeshStandardMaterial({ color: 0xF2B705, roughness: .8 }),
    pollen: new THREE.MeshStandardMaterial({ color: 0xF4A90C, roughness: .85, emissive: 0x3a2000, emissiveIntensity: .2 }),
    bois: new THREE.MeshStandardMaterial({ color: 0x6B4423, roughness: .9 }),
    feuille: new THREE.MeshStandardMaterial({ color: 0x7A9A34, roughness: .7, side: THREE.DoubleSide }),
    perle: new THREE.MeshPhysicalMaterial({ color: 0xFFF6E6, roughness: .15, clearcoat: 1, sheen: 1, sheenColor: new THREE.Color(0xffe9c7) }),
};
const profilGoutte = []; for (let i = 0; i <= 16; i++) { const t = i / 16, a = t * Math.PI; profilGoutte.push(new THREE.Vector2(Math.sin(a) * (1 - t * .55) * .5 * Math.pow(t, .35), -Math.cos(a) * .55)); }
const formeFeuille = new THREE.Shape(); formeFeuille.moveTo(0, 0); formeFeuille.quadraticCurveTo(.09, .12, 0, .28); formeFeuille.quadraticCurveTo(-.09, .12, 0, 0);
const GEOS = {
    alveole: new THREE.CylinderGeometry(.13, .13, .07, 6),
    goutte: new THREE.LatheGeometry(profilGoutte, 20).scale(.17, .2, .17),
    grain: new THREE.IcosahedronGeometry(.045, 1),
    resine: new THREE.DodecahedronGeometry(.08),
    rameau: new THREE.CylinderGeometry(.012, .02, .55, 6),
    feuille: new THREE.ShapeGeometry(formeFeuille),
    perle: new THREE.SphereGeometry(.055, 20, 14),
    petale: new THREE.SphereGeometry(.06, 12, 8).scale(1, .25, .45).translate(.07, 0, 0),
    coeur: new THREE.SphereGeometry(.035, 12, 8),
};
function creerElement(type) {
    if (type === "fleur") {
        const g = new THREE.Group();
        for (let k = 0; k < 6; k++) { const p = new THREE.Mesh(GEOS.petale, MATS.petale); p.rotation.y = k * Math.PI / 3; g.add(p); }
        g.add(new THREE.Mesh(GEOS.coeur, MATS.coeur)); return g;
    }
    const m = { alveole: [GEOS.alveole, MATS.cire], alveoleClaire: [GEOS.alveole, MATS.cireClaire], goutte: [GEOS.goutte, MATS.miel], goutteAmbre: [GEOS.goutte, MATS.ambre],
        grain: [GEOS.grain, MATS.pollen], resine: [GEOS.resine, MATS.ambre], rameau: [GEOS.rameau, MATS.bois], feuille: [GEOS.feuille, MATS.feuille], perle: [GEOS.perle, MATS.perle] }[type];
    return new THREE.Mesh(m[0], m[1]);
}

/* ---------- produits ---------- */
const items = [];   // { pivot, prod, plan, menisque, hauteur, rayon, fill, fillCible, delai, echelle, spin }
const geoMenisque = new THREE.CircleGeometry(1, 48);
const matMenisque = new THREE.MeshBasicMaterial({ color: 0xFFC43D, transparent: true, opacity: .85, side: THREE.DoubleSide, depthWrite: false, blending: THREE.AdditiveBlending });
function preparerProduit(i, prod) {
    const box = new THREE.Box3().setFromObject(prod), taille = box.getSize(new THREE.Vector3());
    const ech = 1.25 / Math.max(taille.y, taille.x * 1.05, taille.z * 1.05, .01);
    prod.scale.setScalar(ech); prod.position.y = -(box.min.y + taille.y / 2) * ech;
    const plan = new THREE.Plane(new THREE.Vector3(0, -1, 0), -1e5);
    prod.traverse(o => {
        if (!o.material) return;
        o.material = Array.isArray(o.material) ? o.material.map(m => m.clone()) : o.material.clone();
        (Array.isArray(o.material) ? o.material : [o.material]).forEach(m => { m.clippingPlanes = [plan]; });
        o.userData.indice = i;
    });
    const pivot = new THREE.Group(); pivot.add(prod); pivot.visible = false; scene.add(pivot);
    const menisque = new THREE.Mesh(geoMenisque, matMenisque); menisque.rotation.x = -Math.PI / 2; menisque.visible = false; scene.add(menisque);
    return { pivot, prod, plan, menisque, hauteur: taille.y * ech, rayon: Math.max(taille.x, taille.z) / 2 * ech, fill: 0, fillCible: 0, delai: 0, echelle: .9, spin: Math.random() * 6, cible: new THREE.Vector3(), rotCible: 0 };
}
async function charger() {
    await chargerPolices();
    for (let i = 0; i < PRODUITS.length; i++) {
        const p = PRODUITS[i], logo = await chargerImage(p.logo_url);
        const data = { nom: p.nom, categorie_libelle: p.categorie_libelle, origine: p.origine, quantite: p.quantite, unite: p.unite, prix: p.prix, lot: p.lot, date_peremption: p.date_peremption };
        items.push(preparerProduit(i, construireProduit(p.config, data, logo)));
    }
}

/* ---------- caméra ---------- */
const BASE = () => camera.aspect < 1 ? { p: new THREE.Vector3(0, .5, 7.2), t: new THREE.Vector3(0, .15, 0), fov: 40 } : { p: new THREE.Vector3(0, .42, 5.3), t: new THREE.Vector3(0, .02, 0), fov: 38 };
const cam = { p: new THREE.Vector3(0, 2.5, 9), t: new THREE.Vector3(0, .6, 0), fov: 44 };
let tween = null;
const ease = k => k < .5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2;
function voler(vers, duree, arc = 0) { tween = { de: { p: cam.p.clone(), t: cam.t.clone(), fov: cam.fov }, vers, t0: performance.now(), d: duree, arc }; }
const parallaxe = new THREE.Vector2(), parallaxeCible = new THREE.Vector2();
HW.addEventListener("pointermove", e => { const r = HW.getBoundingClientRect(); parallaxeCible.set((e.clientX - r.left) / r.width - .5, (e.clientY - r.top) / r.height - .5); });

/* ---------- carrousel en éventail ---------- */
function slot(k) {
    const a = k * .34, R = 5.4;
    return { pos: new THREE.Vector3(Math.sin(a) * R, -Math.abs(k) * .04, (Math.cos(a) - 1) * R), rot: -a * .85, ech: Math.abs(k) < .5 ? 1.12 : .86 };
}
function produitActif() { return vis.length ? vis[Math.max(0, Math.min(actif, vis.length - 1))] : -1; }

/* ---------- éléments naturels en orbite ---------- */
let nature = null, natureSortante = null, natureCat = null;
function construireNature(cat) {
    if (nature) { natureSortante = nature; natureSortante.userData.t0 = performance.now(); }
    const g = new THREE.Group(); g.userData = { t0: performance.now(), elements: [] };
    (NATURE[cat] || NATURE.miel).forEach(([type, n]) => {
        for (let k = 0; k < n; k++) {
            const el = creerElement(type); const s = .8 + Math.random() * .6; el.scale.setScalar(s);
            el.userData = { r: .95 + Math.random() * .75, v: (.25 + Math.random() * .45) * (Math.random() < .5 ? 1 : -1), a: Math.random() * Math.PI * 2,
                y: (Math.random() - .5) * 1.4, incl: (Math.random() - .5) * .8, rx: Math.random() * 2, ry: Math.random() * 2, s, ph: Math.random() * 6 };
            g.add(el); g.userData.elements.push(el);
        }
    });
    scene.add(g); nature = g; natureCat = cat;
}

/* ---------- éclaboussures de miel ---------- */
const eclats = [];
function eclabousser(pos, rayon = .5, n = 16) {
    if (REDUIT) return;
    const anneau = new THREE.Mesh(new THREE.TorusGeometry(1, .025, 8, 64), new THREE.MeshBasicMaterial({ color: 0xFFC43D, transparent: true, opacity: .9, depthWrite: false, blending: THREE.AdditiveBlending }));
    anneau.rotation.x = Math.PI / 2; anneau.position.copy(pos); anneau.scale.setScalar(rayon * .6); scene.add(anneau);
    const gouttes = new THREE.InstancedMesh(GEOS.goutte, matMiel, n); const vit = [];
    for (let i = 0; i < n; i++) { const a = Math.random() * Math.PI * 2, v = 1.2 + Math.random() * 1.8; vit.push({ p: pos.clone(), v: new THREE.Vector3(Math.cos(a) * v * .8, 2 + Math.random() * 2.2, Math.sin(a) * v * .8), s: .25 + Math.random() * .4 }); }
    scene.add(gouttes); eclats.push({ anneau, gouttes, vit, t0: performance.now(), rayon });
}
const _m = new THREE.Matrix4(), _q = new THREE.Quaternion(), _s = new THREE.Vector3();
function majEclats(t, dt) {
    for (let j = eclats.length - 1; j >= 0; j--) {
        const e = eclats[j], age = (t - e.t0) / 1000;
        e.anneau.scale.setScalar(e.rayon * (.6 + age * 2.6)); e.anneau.material.opacity = Math.max(0, .9 - age * 1.1);
        e.vit.forEach((g, i) => { g.v.y -= 9 * dt; g.p.addScaledVector(g.v, dt); _s.setScalar(g.s * Math.max(0, 1 - age * .9)); _m.compose(g.p, _q, _s); e.gouttes.setMatrixAt(i, _m); });
        e.gouttes.instanceMatrix.needsUpdate = true;
        if (age > 1.2) { scene.remove(e.anneau, e.gouttes); e.anneau.geometry.dispose(); e.anneau.material.dispose(); e.gouttes.dispose(); eclats.splice(j, 1); }
    }
}

/* ---------- 2. le filet de miel qui devient pot ---------- */
const filet = new THREE.Mesh(new THREE.CylinderGeometry(1, 1, 1, 18, 24, true), matMiel); filet.visible = false; scene.add(filet);
const geoBulle = new THREE.SphereGeometry(1, 56, 36), baseBulle = geoBulle.attributes.position.array.slice();
const bulle = new THREE.Mesh(geoBulle, matMiel); bulle.visible = false; scene.add(bulle);
const gouttelettes = new THREE.InstancedMesh(GEOS.goutte, matMiel, 14); gouttelettes.visible = false; scene.add(gouttelettes);
const gData = Array.from({ length: 14 }, () => ({ ph: Math.random(), v: .8 + Math.random() * .6, x: (Math.random() - .5) * .06 }));
function lancerIntro() {
    const idx = produitActif(); if (idx < 0) { $("#hw-skip").hidden = true; return demarrerCarrousel(true); }
    const it = items[idx];
    intro = { t0: performance.now(), idx, haut: 4.2, bas: -it.hauteur / 2 * 1.12, r: it.rayon };
    filet.visible = bulle.visible = gouttelettes.visible = true;
    vis.forEach(i => { items[i].fill = items[i].fillCible = 0; items[i].pivot.visible = false; });
    placerCarrousel(true);
}
function majIntro(t) {
    const it = items[intro.idx], e = (t - intro.t0) / 1000;
    const bas = intro.bas, haut = intro.haut;
    // le filet descend (0 → 1 s) puis se retire vers le bas (2.6 → 3.6 s)
    const fin = Math.min(1, e / 1.0), retrait = THREE.MathUtils.clamp((e - 2.6) / 1.0, 0, 1);
    const yBas = THREE.MathUtils.lerp(haut, bas, ease(fin)), yHaut = THREE.MathUtils.lerp(haut + .4, bas, ease(retrait));
    const L = Math.max(.001, yHaut - yBas), ray = .045 * (1 - retrait * .7) * (1 + Math.sin(e * 18) * .08);
    filet.visible = L > .01; filet.position.set(0, (yHaut + yBas) / 2, 0); filet.scale.set(ray, L, ray);
    // gouttelettes qui glissent le long du filet
    gData.forEach((g, i) => { const k = (g.ph + e * g.v) % 1, y = THREE.MathUtils.lerp(yHaut, yBas, k); _s.setScalar(L > .05 ? .22 : 0); _m.compose(new THREE.Vector3(g.x, y, 0), _q, _s); gouttelettes.setMatrixAt(i, _m); });
    gouttelettes.instanceMatrix.needsUpdate = true; gouttelettes.visible = L > .05;
    // la goutte grossit (0.7 → 2.4 s) puis est absorbée par le pot (2.2 → 3.4 s)
    const gr = THREE.MathUtils.clamp((e - .7) / 1.7, 0, 1), abs = THREE.MathUtils.clamp((e - 2.2) / 1.2, 0, 1);
    const R = intro.r * 1.05 * ease(gr) * (1 - ease(abs) * .95);
    bulle.visible = R > .005;
    if (bulle.visible) {
        const p = geoBulle.attributes.position.array;
        for (let i = 0; i < p.length; i += 3) {
            const x = baseBulle[i], y = baseBulle[i + 1], z = baseBulle[i + 2];
            const d = 1 + .07 * Math.sin(x * 5 + e * 6) * Math.cos(z * 4 + e * 5) + .05 * Math.sin(y * 7 - e * 8);
            p[i] = x * d; p[i + 1] = y * d * (y < 0 ? .82 : 1.05); p[i + 2] = z * d;
        }
        geoBulle.attributes.position.needsUpdate = true; geoBulle.computeVertexNormals();
        bulle.scale.setScalar(R); bulle.position.set(0, bas + R * .85, 0);
    }
    // le pot se remplit de bas en haut à l'endroit de la goutte
    if (e > 2.0 && it.fillCible === 0) { it.pivot.visible = true; it.fillCible = 1; it.vitesse = .55; }
    if (e > 2.9 && !intro.suite) { intro.suite = true; demarrerCarrousel(false); }
    if (e > 3.8) { filet.visible = bulle.visible = gouttelettes.visible = false; intro = null; $("#hw-skip").hidden = true; }
}

/* ---------- 3. carrousel et transitions liquides ---------- */
function placerCarrousel(immediat) {
    vis.forEach((idx, k) => {
        const it = items[idx], s = slot(k - posCarrousel);
        it.cible.copy(s.pos); it.rotCible = s.rot;
        if (immediat) { it.pivot.position.copy(s.pos); it.pivot.rotation.y = s.rot; }
    });
}
function demarrerCarrousel(tous) {
    const t = performance.now();
    vis.forEach((idx, k) => {
        const it = items[idx];
        if (!tous && idx === produitActif()) return;
        it.pivot.visible = true; it.fill = 0; it.fillCible = 0; it.vitesse = 1.1;
        it.delai = t + (tous ? 0 : 0) + Math.abs(k - actif) * 170;
    });
    pret = true; majInterface(true);
}
function appliquerVisibles(nouveaux) {
    const t = performance.now();
    vis.forEach(i => { if (!nouveaux.includes(i)) { items[i].fillCible = 0; items[i].vitesse = 1.8; } });
    vis = nouveaux; actif = 0; posCarrousel = 0;
    placerCarrousel(true);
    vis.forEach((i, k) => { const it = items[i]; it.pivot.visible = true; it.fill = 0; it.fillCible = 0; it.vitesse = 1.1; it.delai = t + 250 + k * 150; });
    majInterface(true);
}
function changerActif(n, silencieux) {
    if (!vis.length) return;
    const avant = actif;
    actif = (n + vis.length) % vis.length; dernierGeste = performance.now();
    if (actif !== avant && !detail) son("defilement");
    majInterface(false);
    if (!silencieux && detail) ouvrirDetail(produitActif(), true);
}

/* ---------- 5. univers / décor ---------- */
function appliquerUnivers(u) {
    if (u === uCible) return;
    uCible = u; const U = UNIVERS[u] || UNIVERS[""];
    HW.dataset.univers = u; HW.classList.toggle("is-clair", U.clair);
    HW.style.setProperty("--hw-1", U.haut); HW.style.setProperty("--hw-2", U.bas);
    const bloc = $("#hw-univers");
    $("#hw-u-kicker").textContent = U.kicker; $("#hw-u-nom").textContent = U.nom; $("#hw-u-texte").textContent = U.texte;
    bloc.classList.remove("is-changing"); void bloc.offsetWidth; bloc.classList.add("is-changing");
}

/* ---------- interface ---------- */
function majInterface(reconstruire) {
    const idx = produitActif();
    $("#gx-count").textContent = vis.length;
    $("#ga-empty").hidden = vis.length > 0 || !pret && PRODUITS.length > 0;
    if (!vis.length && PRODUITS.length) { $("#ga-empty-title").textContent = "Aucun produit ne correspond"; $("#ga-empty-text").textContent = "Modifiez la recherche ou choisissez un autre univers."; }
    const tk = $("#hw-ticker");
    if (reconstruire) {
        tk.replaceChildren(...vis.map((i, k) => { const b = document.createElement("button"); b.type = "button"; b.textContent = PRODUITS[i].nom; b.addEventListener("click", () => changerActif(k)); return b; }));
        const liste = $("#ga-list"); liste.replaceChildren(...vis.map((i, k) => { const li = document.createElement("li"), b = document.createElement("button"); b.type = "button"; b.textContent = "Découvrir " + PRODUITS[i].nom; b.addEventListener("click", () => { changerActif(k, true); ouvrirDetail(i); }); li.append(b); return li; }));
    }
    [...tk.children].forEach((b, k) => b.classList.toggle("is-active", k === actif));
    const ab = tk.children[actif]; if (ab) tk.scrollTo({ left: ab.offsetLeft - tk.clientWidth / 2 + ab.clientWidth / 2, behavior: REDUIT ? "auto" : "smooth" });
    const f = $("#hw-focus");
    if (idx >= 0 && pret) {
        const p = PRODUITS[idx];
        $("#hw-f-cat").textContent = p.categorie_libelle; $("#hw-f-nom").textContent = p.nom; $("#hw-f-prix").textContent = p.prix + " TND";
        f.hidden = false; f.classList.remove("is-in"); void f.offsetWidth; f.classList.add("is-in");
    } else f.hidden = true;
    $("#hw-prev").hidden = $("#hw-next").hidden = vis.length < 2;
    if (idx >= 0 && natureCat !== PRODUITS[idx].categorie) construireNature(PRODUITS[idx].categorie);
    if (idx < 0 && nature) { natureSortante = nature; natureSortante.userData.t0 = performance.now(); nature = null; natureCat = null; }
    appliquerUnivers(filtreCat || (idx >= 0 ? PRODUITS[idx].categorie : ""));
}
$("#hw-prev").addEventListener("click", () => changerActif(actif - 1));
$("#hw-next").addEventListener("click", () => changerActif(actif + 1));
$("#hw-f-open").addEventListener("click", () => ouvrirDetail(produitActif()));

/* ---------- 6. zoom cinématographique ---------- */
let ruban = null;
function creerRuban(centre) {
    const pts = [[-4.8, -1.9, -1.6], [-2.6, -.3, -1.2], [-1.1, 1.0, -1.0], [.2, .1, -1.25], [1.2, -1.1, -.9], [2.6, -.3, -1.3], [3.6, 1.1, -1.5], [5.2, 1.7, -2]].map(p => new THREE.Vector3(...p));
    const geo = new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts), 360, .12, 14, false);
    const m = new THREE.Mesh(geo, matMiel), g = new THREE.Group(); g.add(m); g.scale.set(1, 1, .45); g.position.copy(centre);
    geo.setDrawRange(0, 0); scene.add(g);
    return { g, geo, total: geo.index.count, t0: performance.now(), sens: 1 };
}
function ouvrirDetail(idx, enchaine) {
    if (idx < 0 || !pret) return;
    const k = vis.indexOf(idx); if (k < 0) return;
    if (!enchaine) actif = k;
    son("whoosh");
    const it = items[idx];
    detail = { idx, rot: { x: 0, y: it.pivot.rotation.y, vx: 0, vy: 0 }, t0: performance.now() };
    vis.forEach(i => { if (i !== idx) { items[i].fillCible = 0; items[i].vitesse = 1.6; } });
    it.fillCible = 1;
    HW.classList.add("is-detail", "is-cinema"); setTimeout(() => HW.classList.remove("is-cinema"), REDUIT ? 0 : 2300);
    const P = slot(0).pos, m = camera.aspect < 1;
    voler(m ? { p: P.clone().add(new THREE.Vector3(0, .25, 6.4)), t: P.clone().add(new THREE.Vector3(0, -.75, 0)), fov: 34 }
            : { p: P.clone().add(new THREE.Vector3(1.0, .35, 5.0)), t: P.clone().add(new THREE.Vector3(.95, .36, 0)), fov: 30 }, REDUIT ? 10 : 2100, enchaine ? 0 : -1.4);
    if (ruban) { disposeObject(ruban.g); ruban = null; }
    if (!REDUIT) ruban = creerRuban(P);
    afficherFiche(idx); majInterface(false);
    const nom = PRODUITS[idx].nom.split(/\s+/);
    $("#hw-h-cat").textContent = PRODUITS[idx].categorie_libelle;
    $("#hw-h-nom").replaceChildren(...nom.flatMap((w, j) => { const i = document.createElement("i"); i.textContent = w; i.style.setProperty("--k", j); return j < nom.length - 1 ? [i, document.createTextNode(" ")] : [i]; }));
    autoActif && (dernierGeste = performance.now());
}
function fermerDetail() {
    if (!detail) return;
    const idx = detail.idx; detail = null;
    son("retour");
    $("#gx-card").hidden = true; HW.classList.remove("is-detail", "is-cinema");
    vis.forEach((i, k) => { if (i !== idx) { const it = items[i]; it.fillCible = 1; it.vitesse = 1.1; it.delai = performance.now() + 300 + Math.abs(k - actif) * 120; } });
    if (ruban) { ruban.sens = -1; ruban.t0 = performance.now(); }
    voler(BASE(), REDUIT ? 10 : 1500);
    dernierGeste = performance.now(); majInterface(false);
}
function afficherFiche(i) {
    const p = PRODUITS[i], carte = $("#gx-card");
    $("#gp-cat").textContent = p.categorie_libelle; $("#gp-nom").textContent = p.nom;
    $("#gp-origine").textContent = p.origine ? "Origine florale : " + p.origine : "";
    $("#gp-prix").textContent = p.prix + " TND"; $("#gp-qte").textContent = p.quantite + " " + p.unite;
    $("#gp-desc").textContent = p.description || p.description_sensorielle || "";
    const faits = [["Lot", p.lot], ["Récolte", p.date_recolte], ["Conditionnement", p.date_conditionnement], ["À consommer avant", p.date_peremption],
        ["Conservation", p.duree_conservation], ["Conditions", p.conservation]].filter(([, v]) => v);
    const dl = $("#gp-facts"); dl.replaceChildren();
    faits.forEach(([k, v]) => { const dt = document.createElement("dt"), dd = document.createElement("dd"); dt.textContent = k; dd.textContent = v; dl.append(dt, dd); });
    dl.hidden = !faits.length;
    $("#gp-fiche").href = p.urls.fiche; $("#gp-print").href = p.urls.fiche + "?print=1"; $("#gp-studio").href = p.urls.studio;
    $("#gp-select").checked = selection.has(p.id);
    [...carte.children].forEach((c, k) => c.style.setProperty("--k", k));
    carte.hidden = true;
    setTimeout(() => { if (!detail || detail.idx !== i) return; carte.hidden = false; carte.classList.remove("is-revealing"); void carte.offsetWidth; carte.classList.add("is-revealing"); son("revelation"); }, REDUIT ? 0 : 1250);
}
$("#gp-select").addEventListener("change", e => { if (!detail) return; const id = PRODUITS[detail.idx].id; e.target.checked ? selection.add(id) : selection.delete(id); majExport(); });
$("#ga-close").addEventListener("click", fermerDetail);
$("#gp-prev").addEventListener("click", () => changerActif(actif - 1));
$("#gp-next").addEventListener("click", () => changerActif(actif + 1));

/* ---------- filtres (changement d'univers avec vague de miel) ---------- */
document.querySelectorAll(".gx-chip[data-cat]").forEach(b => b.addEventListener("click", () => {
    if (b.classList.contains("is-active") || !pret) return;
    document.querySelectorAll(".gx-chip[data-cat]").forEach(x => x.classList.toggle("is-active", x === b));
    if (detail) fermerDetail();
    filtreCat = b.dataset.cat;
    vaguePleine(filtreCat || "", () => { appliquerVisibles(visiblesFiltre()); majExport(); });
}));
let minuterie;
$("#ga-q").addEventListener("input", e => { clearTimeout(minuterie); minuterie = setTimeout(() => { if (!pret) return; if (detail) fermerDetail(); recherche = e.target.value.trim(); appliquerVisibles(visiblesFiltre()); majExport(); }, 300); });

/* ---------- défilement automatique, clavier, plein écran ---------- */
let autoActif = !REDUIT, dernierGeste = performance.now();   // défilement automatique (s'interrompt dès que l'utilisateur agit)
document.addEventListener("keydown", e => {
    if (e.target.matches("input, textarea") || !pret) return;
    if (e.key === "ArrowRight") changerActif(actif + 1);
    if (e.key === "ArrowLeft") changerActif(actif - 1);
    if (e.key === "Enter" && !detail && document.activeElement === document.body) ouvrirDetail(produitActif());
    if (e.key === "Escape" && detail) fermerDetail();
});
let verrouMolette = 0;
canvasEl.addEventListener("wheel", e => {
    if (!pret || detail) return; e.preventDefault();
    const t = performance.now(); if (t < verrouMolette) return;
    const d = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY; if (Math.abs(d) < 4) return;
    verrouMolette = t + 420; changerActif(actif + (d > 0 ? 1 : -1));
}, { passive: false });

/* ---------- pointeur : survol, clic, glisser (carrousel / rotation 360°) ---------- */
const ray = new THREE.Raycaster(), souris = new THREE.Vector2();
let appui = null, survole = -1;
function indiceSous(e) {
    const r = canvasEl.getBoundingClientRect();
    souris.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
    ray.setFromCamera(souris, camera);
    const cibles = vis.map(i => items[i]).filter(it => it.pivot.visible && it.fill > .3).map(it => it.pivot);
    const hit = ray.intersectObjects(cibles, true)[0];
    return hit && hit.object.userData.indice !== undefined ? hit.object.userData.indice : -1;
}
canvasEl.addEventListener("pointerdown", e => { appui = { x: e.clientX, y: e.clientY, lx: e.clientX, ly: e.clientY, depart: posCarrousel }; canvasEl.setPointerCapture(e.pointerId); dernierGeste = performance.now(); });
canvasEl.addEventListener("pointermove", e => {
    if (appui && detail) {
        detail.rot.vy = (e.clientX - appui.lx) * .012; detail.rot.vx = (e.clientY - appui.ly) * .008;
        detail.rot.y += detail.rot.vy; detail.rot.x = THREE.MathUtils.clamp(detail.rot.x + detail.rot.vx, -.6, .6);
        detail.cran = (detail.cran || 0) + Math.abs(detail.rot.vy) + Math.abs(detail.rot.vx);   // cliquet sonore tous les ~20°
        if (detail.cran > .35) { detail.cran = 0; son("rotation"); }
        appui.lx = e.clientX; appui.ly = e.clientY; return;
    }
    if (appui && pret && vis.length > 1 && Math.abs(e.clientX - appui.x) > 6) {
        appui.glisse = true;
        const p = THREE.MathUtils.clamp(appui.depart - (e.clientX - appui.x) / 260, 0, vis.length - 1);
        posCarrousel = p; const n = Math.round(p); if (n !== actif) { actif = n; son("defilement"); majInterface(false); }
        return;
    }
    if (detail || !pret) return;
    survole = indiceSous(e); HW.classList.toggle("is-hover", survole >= 0);
});
canvasEl.addEventListener("pointerup", e => {
    const a = appui; appui = null; if (!a || a.glisse || detail || !pret) return;
    if (Math.hypot(e.clientX - a.x, e.clientY - a.y) > 6) return;
    const i = indiceSous(e); if (i < 0) return;
    if (i === produitActif()) ouvrirDetail(i); else changerActif(vis.indexOf(i));
});

/* ---------- rejouer l'entrée ---------- */
function entree() {
    const c = $("#hw-curtain");
    c.classList.remove("is-melting", "is-gone"); void c.offsetWidth;
    if (detail) fermerDetail();
    cam.p.set(0, 2.4, 9); cam.t.set(0, .7, 0); cam.fov = 44; voler(BASE(), REDUIT ? 10 : 4200);
    setTimeout(() => {
        c.classList.add("is-melting");
        if (!son("ouverture")) ambianceEnAttente = performance.now() + 9000;
        setTimeout(() => c.classList.add("is-gone"), REDUIT ? 0 : 1700);
        setTimeout(() => (REDUIT ? demarrerCarrousel(true) : lancerIntro()), REDUIT ? 0 : 650);
        if (REDUIT) $("#hw-skip").hidden = true;
    }, REDUIT ? 0 : 700);
}
$("#hw-skip").addEventListener("click", () => {
    const c = $("#hw-curtain"); c.classList.add("is-gone"); intro = null; $("#hw-skip").hidden = true;
    filet.visible = bulle.visible = gouttelettes.visible = false;
    vis.forEach(i => { items[i].pivot.visible = true; items[i].fill = 1; items[i].fillCible = 1; });
    pret = true; tween = null; Object.assign(cam, BASE()); majInterface(true);
});

/* ---------- boucle ---------- */
let enPause = false, tPrec = performance.now();
const amortir = (k, dt) => 1 - Math.exp(-k * dt);
const cU = { h: new THREE.Color(), b: new THREE.Color(), l: new THREE.Color() };
const _v = new THREE.Vector3();
function boucle(t) {
    if (enPause) return;
    const dt = Math.min(.1, (t - tPrec) / 1000); tPrec = t; const s = t / 1000;

    // décor : interpolation douce vers l'univers courant (plus clair en mode détail)
    const U = UNIVERS[uCible] || UNIVERS[""], clair = detail ? .45 : 0;
    cU.h.set(U.haut).lerp(new THREE.Color("#FFF6E2"), clair); cU.b.set(U.bas).lerp(new THREE.Color("#E9D2A2"), clair); cU.l.set(U.lueur);
    const ku = amortir(2.2, dt);
    fondU.uHaut.value.lerp(cU.h, ku); fondU.uBas.value.lerp(cU.b, ku); fondU.uLueur.value.lerp(cU.l, ku); fondU.uTemps.value = s;

    // caméra
    if (tween) {
        const k = Math.min(1, (t - tween.t0) / tween.d), e = ease(k);
        cam.p.lerpVectors(tween.de.p, tween.vers.p, e); cam.t.lerpVectors(tween.de.t, tween.vers.t, e); cam.fov = THREE.MathUtils.lerp(tween.de.fov, tween.vers.fov, e);
        if (tween.arc) cam.p.x += Math.sin(k * Math.PI) * tween.arc;
        if (k >= 1) tween = null;
    }
    parallaxe.lerp(parallaxeCible, amortir(3, dt));
    const par = detail ? .12 : .35;
    camera.position.set(cam.p.x + parallaxe.x * par, cam.p.y - parallaxe.y * par * .6, cam.p.z);
    camera.lookAt(cam.t); if (Math.abs(camera.fov - cam.fov) > .01) { camera.fov = cam.fov; camera.updateProjectionMatrix(); }

    if (intro) majIntro(t);

    // défilement automatique
    if (autoActif && pret && !detail && !intro && !appui && vis.length > 1 && t - dernierGeste > 5200) changerActif(actif + 1);
    if (!appui) posCarrousel = THREE.MathUtils.lerp(posCarrousel, actif, amortir(4.5, dt));
    if (pret || intro) placerCarrousel(false);

    // produits : position, rotation lente, remplissage liquide
    items.forEach((it, i) => {
        const estVis = vis.includes(i), k = vis.indexOf(i), proche = estVis && Math.abs(k - posCarrousel) < 3.6;
        if (estVis) {
            it.pivot.position.lerp(it.cible, amortir(6, dt));
            const ech = slot(k - posCarrousel).ech * (i === survole && !detail ? 1.05 : 1);
            it.echelle = THREE.MathUtils.lerp(it.echelle, ech, amortir(6, dt)); it.pivot.scale.setScalar(it.echelle);
            if (detail && detail.idx === i) {
                if (!appui) { detail.rot.y += dt * .35 + detail.rot.vy * .9; detail.rot.vy *= .9; detail.rot.x *= .95; }
                it.pivot.rotation.set(detail.rot.x, detail.rot.y, 0);
                it.pivot.position.y = it.cible.y + Math.sin(s * 1.4) * .04;
            } else {
                const devant = Math.abs(k - posCarrousel) < .5;
                it.spin += dt * (devant ? .5 : .18);
                it.pivot.rotation.set(0, devant ? it.spin : it.rotCible + Math.sin(it.spin) * .35, 0);
                it.pivot.position.y = it.cible.y + Math.sin(s * 1.1 + i) * .05;
            }
        }
        if (it.fillCible > 0 && !proche && !(detail && detail.idx === i)) it.fill = it.fillCible = estVis ? 1 : 0;   // hors champ : pas d'animation
        const enAttente = t < it.delai;
        if (!enAttente && it.delai && it.fillCible === 0 && estVis && !detail && pret) { it.fillCible = 1; eclabousser(_v.copy(it.pivot.position).setY(it.pivot.position.y - it.hauteur / 2 * it.echelle), it.rayon * it.echelle); it.delai = 0; }
        if (!enAttente) {
            const v = (it.vitesse || 1) * dt;
            it.fill = it.fillCible > it.fill ? Math.min(it.fillCible, it.fill + v) : Math.max(it.fillCible, it.fill - v);
        }
        const h = it.hauteur * it.echelle, bas = it.pivot.position.y - h / 2;
        const remplissage = ease(it.fill), enMouvement = it.fill > 0 && it.fill < 1;
        if (it.fill <= 0) { it.plan.constant = -1e5; if (!estVis || it.fillCible === 0) it.pivot.visible = estVis && (enAttente || it.fillCible > 0); }
        else { it.pivot.visible = true; it.plan.constant = it.fill >= 1 ? 1e5 : bas + remplissage * h * 1.04; }
        it.menisque.visible = enMouvement && it.pivot.visible && !(detail && detail.idx === i && it.fill >= 1);
        if (it.menisque.visible) { it.menisque.position.set(it.pivot.position.x, it.plan.constant, it.pivot.position.z); it.menisque.scale.setScalar(it.rayon * it.echelle * (.92 + Math.sin(s * 9) * .03)); }
    });

    // éléments naturels autour du produit actif
    const cible = produitActif() >= 0 ? items[produitActif()] : null;
    [nature, natureSortante].forEach(g => {
        if (!g) return;
        const age = (t - g.userData.t0) / 1000, sortante = g === natureSortante;
        const apparition = sortante ? Math.max(0, 1 - age * 2) : Math.min(1, age * 1.4);
        if (sortante && apparition <= 0) { scene.remove(g); natureSortante = null; return; }   // géométries partagées : rien à libérer
        const centre = cible && !sortante ? cible.pivot.position : g.position;
        if (!sortante) g.position.lerp(centre, amortir(5, dt));
        const ampl = detail ? 1.25 : 1;
        g.userData.elements.forEach(el => {
            const d = el.userData, a = d.a + s * d.v, r = d.r * ampl * (sortante ? 1 + (1 - apparition) : .4 + .6 * ease(apparition));
            el.position.set(Math.cos(a) * r, d.y * ampl + Math.sin(a) * d.incl * .5 + Math.sin(s * 1.3 + d.ph) * .08, Math.sin(a) * r);
            el.rotation.set(s * d.rx, s * d.ry, 0); el.scale.setScalar(d.s * apparition);
        });
    });

    // ruban de miel (zoom cinématographique)
    if (ruban) {
        const k = Math.min(1, (t - ruban.t0) / (ruban.sens > 0 ? 1600 : 700)), e = ease(k);
        const n = Math.floor(ruban.total * (ruban.sens > 0 ? e : 1 - e) / 3) * 3;
        ruban.geo.setDrawRange(0, n); ruban.g.rotation.y = Math.sin(s * .4) * .08;
        if (ruban.sens < 0 && k >= 1) { disposeObject(ruban.g); ruban = null; }
    }
    majEclats(t, dt);

    renderer.render(scene, camera);
    requestAnimationFrame(boucle);
}
document.addEventListener("visibilitychange", () => { enPause = document.hidden; if (!enPause) { tPrec = performance.now(); requestAnimationFrame(boucle); } });
window.addEventListener("pagehide", () => {
    items.forEach(it => disposeObject(it.pivot));
    Object.values(GEOS).forEach(g => g.dispose()); Object.values(MATS).forEach(m => m.dispose());
    [geoMenisque, geoBulle, filet.geometry, fond.geometry].forEach(g => g.dispose()); fond.material.dispose(); matMenisque.dispose();
    stage.liberer();
});
new ResizeObserver(() => { stage.redimensionner(); if (!detail && !tween && pret) Object.assign(cam, BASE()); }).observe(canvasEl);

/* ---------- démarrage ---------- */
stage.redimensionner();
vis = visiblesFiltre();
appliquerUnivers("");
requestAnimationFrame(boucle);
charger().then(() => {
    $("#ga-loading").classList.add("is-done"); $("#hw-skip").hidden = false;
    placerCarrousel(true);
    if (!PRODUITS.length) { $("#hw-skip").hidden = true; $("#hw-curtain").classList.add("is-melting"); setTimeout(() => $("#hw-curtain").classList.add("is-gone"), 1700); pret = true; majInterface(true); return; }
    entree();
});
