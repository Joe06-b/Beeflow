/* ==========================================================================
   BeeFlow 3D — moteur partagé (Studio + Galerie)
   - construction procédurale des conditionnements (géométries Lathe / Extrude)
   - matériaux physiques (verre, PET, céramique, kraft, métal, bois, tissu)
   - étiquette dessinée sur canvas et APPLIQUÉE sur le contenant (texture enroulée)
   - scène studio : environnement PBR, éclairages, podium, ombres
   - libération systématique des ressources WebGL (dispose)
   ========================================================================== */
import * as THREE from "../vendor/three/three.bundle.min.js";

export { THREE };
export const OrbitControls = THREE.OrbitControls;

export function webglDisponible() {
    try {
        const c = document.createElement("canvas");
        return !!(window.WebGL2RenderingContext && c.getContext("webgl2")) || !!c.getContext("webgl");
    } catch (e) { return false; }
}

/* ---------- utilitaires ---------- */
const POLICES = {
    bricolage: '"Bricolage Grotesque", "Segoe UI", sans-serif',
    figtree: '"Figtree", "Segoe UI", sans-serif',
    serif: 'Georgia, "Times New Roman", serif',
    mono: 'ui-monospace, Menlo, Consolas, monospace',
    script: '"Segoe Script", "Brush Script MT", "Lucida Handwriting", cursive',
};
export async function chargerPolices() {
    if (!document.fonts) return;
    try {
        await Promise.all([
            document.fonts.load('700 40px "Bricolage Grotesque"'), document.fonts.load('600 40px "Figtree"'),
            document.fonts.load('400 40px "Figtree"'),
        ]);
    } catch (e) { /* polices facultatives */ }
}
const couleur = (hex, repli = "#ffffff") => new THREE.Color(/^#[0-9a-f]{6}$/i.test(hex || "") ? hex : repli);
function melange(hexA, hexB, t) { return "#" + couleur(hexA).lerp(couleur(hexB), t).getHexString(); }

export function disposeObject(obj) {
    if (!obj) return;
    obj.traverse(o => {
        if (o.geometry) o.geometry.dispose();
        const mats = Array.isArray(o.material) ? o.material : (o.material ? [o.material] : []);
        mats.forEach(m => {
            for (const k in m) { const v = m[k]; if (v && v.isTexture && !v.userData.partagee) v.dispose(); }
            m.dispose();
        });
    });
    if (obj.parent) obj.parent.remove(obj);
}

/* ---------- textures procédurales partagées (mises en cache) ---------- */
const cacheTextures = new Map();
function texturePartagee(cle, fabrique) {
    if (!cacheTextures.has(cle)) {
        const t = fabrique();
        t.userData.partagee = true;
        cacheTextures.set(cle, t);
    }
    return cacheTextures.get(cle);
}
function canvas(w, h) { const c = document.createElement("canvas"); c.width = w; c.height = h; return c; }

function textureStries(n = 90) {
    return texturePartagee("stries" + n, () => {
        const c = canvas(512, 8), g = c.getContext("2d");
        for (let i = 0; i < 512; i++) { const v = 128 + 90 * Math.sin(i / 512 * Math.PI * 2 * n); g.fillStyle = `rgb(${v},${v},${v})`; g.fillRect(i, 0, 1, 8); }
        const t = new THREE.CanvasTexture(c); t.wrapS = THREE.RepeatWrapping; return t;
    });
}
function textureBois() {
    return texturePartagee("bois", () => {
        const c = canvas(512, 256), g = c.getContext("2d");
        g.fillStyle = "#8a5a2b"; g.fillRect(0, 0, 512, 256);
        for (let i = 0; i < 140; i++) {
            const y = Math.random() * 256, a = .05 + Math.random() * .12;
            g.strokeStyle = `rgba(${Math.random() < .5 ? "40,20,5" : "230,180,120"},${a})`;
            g.lineWidth = .5 + Math.random() * 2.2; g.beginPath(); g.moveTo(0, y);
            for (let x = 0; x <= 512; x += 32) g.lineTo(x, y + Math.sin(x / 60 + i) * 3);
            g.stroke();
        }
        const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.wrapS = t.wrapT = THREE.RepeatWrapping; return t;
    });
}
function textureVichy(hex) {
    return texturePartagee("vichy" + hex, () => {
        const c = canvas(256, 256), g = c.getContext("2d"), n = 16, s = 256 / n;
        g.fillStyle = "#f6f3ee"; g.fillRect(0, 0, 256, 256);
        g.fillStyle = hex; g.globalAlpha = .5;
        for (let i = 0; i < n; i += 2) { g.fillRect(i * s, 0, s, 256); g.fillRect(0, i * s, 256, s); }
        g.globalAlpha = .55;
        for (let i = 0; i < n; i += 2) for (let j = 0; j < n; j += 2) g.fillRect(i * s, j * s, s, s);
        const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.wrapS = t.wrapT = THREE.RepeatWrapping; t.repeat.set(3, 3); return t;
    });
}
function textureAlveoles() {
    return texturePartagee("alveoles", () => {
        const c = canvas(256, 256), g = c.getContext("2d");
        g.fillStyle = "#808080"; g.fillRect(0, 0, 256, 256);
        const r = 18, w = Math.sqrt(3) * r;
        g.strokeStyle = "#ffffff"; g.lineWidth = 3;
        for (let y = -r, row = 0; y < 256 + r; y += 1.5 * r, row++) {
            for (let x = (row % 2) * w / 2 - w; x < 256 + w; x += w) {
                g.beginPath();
                for (let k = 0; k < 6; k++) { const a = Math.PI / 3 * k + Math.PI / 6; g.lineTo(x + r * Math.cos(a), y + r * Math.sin(a)); }
                g.closePath(); g.stroke();
            }
        }
        const t = new THREE.CanvasTexture(c); t.wrapS = t.wrapT = THREE.RepeatWrapping; return t;
    });
}

/* ---------- profils des contenants ---------- */
// Retourne { profil:[Vector2], H, R, Rcol, segments, droitBas, droitHaut } en unités monde.
function profilContenant(type, hauteur, largeur) {
    let R = 0.52 * largeur, H = 1.35 * hauteur, Rcol = R * 0.8, seg = 96;
    const p = [];
    const coin = (cx, cy, r, a0, a1, n = 8) => { for (let i = 0; i <= n; i++) { const a = a0 + (a1 - a0) * i / n; p.push(new THREE.Vector2(cx + r * Math.cos(a), cy + r * Math.sin(a))); } };
    switch (type) {
        case "pot_hexagonal": seg = 6; R *= 1.05; Rcol = R * .74; break;
        case "bocal_haut": H *= 1.35; R *= .82; Rcol = R * .86; break;
        case "pot_trapu": H *= .72; R *= 1.18; Rcol = R * .84; break;
        case "flacon": H *= 1.05; R *= .5; Rcol = R * .42; break;
        case "pot_droit": case "pot_opaque": Rcol = R * .88; break;
        default: break;
    }
    const corps = type === "flacon" ? H * .66 : H * .86;  // hauteur de la partie droite + épaule
    p.push(new THREE.Vector2(0, 0));
    coin(R - .05, .05, .05, -Math.PI / 2, 0, 6);
    let droitHaut;
    if (type === "pot_classique") {
        droitHaut = corps * .86;
        p.push(new THREE.Vector2(R, droitHaut));
        coin(Rcol + (R - Rcol) * .0, droitHaut, R - Rcol, 0, Math.PI / 2, 10);
    } else if (type === "flacon") {
        droitHaut = corps;
        p.push(new THREE.Vector2(R, droitHaut));
        for (let i = 1; i <= 12; i++) { const t = i / 12; p.push(new THREE.Vector2(R + (Rcol - R) * (1 - Math.cos(t * Math.PI / 2)), droitHaut + (H * .2) * Math.sin(t * Math.PI / 2))); }
    } else {
        droitHaut = corps * .93;
        p.push(new THREE.Vector2(R, droitHaut));
        coin(Rcol + (R - Rcol) - .06, droitHaut, .06, 0, Math.PI / 2, 6);
        p.push(new THREE.Vector2(Rcol, droitHaut + .06));
    }
    const yCol = p[p.length - 1].y;
    p.push(new THREE.Vector2(Rcol, H));          // col (sous le couvercle)
    p.push(new THREE.Vector2(Rcol * .9, H));     // lèvre intérieure
    return { profil: p, H, R, Rcol, segments: seg, droitBas: .06, droitHaut, yCol };
}

/* ---------- étiquette (canvas 2D) ---------- */
function abeille(g, x, y, s, c) {   // pictogramme d'abeille original, stylisé
    g.save(); g.translate(x, y); g.scale(s, s); g.strokeStyle = c; g.fillStyle = c; g.lineWidth = 2.2;
    g.beginPath(); g.ellipse(0, 0, 14, 9, 0, 0, Math.PI * 2); g.stroke();
    for (const dx of [-4, 3]) { g.beginPath(); g.moveTo(dx, -8.5); g.lineTo(dx, 8.5); g.stroke(); }
    g.beginPath(); g.ellipse(-3, -15, 8, 6, -.5, 0, Math.PI * 2); g.stroke();
    g.beginPath(); g.ellipse(5, -14, 7, 5, .5, 0, Math.PI * 2); g.stroke();
    g.beginPath(); g.arc(17, 0, 4, 0, Math.PI * 2); g.fill();
    g.restore();
}
function hexagone(g, x, y, r) { g.beginPath(); for (let k = 0; k < 6; k++) { const a = Math.PI / 3 * k - Math.PI / 2; g.lineTo(x + r * Math.cos(a), y + r * Math.sin(a)); } g.closePath(); }
function texteAjuste(g, texte, x, y, maxW, taille, famille, poids = 700) {
    let t = taille; g.font = `${poids} ${t}px ${famille}`;
    while (g.measureText(texte).width > maxW && t > 8) { t -= 2; g.font = `${poids} ${t}px ${famille}`; }
    g.fillText(texte, x, y); return t;
}
function dorure(g, x0, y0, x1) { const gr = g.createLinearGradient(x0, y0, x1, y0); gr.addColorStop(0, "#9b7424"); gr.addColorStop(.35, "#f8de8a"); gr.addColorStop(.6, "#c9973a"); gr.addColorStop(1, "#fff1b8"); return gr; }

export function dessinerEtiquette(cfg, data, logo, largeurPx, hauteurPx) {
    const c = canvas(largeurPx, hauteurPx), g = c.getContext("2d");
    const e = cfg.etiquette, col = cfg.couleurs, f = POLICES[e.police] || POLICES.bricolage, k = e.taille_texte;
    const W = largeurPx, H = hauteurPx, cx = W / 2, m = Math.round(H * .07);
    const fond = col.etiquette, texte = col.texte, accent = col.principale, decor = col.decor;

    // fond
    g.fillStyle = fond; g.fillRect(0, 0, W, H);
    if (e.style === "premium") {
        const gr = g.createLinearGradient(0, 0, 0, H); gr.addColorStop(0, melange(fond, "#ffffff", .06)); gr.addColorStop(1, melange(fond, "#000000", .25));
        g.fillStyle = gr; g.fillRect(0, 0, W, H);
    }
    if (e.style === "moderne") { g.fillStyle = accent; g.fillRect(0, 0, W * .1, H); g.fillRect(W * .9, 0, W * .1, H); }
    if (e.decoration === "alveoles") {
        g.save(); g.globalAlpha = .1; g.strokeStyle = decor; g.lineWidth = 2; const r = H * .07, w = Math.sqrt(3) * r;
        for (let y = 0, row = 0; y < H + r; y += 1.5 * r, row++) for (let x = (row % 2) * w / 2; x < W + w; x += w) { hexagone(g, x, y, r); g.stroke(); }
        g.restore();
    }
    // cadres
    if (e.style !== "minimal") {
        g.strokeStyle = e.decoration === "dorure" || e.style === "premium" ? dorure(g, 0, 0, W) : accent;
        g.lineWidth = Math.max(3, H * .012); g.strokeRect(m * .55, m * .55, W - m * 1.1, H - m * 1.1);
        if (e.style === "classique" || e.style === "vintage" || e.decoration === "dorure") { g.lineWidth = Math.max(1.5, H * .005); g.strokeRect(m * .85, m * .85, W - m * 1.7, H - m * 1.7); }
    }
    if (e.style === "premium") { g.fillStyle = decor; g.globalAlpha = .85; g.fillRect(cx - W * .12, H - m * 1.25, W * .24, Math.max(2, H * .006)); g.globalAlpha = 1; }

    g.textAlign = "center"; g.textBaseline = "middle"; g.fillStyle = texte;
    let y = H * .2;
    // emblème / logo
    if (e.afficher_logo) {
        const r = H * .085;
        if (logo && logo.complete && logo.naturalWidth) {
            const s = Math.min(r * 2.1 / logo.naturalWidth, r * 2.1 / logo.naturalHeight);
            g.drawImage(logo, cx - logo.naturalWidth * s / 2, y - logo.naturalHeight * s / 2, logo.naturalWidth * s, logo.naturalHeight * s);
        } else if (e.decoration === "abeille") {
            abeille(g, cx, y, r / 16, e.style === "premium" ? dorure(g, cx - r, 0, cx + r) : accent);
        } else {
            hexagone(g, cx, y, r); g.lineWidth = Math.max(2, r * .12);
            g.strokeStyle = e.style === "premium" ? dorure(g, cx - r, 0, cx + r) : accent; g.stroke();
            g.font = `800 ${r * 1.05}px ${POLICES.bricolage}`; g.fillStyle = g.strokeStyle; g.fillText("B", cx, y + r * .05); g.fillStyle = texte;
        }
        y += H * .15;
    } else { y += H * .03; }

    // ruban derrière le nom
    const nom = (e.nom || data.nom || "").trim() || "Produit BeeFlow";
    if (e.decoration === "rubans" || e.style === "vintage") {
        const rh = H * .16, rw = W * .5;
        g.fillStyle = accent; g.beginPath();
        g.moveTo(cx - rw / 2 - rh * .4, y - rh / 2); g.lineTo(cx + rw / 2 + rh * .4, y - rh / 2); g.lineTo(cx + rw / 2, y);
        g.lineTo(cx + rw / 2 + rh * .4, y + rh / 2); g.lineTo(cx - rw / 2 - rh * .4, y + rh / 2); g.lineTo(cx - rw / 2, y); g.closePath(); g.fill();
        g.fillStyle = texte === accent ? fond : (melange(accent, "#000", 0) === texte ? fond : texte);
    }
    if (e.style === "premium") g.fillStyle = dorure(g, cx - W * .25, 0, cx + W * .25);
    const tailleNom = e.style === "minimal" ? H * .1 : H * .14;
    texteAjuste(g, nom, cx, y, W * .62, tailleNom * k, e.style === "moderne" ? POLICES.figtree : f, 800);
    g.fillStyle = texte;
    y += H * .12 * Math.max(.85, k);

    const sous = (e.sous_titre || data.categorie_libelle || "").toUpperCase();
    if (sous) {
        g.save(); g.globalAlpha = .85; g.font = `600 ${H * .052 * k}px ${POLICES.figtree}`;
        if (g.letterSpacing !== undefined) g.letterSpacing = `${H * .012}px`;
        texteAjuste(g, sous, cx, y, W * .6, H * .052 * k, POLICES.figtree, 600); g.restore(); y += H * .085;
    }
    if (data.origine) { g.font = `italic 500 ${H * .058 * k}px ${f}`; texteAjuste(g, data.origine, cx, y, W * .6, H * .058 * k, f, 500); y += H * .09; }

    // ligne d'informations bas d'étiquette
    const infos = [];
    if (data.quantite) infos.push(`${data.quantite} ${data.unite || ""}`.trim());
    if (e.afficher_prix && data.prix) infos.push(`${data.prix} TND`);
    if (infos.length) { g.font = `700 ${H * .056 * k}px ${POLICES.figtree}`; texteAjuste(g, infos.join("  ·  "), cx, H * .8, W * .6, H * .056 * k, POLICES.figtree, 700); }
    const petits = [];
    if (e.afficher_lot && data.lot) petits.push(`LOT ${data.lot}`);
    if (e.afficher_dates && data.date_peremption) petits.push(`À consommer de préférence avant : ${data.date_peremption}`);
    if (petits.length) { g.globalAlpha = .75; texteAjuste(g, petits.join("   |   "), cx, H * .885, W * .64, H * .033, POLICES.mono, 500); g.globalAlpha = 1; }
    return c;
}

/* ---------- matériaux ---------- */
function materiauContenant(cfg) {
    const p = cfg.packaging, c = cfg.couleurs;
    if (p.type === "pot_opaque" || p.materiau === "ceramique" || p.verre === "opaque") {
        return new THREE.MeshPhysicalMaterial({ color: couleur(p.materiau === "ceramique" ? c.principale : melange(c.principale, "#ffffff", .75)), roughness: .32, clearcoat: .8, clearcoatRoughness: .2 });
    }
    // Verre physique transparent (réflexions PBR + vernis) : rendu stable sur tous les GPU,
    // le contenu reste visible à travers la paroi.
    const teinte = p.verre === "ambre" ? "#4A2A0C" : (p.verre === "givre" ? "#9AA6B4" : "#1E2833");  // teinte sombre : la paroi apporte surtout des reflets
    const opacite = THREE.MathUtils.clamp(1 - .86 * p.transparence + (p.verre === "givre" ? .18 : 0) + (p.verre === "ambre" ? .22 : 0), .1, 1);
    return new THREE.MeshPhysicalMaterial({
        color: couleur(teinte), metalness: 0, roughness: p.verre === "givre" ? .45 : (p.materiau === "pet" ? .1 : .03),
        transparent: true, opacity: opacite, depthWrite: false, ior: p.materiau === "pet" ? 1.45 : 1.5,
        clearcoat: 1, clearcoatRoughness: .04, envMapIntensity: 1.6, specularIntensity: 1, side: THREE.DoubleSide,
    });
}
function materiauContenu(cfg) {
    const contenu = cfg.packaging.contenu, base = couleur(cfg.couleurs.contenu);
    const glossy = { miel_liquide: [.18, .45], propolis: [.2, .5], miel_cremeux: [.55, .15], gelee_royale: [.45, .3], pollen: [.75, 0], cire: [.6, .1] }[contenu] || [.3, .4];
    const liquide = contenu === "miel_liquide" || contenu === "propolis";
    return new THREE.MeshPhysicalMaterial({
        color: liquide ? base.clone().multiplyScalar(.82) : base, roughness: glossy[0], clearcoat: glossy[1], clearcoatRoughness: .2,
        emissive: base.clone().multiplyScalar(contenu === "miel_liquide" ? .16 : .04), envMapIntensity: liquide ? .55 : .8,
        sheen: contenu === "gelee_royale" ? .6 : 0, sheenColor: couleur("#ffffff"),
    });
}

/* ---------- couvercles ---------- */
function construireCouvercle(cfg, R, y0, segments) {
    const g = new THREE.Group(), style = cfg.packaging.couvercle, hex = cfg.couleurs.couvercle;
    if (style === "aucun") return g;
    const r = R * 1.07;
    if (style === "compte_gouttes") {
        const bague = new THREE.Mesh(new THREE.CylinderGeometry(r, r, .16, 48), new THREE.MeshPhysicalMaterial({ color: couleur(hex), roughness: .35, metalness: .2, bumpMap: textureStries(60), bumpScale: .6 }));
        bague.position.y = y0 + .08;
        const poire = new THREE.Mesh(new THREE.CapsuleGeometry(r * .72, .22, 8, 24), new THREE.MeshPhysicalMaterial({ color: couleur(melange(hex, "#000000", .3)), roughness: .55, clearcoat: .3 }));
        poire.position.y = y0 + .16 + .28;
        g.add(bague, poire);
        return g;
    }
    const h = style === "tissu_vichy" ? .14 : .2;
    let mat;
    if (style === "bois") mat = new THREE.MeshStandardMaterial({ map: textureBois(), color: couleur(melange(hex, "#ffffff", .35)), roughness: .75 });
    else mat = new THREE.MeshPhysicalMaterial({ color: couleur(hex), metalness: style === "capsule_doree" ? 1 : .85, roughness: style === "capsule_doree" ? .22 : .3, clearcoat: .6, bumpMap: textureStries(style === "capsule_doree" ? 120 : 80), bumpScale: .9 });
    const cyl = new THREE.Mesh(new THREE.CylinderGeometry(r, r, h, segments === 6 ? 64 : segments, 1, false), mat);
    cyl.position.y = y0 + h / 2;
    const dessus = new THREE.Mesh(new THREE.CylinderGeometry(r * .96, r * .96, .01, 64), mat.clone());
    if (dessus.material.bumpMap) { dessus.material.bumpMap = null; dessus.material.roughness = .18; }
    dessus.position.y = y0 + h + .002;
    const jonc = new THREE.Mesh(new THREE.TorusGeometry(r * .985, .018, 12, 64), mat);
    jonc.rotation.x = Math.PI / 2; jonc.position.y = y0 + h;
    g.add(cyl, dessus, jonc);
    if (style === "capsule_doree") {
        const anneau = new THREE.Mesh(new THREE.TorusGeometry(r * .6, .012, 10, 64), mat);
        anneau.rotation.x = Math.PI / 2; anneau.position.y = y0 + h + .006; g.add(anneau);
    }
    if (style === "tissu_vichy") {
        // carré de tissu : disque + jupe ondulée générée procéduralement
        const tex = textureVichy(hex), seg = 96, rings = 12, pos = [], uv = [], idx = [];
        const rTop = r * 1.04, rBas = r * 1.38, chute = .32;
        for (let j = 0; j <= rings; j++) {
            const t = j / rings;
            for (let i = 0; i <= seg; i++) {
                const a = i / seg * Math.PI * 2, onde = Math.sin(a * 9) * .045 * t * t + Math.sin(a * 4 + 1) * .02 * t;
                const rr = rTop + (rBas - rTop) * Math.sin(t * Math.PI / 2) + onde;
                const yy = y0 + h + .02 - chute * t * t - Math.abs(Math.sin(a * 9)) * .04 * t;
                pos.push(Math.sin(a) * rr, yy, Math.cos(a) * rr); uv.push(i / seg * 3, t);
            }
        }
        for (let j = 0; j < rings; j++) for (let i = 0; i < seg; i++) {
            const a = j * (seg + 1) + i, b = a + seg + 1; idx.push(a, b, a + 1, b, b + 1, a + 1);
        }
        const geo = new THREE.BufferGeometry();
        geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3)); geo.setAttribute("uv", new THREE.Float32BufferAttribute(uv, 2));
        geo.setIndex(idx); geo.computeVertexNormals();
        const tissu = new THREE.MeshStandardMaterial({ map: tex, roughness: .9, side: THREE.DoubleSide });
        const jupe = new THREE.Mesh(geo, tissu);
        const disque = new THREE.Mesh(new THREE.CircleGeometry(rTop, 64), tissu.clone()); disque.material.map = tex;
        disque.rotation.x = -Math.PI / 2; disque.position.y = y0 + h + .021;
        const ficelle = new THREE.Mesh(new THREE.TorusGeometry(r * 1.06, .016, 8, 64), new THREE.MeshStandardMaterial({ color: couleur("#C8A46A"), roughness: .9 }));
        ficelle.rotation.x = Math.PI / 2; ficelle.position.y = y0 + h * .35;
        g.add(jupe, disque, ficelle);
    }
    return g;
}

