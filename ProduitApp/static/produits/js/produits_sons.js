/* ==========================================================================
   BeeFlow — Sons du module Produits (Web Audio API, aucun fichier audio).
   Respecte la préférence BeeFlow : localStorage "beeflow_son" ("0" = coupé).
   window.BeeFlowSons.play(nom) avec nom parmi :
     ouverture, defilement, whoosh, rotation, revelation, retour,   (galerie)
     valide, erreur, archive, statistiques                           (gestion des produits)
   Messages Django avec extra_tags="son-pr-<nom>" : joués automatiquement.
   ========================================================================== */
(function () {
    "use strict";
    let A = null, maitre = null, salle = null;
    const actif = () => { try { return localStorage.getItem("beeflow_son") !== "0"; } catch (e) { return true; } };

    function contexte() {
        if (!A) {
            try { A = new (window.AudioContext || window.webkitAudioContext)(); } catch (e) { return null; }
            maitre = A.createGain(); maitre.gain.value = 0.9; maitre.connect(A.destination);
            // petite réverbération (réponse impulsionnelle générée) pour la résonance
            const duree = 2.4, n = Math.floor(A.sampleRate * duree), ir = A.createBuffer(2, n, A.sampleRate);
            for (let c = 0; c < 2; c++) { const d = ir.getChannelData(c); for (let i = 0; i < n; i++) d[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / n, 3.2); }
            const conv = A.createConvolver(); conv.buffer = ir;
            salle = A.createGain(); salle.gain.value = 0.32; salle.connect(conv); conv.connect(maitre);
        }
        if (A.state === "suspended") A.resume().catch(() => {});
        return A;
    }

    /* ---- briques de synthèse ---- */
    function enveloppe(g, t, attaque, duree, vol) {
        g.gain.setValueAtTime(0.0001, t);
        g.gain.exponentialRampToValueAtTime(vol, t + attaque);
        g.gain.exponentialRampToValueAtTime(0.0001, t + duree);
    }
    function ton(f, { type = "sine", debut = 0, duree = 0.3, vol = 0.05, fin = null, attaque = 0.008, reverb = 0, desaccord = 0 } = {}) {
        const t = A.currentTime + debut, o = A.createOscillator(), g = A.createGain();
        o.type = type; o.frequency.setValueAtTime(f, t); o.detune.value = desaccord;
        if (fin) o.frequency.exponentialRampToValueAtTime(fin, t + duree);
        enveloppe(g, t, attaque, duree, vol);
        o.connect(g); g.connect(maitre);
        if (reverb) { const r = A.createGain(); r.gain.value = reverb; g.connect(r); r.connect(salle); }
        o.start(t); o.stop(t + duree + 0.05);
    }
    function souffle({ debut = 0, duree = 0.4, f1 = 600, f2 = 1400, f3 = null, q = 0.8, vol = 0.05, attaque = 0.35, filtre = "bandpass", reverb = 0 } = {}) {
        const t = A.currentTime + debut, n = Math.floor(A.sampleRate * duree);
        const b = A.createBuffer(1, n, A.sampleRate), d = b.getChannelData(0);
        let brun = 0;
        for (let i = 0; i < n; i++) { brun = (brun + 0.04 * (Math.random() * 2 - 1)) / 1.04; d[i] = brun * 3.2; }   // bruit « brun » : plus doux qu'un bruit blanc
        const src = A.createBufferSource(); src.buffer = b;
        const f = A.createBiquadFilter(); f.type = filtre; f.Q.value = q;
        f.frequency.setValueAtTime(f1, t);
        if (f3) { f.frequency.exponentialRampToValueAtTime(f2, t + duree * 0.45); f.frequency.exponentialRampToValueAtTime(f3, t + duree); }
        else f.frequency.exponentialRampToValueAtTime(f2, t + duree);
        const g = A.createGain(); enveloppe(g, t, Math.max(0.01, duree * attaque), duree, vol);
        src.connect(f); f.connect(g); g.connect(maitre);
        if (reverb) { const r = A.createGain(); r.gain.value = reverb; g.connect(r); r.connect(salle); }
        src.start(t); src.stop(t + duree + 0.05);
    }
    function carillon(base, { debut = 0, vol = 0.05, duree = 1.6 } = {}) {   // tintement cristallin (partiels légèrement inharmoniques)
        [[1, 1], [2.01, 0.55], [3.02, 0.3], [4.17, 0.16]].forEach(([k, v]) =>
            ton(base * k, { debut, duree: duree * (1.1 - k * 0.12), vol: vol * v, attaque: 0.004, reverb: 0.9 }));
    }

    /* ---- les sons ---- */
    const SONS = {
        // Galerie 3D : L'Univers de la Ruche
        ouverture() {      // ambiance atmosphérique avec un léger souffle
            souffle({ duree: 3.2, f1: 220, f2: 900, f3: 320, filtre: "lowpass", q: 0.6, vol: 0.07, attaque: 0.45, reverb: 0.6 });
            [130.81, 196, 261.63, 329.63].forEach((f, i) => ton(f, { debut: 0.15 + i * 0.08, duree: 3.4, vol: 0.016, attaque: 1.3, reverb: 0.8, desaccord: i % 2 ? 6 : -6 }));
        },
        defilement() {     // petit déplacement d'air
            souffle({ duree: 0.34, f1: 700, f2: 1700, q: 0.7, vol: 0.035, attaque: 0.45 });
        },
        whoosh() {         // sélection d'un pot : whoosh cinématographique
            souffle({ duree: 0.85, f1: 260, f2: 3200, f3: 520, q: 1.1, vol: 0.11, attaque: 0.5, reverb: 0.5 });
            ton(72, { debut: 0.32, duree: 0.7, vol: 0.12, fin: 38, attaque: 0.02 });
        },
        rotation() {       // léger son mécanique fluide (cliquet doux)
            ton(1900, { type: "triangle", duree: 0.03, vol: 0.012, attaque: 0.002 });
            ton(240, { duree: 0.09, vol: 0.008, attaque: 0.01 });
        },
        revelation() {     // tintement cristallin + petite résonance
            carillon(1567.98, { vol: 0.05 }); carillon(2093, { debut: 0.09, vol: 0.035 });
            ton(523.25, { debut: 0.05, duree: 2.4, vol: 0.018, attaque: 0.3, reverb: 0.9 });
        },
        retour() {         // transition sonore descendante
            ton(880, { type: "triangle", duree: 0.65, vol: 0.04, fin: 300, attaque: 0.02, reverb: 0.4 });
            souffle({ duree: 0.6, f1: 2200, f2: 320, q: 0.9, vol: 0.045, attaque: 0.25 });
        },
        // Gestion des produits
        valide() { carillon(1318.51, { vol: 0.05, duree: 1.3 }); carillon(1975.53, { debut: 0.1, vol: 0.035, duree: 1.3 }); },
        erreur() {         // petit buzz doux
            const t = A.currentTime, o = A.createOscillator(), lfo = A.createOscillator(), lg = A.createGain(), f = A.createBiquadFilter(), g = A.createGain();
            o.type = "sawtooth"; o.frequency.value = 175; lfo.frequency.value = 28; lg.gain.value = 9;
            lfo.connect(lg); lg.connect(o.frequency);
            f.type = "lowpass"; f.frequency.value = 650; enveloppe(g, t, 0.025, 0.32, 0.05);
            o.connect(f); f.connect(g); g.connect(maitre);
            [o, lfo].forEach(x => { x.start(t); x.stop(t + 0.36); });
        },
        archive() {        // son de fermeture doux
            ton(240, { duree: 0.2, vol: 0.07, fin: 150, attaque: 0.006 });
            souffle({ debut: 0.02, duree: 0.18, f1: 500, f2: 180, filtre: "lowpass", q: 0.5, vol: 0.05, attaque: 0.1 });
            ton(165, { debut: 0.16, duree: 0.28, vol: 0.06, fin: 105, attaque: 0.006, reverb: 0.3 });
        },
        statistiques() {   // ouverture de la fenêtre de statistiques
            ton(783.99, { duree: 0.28, vol: 0.035, reverb: 0.5 });
            ton(1046.5, { debut: 0.08, duree: 0.4, vol: 0.035, reverb: 0.6 });
            souffle({ duree: 0.3, f1: 900, f2: 1800, q: 0.7, vol: 0.02, attaque: 0.5 });
        },
    };

    function play(nom) {
        if (!actif() || !SONS[nom] || !contexte()) return false;
        try { SONS[nom](); return A.state === "running"; } catch (e) { return false; }
    }
    window.BeeFlowSons = { play, actif, pret: () => !!A && A.state === "running" };

    document.addEventListener("DOMContentLoaded", () => {
        /* messages Django du module : extra_tags="son-pr-valide" / "son-pr-erreur" / "son-pr-archive" */
        const toast = document.querySelector('.toasts .toast[data-son^="son-pr-"]');
        if (toast) play(toast.dataset.son.replace("son-pr-", ""));

        /* formulaire produit : envoi bloqué par la validation en direct → petit buzz */
        const form = document.querySelector("form [name=categorie_produit]")?.form;
        if (form) form.addEventListener("submit", e => setTimeout(() => { if (e.defaultPrevented) play("erreur"); }, 0));
    });
})();
