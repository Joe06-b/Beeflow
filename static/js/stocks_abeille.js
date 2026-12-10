/* =====================================================================
   BeeFlow — Chatbot « Abeille » (front office, module Stock)
   Envoie la question au serveur Django (qui appelle Gemini) et affiche la réponse.
   Voix : dictée au micro + lecture des réponses (Web Speech API du navigateur).
   ===================================================================== */
(function () {
  "use strict";

  var racine = document.getElementById("abeille");
  if (!racine) return;

  var url = racine.dataset.url;
  var bulle = document.getElementById("ab-ouvrir");
  var fenetre = document.getElementById("ab-fenetre");
  var zone = document.getElementById("ab-messages");
  var form = document.getElementById("ab-form");
  var champ = document.getElementById("ab-question");
  var envoyer = document.getElementById("ab-envoyer");
  var suggestions = document.getElementById("ab-suggestions");
  var csrf = form.querySelector("input[name=csrfmiddlewaretoken]").value;

  function ouvrir(etat) {
    fenetre.hidden = !etat;
    bulle.setAttribute("aria-expanded", etat ? "true" : "false");
    if (etat) champ.focus();
  }

  /* Texte sûr : on échappe le HTML, puis on garde seulement **gras** et les retours à la ligne */
  function formater(texte) {
    var div = document.createElement("div");
    div.textContent = texte;
    return div.innerHTML
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(/^\s*[\*\-•]\s+/gm, "• ")
      .replace(/\n/g, "<br>");
  }

  /* ---------------- Voix : dictée (micro) + lecture à voix haute ---------------- */
  var Reconnaissance = window.SpeechRecognition || window.webkitSpeechRecognition;
  var synthese = window.speechSynthesis;
  var boutonMicro = document.getElementById("ab-micro");
  var boutonLecture = document.getElementById("ab-lecture");
  var lectureActive = false;
  var ecoute = null;

  function texteBrut(texte) {
    return texte.replace(/\*\*/g, "").replace(/^\s*[\*\-•]\s+/gm, "").replace(/m³/g, " mètres cubes");
  }

  function lire(texte) {
    if (!lectureActive || !synthese) return;
    synthese.cancel();
    var phrase = new SpeechSynthesisUtterance(texteBrut(texte));
    phrase.lang = "fr-FR";
    var voixFr = synthese.getVoices().filter(function (v) { return v.lang && v.lang.indexOf("fr") === 0; })[0];
    if (voixFr) phrase.voice = voixFr;
    synthese.speak(phrase);
  }

  if (synthese && boutonLecture) {
    boutonLecture.hidden = false;
    boutonLecture.addEventListener("click", function () {
      lectureActive = !lectureActive;
      boutonLecture.setAttribute("aria-pressed", lectureActive ? "true" : "false");
      boutonLecture.classList.toggle("is-actif", lectureActive);
      if (!lectureActive) synthese.cancel();
    });
  }

  if (Reconnaissance && boutonMicro) {
    boutonMicro.hidden = false;
    boutonMicro.addEventListener("click", function () {
      if (ecoute) { ecoute.stop(); return; }
      ecoute = new Reconnaissance();
      ecoute.lang = "fr-FR";
      ecoute.interimResults = true;
      ecoute.maxAlternatives = 1;
      var finale = "";

      ecoute.onstart = function () {
        boutonMicro.classList.add("is-ecoute");
        champ.placeholder = "Je vous écoute…";
        if (synthese) synthese.cancel();
      };
      ecoute.onresult = function (e) {
        var texte = "";
        for (var i = 0; i < e.results.length; i++) {
          texte += e.results[i][0].transcript;
          if (e.results[i].isFinal) finale = texte;
        }
        champ.value = texte;                       // la transcription s'affiche en direct
      };
      ecoute.onerror = function (e) {
        var messages = {
          "not-allowed": "Autorisez l'accès au micro dans le navigateur (icône à gauche de l'adresse).",
          "no-speech": "Je n'ai rien entendu. Réessayez en parlant plus près du micro.",
          "network": "La reconnaissance vocale a besoin d'une connexion Internet."
        };
        ajouter(messages[e.error] || "La dictée vocale n'a pas fonctionné, vous pouvez écrire votre question.", "bot");
      };
      ecoute.onend = function () {
        boutonMicro.classList.remove("is-ecoute");
        champ.placeholder = "Votre question…";
        ecoute = null;
        if (finale.trim()) poser(finale);          // envoi automatique à la fin de la phrase
      };
      ecoute.start();
    });
  }

  function ajouter(texte, auteur, source) {
    var bloc = document.createElement("div");
    bloc.className = "ab-msg ab-msg-" + auteur;
    bloc.innerHTML = formater(texte);
    if (source === "secours") {
      var note = document.createElement("span");
      note.className = "ab-note";
      note.textContent = "Réponse automatique (IA indisponible)";
      bloc.appendChild(note);
    }
    zone.appendChild(bloc);
    zone.scrollTop = zone.scrollHeight;
    return bloc;
  }

  function appeler(corps) {
    return fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
      body: JSON.stringify(corps)
    }).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    });
  }

  function poser(question) {
    question = question.trim();
    if (!question) return;
    ajouter(question, "moi");
    champ.value = "";
    suggestions.hidden = true;
    envoyer.disabled = true;
    var attente = ajouter("Abeille réfléchit…", "bot");
    attente.classList.add("ab-attente");

    appeler({ message: question })
      .then(function (d) {
        attente.remove();
        ajouter(d.ok ? d.reponse : d.erreur, "bot", d.source);
        if (d.ok) lire(d.reponse);
      })
      .catch(function () {
        attente.remove();
        ajouter("Désolée, je n'arrive pas à joindre le serveur. Réessayez dans un instant.", "bot");
      })
      .finally(function () {
        envoyer.disabled = false;
        champ.focus();
      });
  }

  bulle.addEventListener("click", function () { ouvrir(fenetre.hidden); });
  if (synthese) synthese.getVoices();             // précharge les voix (Chrome)
  document.getElementById("ab-fermer").addEventListener("click", function () {
    ouvrir(false);
    if (synthese) synthese.cancel();
    if (ecoute) ecoute.stop();
  });
  document.getElementById("ab-effacer").addEventListener("click", function () {
    appeler({ effacer: true }).catch(function () {});
    zone.innerHTML = "";
    ajouter("Nouvelle conversation. Que voulez-vous savoir sur vos stocks ?", "bot");
    suggestions.hidden = false;
  });
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    poser(champ.value);
  });
  suggestions.addEventListener("click", function (e) {
    if (e.target.classList.contains("ab-chip")) poser(e.target.textContent);
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && !fenetre.hidden) ouvrir(false);
  });
})();