/* ---------- pain de cire ---------- */
function construireBlocCire(cfg, data, logo) {
    const g = new THREE.Group(), p = cfg.packaging, L = 1.15 * p.largeur, P = .7 * p.largeur, H = .55 * p.hauteur;
    const forme = new THREE.Shape(), r = .08;
    forme.moveTo(-L / 2 + r, -P / 2); forme.lineTo(L / 2 - r, -P / 2); forme.quadraticCurveTo(L / 2, -P / 2, L / 2, -P / 2 + r);
    forme.lineTo(L / 2, P / 2 - r); forme.quadraticCurveTo(L / 2, P / 2, L / 2 - r, P / 2); forme.lineTo(-L / 2 + r, P / 2);
    forme.quadraticCurveTo(-L / 2, P / 2, -L / 2, P / 2 - r); forme.lineTo(-L / 2, -P / 2 + r); forme.quadraticCurveTo(-L / 2, -P / 2, -L / 2 + r, -P / 2);
    const geo = new THREE.ExtrudeGeometry(forme, { depth: H, bevelEnabled: true, bevelThickness: .03, bevelSize: .03, bevelSegments: 4 });
    geo.rotateX(-Math.PI / 2);
    const alv = textureAlveoles();
    const cire = new THREE.Mesh(geo, new THREE.MeshPhysicalMaterial({ color: couleur(cfg.couleurs.contenu), roughness: .55, bumpMap: alv, bumpScale: 2.2, sheen: .4, clearcoat: .2 }));
    cire.castShadow = true; g.add(cire);
    // bande d'étiquette kraft (face avant = étiquette)
    const bandeH = H * Math.min(.95, cfg.etiquette.hauteur * 1.25), pxW = 1400, pxH = Math.round(pxW * bandeH / L);
    const tex = new THREE.CanvasTexture(dessinerEtiquette(cfg, data, logo, pxW, pxH)); tex.colorSpace = THREE.SRGBColorSpace; tex.anisotropy = 8;
    const kraft = new THREE.MeshStandardMaterial({ color: couleur(p.materiau === "kraft" ? "#B88A55" : cfg.couleurs.etiquette), roughness: .85 });
    const invisible = new THREE.MeshBasicMaterial({ visible: false });
    const face = new THREE.MeshPhysicalMaterial({ map: tex, roughness: .6 });
    const bande = new THREE.Mesh(new THREE.BoxGeometry(L + .09, bandeH, P + .09), [kraft, kraft, invisible, invisible, face, kraft]);
    bande.position.y = H / 2 + .03 + cfg.etiquette.position * H; bande.castShadow = true;
    g.add(bande);
    g.userData.hauteur = H + .06;
    return g;
}

