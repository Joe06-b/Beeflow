/* Confirmation du recalcul forcé (back-office, évaluation des zones).
   Si « Recalculer aussi les zones déjà à jour » est cochée, l'envoi du
   formulaire est suspendu jusqu'à confirmation explicite. Sans la case,
   l'envoi est inchangé. Le calcul et l'historique ne sont pas modifiés :
   seul le moment de l'envoi est contrôlé. */
(function () {
  "use strict";
  var formulaire = document.querySelector("[data-formulaire-recalcul]");
  if (!formulaire) return;
  var forcer = formulaire.querySelector('input[name="forcer"]');
  var bouton = formulaire.querySelector("[data-recalculer]");
  var dialogue = document.querySelector("[data-confirmation-recalcul]");
  var confirme = false;

  function texteConfirmation() {
    return Array.prototype.map.call(dialogue.querySelectorAll("h2, li"), function (n) {
      return n.textContent;
    }).join("\n");
  }

  formulaire.addEventListener("submit", function (ev) {
    if (!forcer || !forcer.checked || confirme) return;
    ev.preventDefault();
    if (dialogue && typeof dialogue.showModal === "function") {
      dialogue.showModal();
      dialogue.querySelector("[data-annuler-recalcul]").focus();
    } else if (window.confirm(dialogue ? texteConfirmation() : "Recalculer aussi les zones déjà à jour ?")) {
      confirme = true;
      formulaire.submit();
    }
  });

  if (!dialogue) return;
  dialogue.querySelector("[data-annuler-recalcul]").addEventListener("click", function () {
    dialogue.close();
  });
  dialogue.querySelector("[data-confirmer-recalcul]").addEventListener("click", function () {
    confirme = true;
    dialogue.close();
    bouton.disabled = true;   // évite un double envoi
    formulaire.submit();      // n'émet pas « submit » : pas de nouvelle confirmation
  });
  // Échap ou Annuler : rien n'est envoyé, le focus revient au bouton.
  dialogue.addEventListener("close", function () {
    if (!confirme && bouton) bouton.focus();
  });
})();
