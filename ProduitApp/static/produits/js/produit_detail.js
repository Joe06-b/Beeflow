/* BeeFlow — Page produit : copie du code-barres. */
(function () {
    "use strict";
    document.querySelectorAll(".pd-copy[data-copy]").forEach(b => b.addEventListener("click", async () => {
        const texte = b.dataset.copy, label = b.querySelector("span");
        try {
            if (navigator.clipboard && window.isSecureContext) await navigator.clipboard.writeText(texte);
            else { const t = document.createElement("textarea"); t.value = texte; t.style.position = "fixed"; t.style.opacity = "0"; document.body.appendChild(t); t.select(); document.execCommand("copy"); t.remove(); }
            b.classList.add("is-done"); label.textContent = "Code copié";
            setTimeout(() => { b.classList.remove("is-done"); label.textContent = "Copier le code"; }, 1800);
        } catch (e) { label.textContent = "Copie impossible"; }
    }));
})();