/* ---------- produit complet ---------- */
/**
 * @param {object} cfg  configuration complète (schéma services_config3d.py)
 * @param {object} data { nom, categorie_libelle, origine, quantite, unite, prix, lot, date_peremption }
 * @param {HTMLImageElement|null} logo
 * @returns THREE.Group (userData.hauteur = hauteur totale)
 */
export function construireProduit(cfg, data, logo = null) {
    if (cfg.packaging.type === "bloc_cire") return construireBlocCire(cfg, data, logo);
    const groupe = new THREE.Group();
    const pf = profilContenant(cfg.packaging.type, cfg.packaging.hauteur, cfg.packaging.largeur);
    const tourner = pf.segments === 6 ? Math.PI / 6 : 0;   // face plate de l'hexagone vers l'avant

    // contenant
    const verre = new THREE.Mesh(new THREE.LatheGeometry(pf.profil, pf.segments), materiauContenant(cfg));
    verre.rotation.y = tourner; verre.castShadow = true; verre.renderOrder = 2;
    groupe.add(verre);

    // contenu (opaque, légèrement en retrait des parois)
    const opaque = cfg.packaging.type === "pot_opaque" || cfg.packaging.verre === "opaque" || cfg.packaging.materiau === "ceramique";
    if (!opaque) {
        const yMax = Math.min(pf.droitHaut, (pf.yCol) * cfg.packaging.remplissage);
        const pts = [new THREE.Vector2(0, .045)];
        pf.profil.forEach(v => { if (v.y > .045 && v.y < yMax && v.x > 0) pts.push(new THREE.Vector2(v.x * .955, v.y)); });
        const rHaut = pts[pts.length - 1] ? pts[pts.length - 1].x : pf.R * .95;
        pts.push(new THREE.Vector2(rHaut, yMax)); pts.push(new THREE.Vector2(0, yMax));
        const contenu = new THREE.Mesh(new THREE.LatheGeometry(pts, pf.segments === 6 ? 6 : 64), materiauContenu(cfg));
        contenu.rotation.y = tourner; contenu.renderOrder = 1;
        groupe.add(contenu);
        if (cfg.packaging.contenu === "pollen") {   // pelotes de pollen instanciées
            const n = 420, geo = new THREE.IcosahedronGeometry(.045, 1), mat = new THREE.MeshStandardMaterial({ roughness: .8 });
            const inst = new THREE.InstancedMesh(geo, mat, n), m = new THREE.Matrix4(), c = new THREE.Color(), base = couleur(cfg.couleurs.contenu);
            const teintes = ["#F2B21F", "#E07B12", "#C9A227", "#8C5A16", "#F5D04A", "#B5651D"];
            for (let i = 0; i < n; i++) {
                const a = Math.random() * Math.PI * 2, rr = Math.sqrt(Math.random()) * rHaut * .93, yy = .08 + Math.random() * (yMax - .1);
                m.makeScale(1 + Math.random() * .4, .8 + Math.random() * .3, 1 + Math.random() * .4); m.setPosition(Math.sin(a) * rr, yy, Math.cos(a) * rr);
                inst.setMatrixAt(i, m); inst.setColorAt(i, c.set(teintes[i % teintes.length]).lerp(base, .35));
            }
            groupe.add(inst);
        }
    }

    // étiquette réellement appliquée : anneau cylindrique texturé (zone hors étiquette transparente)
    const e = cfg.etiquette, hCorps = pf.droitHaut - pf.droitBas;
    const hEtiq = hCorps * e.hauteur, yEtiq = pf.droitBas + hCorps / 2 + e.position * hCorps;
    const rEtiq = (pf.segments === 6 ? pf.R : pf.R) * 1.006;
    const circonf = 2 * Math.PI * rEtiq, pxAnneau = 2048, pxH = Math.max(64, Math.min(2048, Math.round(pxAnneau * hEtiq / circonf)));
    const largeurPx = Math.round(pxAnneau * e.largeur);
    const etiquette = dessinerEtiquette(cfg, data, logo, largeurPx, pxH);
    const anneau = canvas(pxAnneau, pxH), ga = anneau.getContext("2d");
    ga.drawImage(etiquette, (pxAnneau - largeurPx) / 2, 0);
    const tex = new THREE.CanvasTexture(anneau); tex.colorSpace = THREE.SRGBColorSpace; tex.anisotropy = 8;
    const geoEtiq = new THREE.CylinderGeometry(rEtiq, rEtiq, hEtiq, pf.segments === 6 ? 6 : 128, 1, true, -Math.PI, Math.PI * 2);
    const matEtiq = new THREE.MeshPhysicalMaterial({ map: tex, alphaTest: .5, transparent: false, roughness: .42, clearcoat: e.style === "premium" ? .6 : .2, side: THREE.FrontSide, polygonOffset: true, polygonOffsetFactor: -2 });
    const meshEtiq = new THREE.Mesh(geoEtiq, matEtiq);
    meshEtiq.position.y = yEtiq; meshEtiq.rotation.y = tourner; meshEtiq.castShadow = true; meshEtiq.renderOrder = 3;
    meshEtiq.name = "etiquette";
    groupe.add(meshEtiq);

    // couvercle
    const couvercle = construireCouvercle(cfg, pf.Rcol, pf.H - .02, pf.segments);
    groupe.add(couvercle);
    couvercle.traverse(o => { if (o.isMesh) o.castShadow = true; });
    const b = new THREE.Box3().setFromObject(groupe);
    groupe.userData.hauteur = b.max.y;
    return groupe;
}

/* ---------- scène studio commune ---------- */
const ECLAIRAGES = {
    studio: { cle: "#FFF6E6", cleI: 2.3, rim1: "#F4D27E", rim2: "#FFFFFF", rimI: 14, env: .9, expo: 1.0 },
    chaud: { cle: "#FFE2B0", cleI: 2.5, rim1: "#E9B949", rim2: "#C98E1A", rimI: 16, env: .8, expo: 1.05 },
    doux: { cle: "#FFFFFF", cleI: 1.7, rim1: "#FFF9ED", rim2: "#F7F2E7", rimI: 10, env: 1.1, expo: 1.0 },
};
function fondTexture(mode) {   // palette BeeFlow : cire, miel, propolis
    const c = canvas(32, 512), g = c.getContext("2d"), gr = g.createLinearGradient(0, 0, 0, 512);
    if (mode === "miel") { gr.addColorStop(0, "#FFF4D6"); gr.addColorStop(.6, "#F7E2AE"); gr.addColorStop(1, "#E9C77A"); }
    else if (mode === "propolis") { gr.addColorStop(0, "#4A3220"); gr.addColorStop(.6, "#2B1B0F"); gr.addColorStop(1, "#1C1109"); }
    else { gr.addColorStop(0, "#FFFDF7"); gr.addColorStop(.6, "#FFF9ED"); gr.addColorStop(1, "#EFE5D2"); }
    g.fillStyle = gr; g.fillRect(0, 0, 32, 512);
    const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; return t;
}

export function creerScene(canvasEl, { podium = true, ombres = true } = {}) {
    const renderer = new THREE.WebGLRenderer({ canvas: canvasEl, antialias: true, alpha: false, preserveDrawingBuffer: false, powerPreference: "high-performance" });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.NeutralToneMapping;   // Khronos PBR Neutral : conserve les teintes des produits
    renderer.shadowMap.enabled = ombres; renderer.shadowMap.type = THREE.PCFShadowMap;

    const scene = new THREE.Scene();
    const pmrem = new THREE.PMREMGenerator(renderer);
    const salle = new THREE.RoomEnvironment();
    const env = pmrem.fromScene(salle, .04).texture;
    salle.traverse(o => { if (o.geometry) o.geometry.dispose(); if (o.material) o.material.dispose(); });
    scene.environment = env;

    const camera = new THREE.PerspectiveCamera(32, 1, .05, 100);
    const cle = new THREE.DirectionalLight(0xffffff, 2.4);
    cle.position.set(2.6, 4.2, 3.2); cle.castShadow = ombres;
    cle.shadow.mapSize.set(2048, 2048); cle.shadow.camera.left = -3; cle.shadow.camera.right = 3; cle.shadow.camera.top = 3; cle.shadow.camera.bottom = -3;
    cle.shadow.bias = -.0004; cle.shadow.radius = 6;
    const rim1 = new THREE.PointLight(0xf4d27e, 14, 10, 2); rim1.position.set(-2.6, 2.2, -1.8);
    const rim2 = new THREE.PointLight(0xffffff, 14, 10, 2); rim2.position.set(2.4, 1.2, -2.4);
    const amb = new THREE.HemisphereLight(0xfff9ed, 0x8a5a2b, .45);
    scene.add(cle, rim1, rim2, amb);

    const decor = new THREE.Group(); scene.add(decor);
    let anneau = null;
    if (podium) {
        const socle = new THREE.Mesh(new THREE.CylinderGeometry(1.55, 1.65, .16, 96), new THREE.MeshPhysicalMaterial({ color: 0xf2e6cf, roughness: .45, metalness: 0, clearcoat: .6, clearcoatRoughness: .2, envMapIntensity: .5 }));
        socle.position.y = -.08; socle.receiveShadow = true;
        anneau = new THREE.Mesh(new THREE.TorusGeometry(1.6, .014, 8, 160), new THREE.MeshBasicMaterial({ color: 0xe9b949 }));
        anneau.rotation.x = Math.PI / 2; anneau.position.y = .002;
        const ombre = new THREE.Mesh(new THREE.CircleGeometry(1.5, 64), new THREE.ShadowMaterial({ opacity: .28 }));
        ombre.rotation.x = -Math.PI / 2; ombre.position.y = .001; ombre.receiveShadow = true;
        const sol = new THREE.Mesh(new THREE.CircleGeometry(14, 64), new THREE.MeshStandardMaterial({ color: 0xefe5d2, roughness: .95 }));
        sol.rotation.x = -Math.PI / 2; sol.position.y = -.161;
        decor.add(socle, anneau, ombre, sol);
    }
    let fond = null;
    function appliquerAmbiance(eclairage = "studio", fondMode = "cire") {
        const a = ECLAIRAGES[eclairage] || ECLAIRAGES.studio;
        cle.color.set(a.cle); cle.intensity = a.cleI; rim1.color.set(a.rim1); rim2.color.set(a.rim2);
        rim1.intensity = rim2.intensity = a.rimI; scene.environmentIntensity = a.env; renderer.toneMappingExposure = a.expo;
        if (anneau) anneau.material.color.set("#E9B949");
        if (fond) fond.dispose();
        fond = fondTexture(fondMode); scene.background = fond;
    }
    appliquerAmbiance();

    function redimensionner() {
        const w = canvasEl.clientWidth || 1, h = canvasEl.clientHeight || 1;
        renderer.setSize(w, h, false); camera.aspect = w / h; camera.updateProjectionMatrix();
    }
    function liberer() {
        disposeObject(decor);
        if (fond) fond.dispose();
        env.dispose(); pmrem.dispose();
        renderer.dispose(); renderer.forceContextLoss && renderer.forceContextLoss();
    }
    /** Capture une image carrée de la scène (pour la galerie et l'export Word). */
    function capturer(taille = 1024, type = "image/jpeg") {
        const ancienW = canvasEl.clientWidth, ancienH = canvasEl.clientHeight, ratio = renderer.getPixelRatio();
        renderer.setPixelRatio(1); renderer.setSize(taille, taille, false);
        camera.aspect = 1; camera.updateProjectionMatrix();
        renderer.render(scene, camera);
        return new Promise(resolve => {
            renderer.domElement.toBlob(blob => {
                renderer.setPixelRatio(ratio); renderer.setSize(ancienW, ancienH, false);
                camera.aspect = ancienW / ancienH; camera.updateProjectionMatrix();
                resolve(blob);
            }, type, .92);
        });
    }
    return { renderer, scene, camera, lumieres: { cle, rim1, rim2, amb }, decor, appliquerAmbiance, redimensionner, liberer, capturer };
}

export function donneesEtiquette(produit, fiche) {
    return {
        nom: fiche.nom_commercial, categorie_libelle: produit.categorie_libelle, origine: produit.origine_florale,
        quantite: produit.quantite, unite: produit.unite === "unite" ? "unité(s)" : produit.unite, prix: produit.prix,
        lot: fiche.numero_lot, date_peremption: fiche.date_peremption ? new Date(fiche.date_peremption + "T00:00:00").toLocaleDateString("fr-FR") : "",
    };
}

export function chargerImage(url) {
    return new Promise(resolve => {
        if (!url) return resolve(null);
        const img = new Image(); img.crossOrigin = "anonymous";
        img.onload = () => resolve(img); img.onerror = () => resolve(null); img.src = url;
    });
}
