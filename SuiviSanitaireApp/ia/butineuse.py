"""
BUTINEUSE — l'abeille assistante du Suivi sanitaire (sans LLM, sans Internet).

Quatre fonctions, toutes branchées sur des données ou des modèles réels du projet :
  1. Diagnostic guidé : l'abeille pose une question à la fois. À chaque tour, elle choisit le
     symptôme dont la réponse apporte le PLUS D'INFORMATION (gain d'information, entropie de
     Shannon), en interrogeant le modèle 2 sur les réponses possibles. Elle s'arrête quand elle
     est assez sûre, puis lance l'analyse complète (modèle 1 si photo + modèle 2).
  2. Photo : analyse directe par le modèle 1 (varroa) avec la carte des zones.
  3. Questions sur les maladies : réponses tirées de l'atlas (maladies.py), rien d'inventé.
  4. Ruches à surveiller : classement à partir des suivis (contrôles en retard, risques…).

L'état de la conversation est gardé dans la session Django (dict sérialisable en JSON).
"""
import base64
import io
import math
from datetime import date

import numpy as np
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.utils.translation import gettext_lazy as _l

from ..maladies import MALADIES, _normaliser, fiche_par_slug, trouver_maladie
from . import moteur
from .catalogue import SYMPTOMES, SYMPTOMES_CODES, SYMPTOMES_LABELS, vecteur
from .generateur import FAUX_POSITIF, OUBLI, SENSIBILITE, faux_positif

QUESTIONS_MIN = 3          # on pose au moins 3 questions
QUESTIONS_MAX = 8          # et au plus 8
CONFIANCE_ARRET = 0.85     # arrêt dès que la maladie la plus probable atteint 85 %
GAIN_MIN = 0.01            # arrêt si plus aucune question n'apporte d'information (en bits)
SEVERITE_MOYENNE = 0.55    # stade moyen utilisé pour estimer P(symptôme | maladie)
POIDS_CONTEXTE = 0.7       # part du contexte de la ruche dans l'a priori du questionnement

LIBELLES_RISQUE = {"Faible": _l("Faible"), "Moyen": _l("Moyen"), "Eleve": _l("Élevé")}

# Question posée pour chaque symptôme (formulation orale)
QUESTIONS = {
    "acariens_visibles": "Voyez-vous de petits acariens brun-rouge sur les abeilles, le lange ou dans les cellules ?",
    "ailes_deformees": "Y a-t-il des abeilles aux ailes froissées ou déformées ?",
    "couvain_mosaique": "Le couvain est-il en mosaïque (cellules vides au milieu du couvain operculé) ?",
    "opercules_perces": "Des opercules sont-ils affaissés, foncés ou percés ?",
    "larves_filantes": "Au test de l'allumette, la larve brune forme-t-elle un fil ?",
    "odeur_anormale": "Sentez-vous une odeur anormale (aigre, colle chaude, orange pourrie) ?",
    "larves_tordues": "Voyez-vous des larves jaunâtres, tordues, mal enroulées ?",
    "traces_diarrhee": "Y a-t-il des traces de diarrhée sur les cadres ou la planche d'envol ?",
    "abeilles_rampantes": "Des abeilles rampent-elles devant la ruche sans pouvoir voler ?",
    "momies": "Trouvez-vous des larves momifiées, blanches ou grises, dures comme de la craie ?",
    "frelons_entree": "Des frelons chassent-ils devant l'entrée ?",
    "activite_faible": "L'activité à l'entrée est-elle faible pour la saison ?",
    "coleopteres_cadres": "Voyez-vous de petits coléoptères noirs ou leurs larves dans les cadres ?",
    "miel_fermente": "Le miel coule-t-il ou fermente-t-il (mousseux, odeur d'orange) ?",
    "depopulation": "La population a-t-elle baissé depuis le dernier contrôle ?",
    "reserves_faibles": "Les réserves de miel et de pollen sont-elles faibles ?",
}
assert set(QUESTIONS) == set(SYMPTOMES_CODES)

# Noms anglais et arabes des maladies (les fiches de l'atlas restent en français)
SYNONYMES = [
    ("american foulbrood", "loque-americaine"), ("european foulbrood", "loque-europeenne"), ("nosema", "nosemose"),
    ("chalkbrood", "couvain-platre"), ("chalk brood", "couvain-platre"), ("deformed wing", "ailes-deformees"),
    ("asian hornet", "frelon-asiatique"), ("hornet", "frelon-asiatique"), ("small hive beetle", "petit-coleoptere"),
    ("beetle", "petit-coleoptere"), ("varroa", "varroase"),
    ("تعفن الحضنة الأمريكي", "loque-americaine"), ("الأمريكي", "loque-americaine"), ("الامريكي", "loque-americaine"),
    ("تعفن الحضنة الأوروبي", "loque-europeenne"), ("الأوروبي", "loque-europeenne"), ("الاوروبي", "loque-europeenne"),
    ("نوزيما", "nosemose"), ("النوزيما", "nosemose"), ("الطباشيري", "couvain-platre"), ("طباشير", "couvain-platre"),
    ("تشوه الأجنحة", "ailes-deformees"), ("الأجنحة", "ailes-deformees"), ("الاجنحة", "ailes-deformees"),
    ("الدبور", "frelon-asiatique"), ("دبور", "frelon-asiatique"), ("خنفساء", "petit-coleoptere"), ("الخنفساء", "petit-coleoptere"),
    ("فاروا", "varroase"), ("الفاروا", "varroase"),
]

MENU = [
    {"label": _l("Diagnostiquer une ruche"), "valeur": "diagnostic"},
    {"label": _l("Analyser une photo"), "valeur": "photo"},
    {"label": _l("Une question sur une maladie"), "valeur": "maladies"},
    {"label": _l("Ruches à surveiller"), "valeur": "priorites"},
]


# ===========================================================================
# Outils
# ===========================================================================
def _reponse(messages, boutons=None, liens=None, barres=None, image=None, attente_photo=False):
    boutons = [dict(b, label=str(b["label"])) for b in (boutons or [])]
    return {"messages": [str(m) for m in messages if m], "boutons": boutons, "liens": liens or [],
            "barres": barres or [], "image": image, "attente_photo": attente_photo}


def _contient(t, mots):
    return any(m in t for m in mots)


def _entropie(p):
    p = np.clip(np.asarray(p, dtype=float), 1e-12, 1.0)
    return float(-(p * np.log2(p)).sum())


def _emission():
    """P(symptôme noté | maladie) à un stade moyen, d'après le modèle de simulation."""
    effet = min(1.0, 0.35 + 0.85 * SEVERITE_MOYENNE)
    table = {}
    for maladie, sens in SENSIBILITE.items():
        table[maladie] = {s: max(sens.get(s, 0.0) * effet * (1 - OUBLI), faux_positif(s))
                          for s in SYMPTOMES_CODES}
    return table


EMISSION = _emission()


def _nom(slug):
    fiche = fiche_par_slug(slug)
    return fiche["nom"] if fiche else _("Aucune maladie")


def _image_data_url(image):
    tampon = io.BytesIO()
    image.save(tampon, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(tampon.getvalue()).decode("ascii")


# ===========================================================================
# 1. Diagnostic guidé par gain d'information
# ===========================================================================
def croyance(etat, contexte):
    """Probabilité de chaque maladie après les réponses, par la règle de Bayes :
        a priori  = modèle 2 appliqué au contexte de la ruche (+ photo), sans symptôme, adouci (70 % contexte + 30 % uniforme) ;
        « Oui »   -> multiplier par P(symptôme | maladie) ;
        « Non »   -> multiplier par 1 - P(symptôme | maladie) ;
        « Je ne sais pas » -> rien ne change.
    Retourne (classes, probabilités normalisées)."""
    classes, P = moteur._probas("maladie", vecteur([], contexte)[None])
    # A priori adouci : 70 % contexte (saison, colonie, photo…) + 30 % uniforme, pour qu'aucune maladie
    # ne soit exclue d'office (ex. un frelon observé hors saison doit rester envisageable).
    b = POIDS_CONTEXTE * P[0].astype(float) + (1 - POIDS_CONTEXTE) / len(classes)
    for s, v in etat["reponses"].items():
        e = np.array([EMISSION.get(c, {}).get(s, FAUX_POSITIF) for c in classes])
        b *= e if v == 1 else (1 - e)
    return classes, b / b.sum()


def choisir_question(etat, contexte):
    """Retourne (symptôme, gain en bits, probas actuelles) ; symptôme = None s'il n'y a plus de question.

    Pour chaque symptôme pas encore demandé :
        P(oui)  = somme_d b(d) x P(s | d)
        gain(s) = H(b) - [ P(oui) x H(b | oui) + P(non) x H(b | non) ]      (entropie de Shannon, en bits)
    On pose la question au gain maximal : celle qui réduit le plus l'incertitude sur la maladie."""
    classes, b = croyance(etat, contexte)
    probas = dict(zip(classes, b))
    deja = set(etat["reponses"]) | set(etat["inconnus"])
    h0 = _entropie(b)
    meilleur, gain_max = None, -1.0
    for s in SYMPTOMES_CODES:
        if s in deja:
            continue
        e = np.array([EMISSION.get(c, {}).get(s, FAUX_POSITIF) for c in classes])
        p_oui = float((b * e).sum())
        b_oui = b * e / max(p_oui, 1e-12)
        b_non = b * (1 - e) / max(1 - p_oui, 1e-12)
        gain = h0 - (p_oui * _entropie(b_oui) + (1 - p_oui) * _entropie(b_non))
        if gain > gain_max:
            meilleur, gain_max = s, gain
    return meilleur, float(max(gain_max, 0.0)), probas


def _doit_arreter(etat, probas, gain):
    n = len(etat["reponses"]) + len(etat["inconnus"])
    if n >= QUESTIONS_MAX:
        return True
    if n < QUESTIONS_MIN:
        return False
    return max(probas.values()) >= CONFIANCE_ARRET or gain < GAIN_MIN


def _poser_question(etat, contexte):
    s, gain, probas = choisir_question(etat, contexte)
    if s is None or _doit_arreter(etat, probas, gain):
        return None
    etat["question"] = s
    n = len(etat["reponses"]) + len(etat["inconnus"]) + 1
    top = max(probas, key=probas.get)
    piste = "" if n == 1 else _("Pour l'instant, je pense à : %(m)s (%(p)s).") % {"m": _nom(top), "p": f"{probas[top]:.0%}"}
    return _reponse(
        [piste, _("Question %(n)s : %(q)s") % {"n": n, "q": _(QUESTIONS[s])}],
        boutons=[{"label": _("Oui"), "valeur": "rep:oui"}, {"label": _("Non"), "valeur": "rep:non"},
                 {"label": _("Je ne sais pas"), "valeur": "rep:nsp"}, {"label": _("Arrêter"), "valeur": "annuler"}],
    )


def _conclure(etat, session_stockage):
    """Lance l'analyse complète (enregistrée comme un diagnostic IA du formulaire)."""
    from django.urls import reverse

    from rucheapp.models import Ruche

    from .service import lancer_analyse

    ruche = Ruche.objects.get(pk=etat["ruche"])
    photo = session_stockage.ouvrir(etat.get("photo_tmp"))
    try:
        analyse = lancer_analyse(ruche, [s for s, v in etat["reponses"].items() if v == 1], photo=photo,
                                 observation="Diagnostic guidé par Butineuse")
    finally:
        if photo:
            photo.close()
        session_stockage.supprimer(etat.get("photo_tmp"))
    fiche = fiche_par_slug(analyse.maladie_predite)
    expl = analyse.explication.get("risque", {}).get("pour", [])[:2]
    messages = [
        _("Voilà mon diagnostic pour la ruche %(r)s après %(n)s questions.") % {
            "r": ruche.code_ruche, "n": len(etat["reponses"]) + len(etat["inconnus"])},
        _("**%(m)s** est le plus probable (%(p)s), niveau de risque **%(r)s**.") % {
            "m": _nom(analyse.maladie_predite), "p": f"{analyse.confiance_maladie:.0%}",
            "r": LIBELLES_RISQUE.get(analyse.risque_predit, analyse.risque_predit)},
    ]
    if expl:
        messages.append(_("Ce qui a pesé pour le risque : %(l)s.") % {"l": ", ".join(_(e["libelle"]).lower() for e in expl)})
    if fiche and fiche.get("a_signaler"):
        messages.append(_("Attention : %(m)s est une maladie à signaler aux services vétérinaires.") % {"m": fiche["nom"]})
    if fiche:
        messages.append(_("Premier geste conseillé : %(g)s.") % {"g": fiche["conduite"][0].rstrip(".")})
    liens = [{"label": _("Voir le diagnostic complet"), "url": reverse("suivi_sanitaire:resultat_ia", args=[analyse.pk])},
             {"label": _("Créer le suivi"), "url": reverse("suivi_sanitaire:ajouter") + f"?analyse={analyse.pk}"}]
    if fiche:
        liens.append({"label": _("Fiche : %(m)s") % {"m": fiche["nom"]}, "url": reverse("suivi_sanitaire:atlas") + f"#{fiche['slug']}"})
    barres = [{"label": _nom(m), "pct": round(p * 100)} for m, p in analyse.top3]
    return _reponse(messages, liens=liens, barres=barres, boutons=[{"label": _("Menu"), "valeur": "menu"}])


def _demarrer_diagnostic(texte_norm, session):
    from rucheapp.models import Ruche

    ruches = list(Ruche.objects.order_by("code_ruche"))
    if not ruches:
        return _reponse([_("Aucune ruche n'est encore enregistrée. Ajoutez d'abord une ruche dans la gestion des ruches.")])
    session["etat"] = {"mode": "diag", "etape": "ruche", "ruche": None, "reponses": {}, "inconnus": [],
                       "question": None, "photo_tmp": None, "proba_varroa": None}
    trouvee = next((r for r in ruches if _normaliser(r.code_ruche).replace("-", "") in texte_norm.replace("-", "")), None)
    if trouvee:
        return _choisir_ruche(trouvee.pk, session)
    return _reponse([_("D'accord, on va diagnostiquer une ruche ensemble. Laquelle ?")],
                    boutons=[{"label": r.code_ruche, "valeur": f"ruche:{r.pk}"} for r in ruches[:10]]
                    + [{"label": _("Annuler"), "valeur": "annuler"}])


def _choisir_ruche(pk, session):
    from rucheapp.models import Ruche

    ruche = Ruche.objects.filter(pk=pk).first()
    etat = session.get("etat") or {}
    if not ruche or etat.get("mode") != "diag":
        return _reponse([_("Je n'ai pas trouvé cette ruche.")], boutons=MENU)
    etat["ruche"] = ruche.pk
    etat["etape"] = "photo"
    session["etat"] = etat
    return _reponse(
        [_("Ruche %(r)s, c'est noté. Avez-vous une photo rapprochée d'une abeille de cette ruche ? "
           "Envoyez-la avec le bouton photo, ou passez cette étape.") % {"r": ruche.code_ruche}],
        boutons=[{"label": _("Passer la photo"), "valeur": "photo:passer"}, {"label": _("Annuler"), "valeur": "annuler"}],
        attente_photo=True,
    )


def _commencer_questions(session, message_photo=None):
    from rucheapp.models import Ruche

    from .contexte import contexte_ruche

    etat = session["etat"]
    etat["etape"] = "questions"
    contexte = contexte_ruche(Ruche.objects.get(pk=etat["ruche"]))
    if etat.get("proba_varroa") is not None:
        contexte.update(photo_dispo=1.0, proba_varroa=float(etat["proba_varroa"]))
    q = _poser_question(etat, contexte)
    session["etat"] = etat
    intro = _("Je vais vous poser quelques questions. À chaque fois, je choisis celle qui m'apprend le plus.")
    q["messages"] = [m for m in [message_photo, intro] if m] + q["messages"]
    return q


def _repondre_question(reponse, session, stockage):
    from rucheapp.models import Ruche

    from .contexte import contexte_ruche

    etat = session["etat"]
    s = etat.get("question")
    if not s:
        return _commencer_questions(session)
    if reponse == "nsp":
        etat["inconnus"].append(s)
    else:
        etat["reponses"][s] = 1 if reponse == "oui" else 0
    etat["question"] = None
    contexte = contexte_ruche(Ruche.objects.get(pk=etat["ruche"]))
    if etat.get("proba_varroa") is not None:
        contexte.update(photo_dispo=1.0, proba_varroa=float(etat["proba_varroa"]))
    q = _poser_question(etat, contexte)
    session["etat"] = etat
    if q:
        return q
    resultat = _conclure(etat, stockage)
    session["etat"] = None
    return resultat


# ===========================================================================
# 2. Photo
# ===========================================================================
def recevoir_photo(fichier, session, stockage):
    """Photo envoyée dans la discussion : pendant un diagnostic (étape photo) ou seule."""
    resultat = moteur.analyser_photo(fichier)
    fichier.seek(0)
    etat = session.get("etat") or {}
    if resultat["statut"] == "modele_absent":
        texte = _("Le modèle photo n'est pas encore installé : je ne peux pas analyser la photo.")
    elif resultat["statut"] == "non_exploitable":
        texte = _(resultat["message"])
    else:
        texte = _("Probabilité de varroa sur l'abeille : **%(p)s**. %(m)s") % {"p": f"{resultat['proba_varroa']:.0%}", "m": _(resultat["message"])}
    image = _image_data_url(resultat["carte"]) if resultat.get("carte") is not None else None

    if etat.get("mode") == "diag" and etat.get("etape") == "photo":
        if resultat["statut"] in ("analysee", "incertaine"):
            etat["proba_varroa"] = resultat["proba_varroa"]
        etat["photo_tmp"] = stockage.garder(fichier)
        session["etat"] = etat
        r = _commencer_questions(session, message_photo=texte)
        r["image"] = image
        return r
    return _reponse([texte, _("Pour un diagnostic complet de la ruche (photo + symptômes), choisissez « Diagnostiquer une ruche ».")
                     if resultat["statut"] in ("analysee", "incertaine") else ""],
                    image=image, boutons=MENU[:1] + [{"label": _("Menu"), "valeur": "menu"}])


# ===========================================================================
# 3. Atlas des maladies
# ===========================================================================
def _repondre_maladie(fiche, t):
    from django.urls import reverse

    lien = [{"label": _("Fiche complète : %(m)s") % {"m": fiche["nom"]}, "url": reverse("suivi_sanitaire:atlas") + f"#{fiche['slug']}"}]
    if _contient(t, ["trait", "soign", "que faire", "conduite", "lutter", "guerir", "elimin", "treat", "cure", "what to do",
                     "علاج", "عالج", "ماذا افعل"]):
        titre, points = _("Que faire contre %(m)s :") % {"m": fiche["nom"].lower()}, fiche["conduite"]
    elif _contient(t, ["preven", "eviter", "proteg", "avoid", "وقاية", "الوقاية", "تجنب"]):
        titre, points = _("Pour prévenir %(m)s :") % {"m": fiche["nom"].lower()}, fiche["prevention"]
    elif _contient(t, ["symptom", "reconnai", "signe", "voir", "detect", "sign", "recogni", "أعراض", "اعراض", "علامات"]):
        titre, points = _("Les signes de %(m)s :") % {"m": fiche["nom"].lower()}, fiche["symptomes"]
    else:
        messages = [f"**{fiche['nom']}** (*{fiche['nom_scientifique']}*) : {fiche['resume']}",
                    _("Gravité %(g)s/5.") % {"g": fiche["gravite"]} + (" " + _("Maladie à signaler aux services vétérinaires.") if fiche["a_signaler"] else "")]
        return _reponse(messages, liens=lien, boutons=[
            {"label": _("Les signes"), "valeur": f"Quels sont les symptômes de {fiche['nom_fr']} ?"},
            {"label": _("Que faire ?"), "valeur": f"Comment traiter {fiche['nom_fr']} ?"},
            {"label": _("Prévention"), "valeur": f"Comment prévenir {fiche['nom_fr']} ?"}])
    return _reponse([titre] + [f"• {p}" for p in points], liens=lien,
                    boutons=[{"label": _("Une autre maladie"), "valeur": "maladies"}, {"label": _("Menu"), "valeur": "menu"}])


def _liste_maladies():
    return _reponse([_("Je connais les 8 maladies de l'atlas. Laquelle vous intéresse ? Vous pouvez aussi écrire votre question, "
                       "par exemple « comment traiter la nosémose ? ».")],
                    boutons=[{"label": _(m["nom"]), "valeur": f"Parle-moi de {m['nom']}"} for m in MALADIES])


# ===========================================================================
# 4. Ruches à surveiller
# ===========================================================================
def ruches_a_surveiller(aujourd_hui=None, limite=3):
    """[(ruche, score, [raisons])] classées par urgence, à partir des suivis et des analyses IA."""
    from rucheapp.models import Ruche

    from ..models import AnalyseIA, EtatSante, NiveauRisque, SuiviSanitaire

    aujourd_hui = aujourd_hui or date.today()
    classement = []
    for ruche in Ruche.objects.all():
        dernier = SuiviSanitaire.objects.filter(ruche=ruche, date_suivi__lte=aujourd_hui).order_by("-date_suivi", "-id_suivi").first()
        score, raisons = 0.0, []
        if dernier is None:
            score += 2
            raisons.append(_("aucun suivi enregistré"))
        else:
            if dernier.niveau_risque == NiveauRisque.ELEVE:
                score += 4
                raisons.append(_("dernier risque Élevé"))
            elif dernier.niveau_risque == NiveauRisque.MOYEN:
                score += 1.5
                raisons.append(_("dernier risque Moyen"))
            if dernier.etat_sante == EtatSante.CRITIQUE:
                score += 3
                raisons.append(_("état Critique"))
            if dernier.date_prochain_controle and dernier.date_prochain_controle < aujourd_hui:
                retard = (aujourd_hui - dernier.date_prochain_controle).days
                score += 2 + min(retard, 30) / 10
                raisons.append(ngettext("contrôle en retard de %(n)s jour", "contrôle en retard de %(n)s jours", retard) % {"n": retard})
            age = (aujourd_hui - dernier.date_suivi).days
            if age > 30:
                score += 1
                raisons.append(_("dernier contrôle il y a %(n)s jours") % {"n": age})
        derniere_ia = AnalyseIA.objects.filter(ruche=ruche, suivi__isnull=True).first()
        if derniere_ia and derniere_ia.risque_predit == NiveauRisque.ELEVE:
            score += 2
            raisons.append(_("diagnostic IA récent à risque Élevé, non encore validé"))
        if not ruche.presence_reine:
            score += 2
            raisons.append(_("reine absente"))
        if score > 0:
            classement.append((ruche, score, raisons))
    classement.sort(key=lambda c: -c[1])
    return classement[:limite]


def _priorites():
    from django.urls import reverse

    classement = ruches_a_surveiller()
    if not classement:
        return _reponse([_("Bonne nouvelle : aucune ruche ne demande d'attention particulière pour l'instant.")],
                        boutons=[{"label": _("Menu"), "valeur": "menu"}])
    messages = [_("Voici les ruches à contrôler en priorité :")]
    for i, (ruche, _score, raisons) in enumerate(classement, start=1):
        messages.append(f"{i}. **{ruche.code_ruche}** : " + ", ".join(str(r) for r in raisons) + ".")
    premiere = classement[0][0]
    return _reponse(messages, liens=[
        {"label": _("Diagnostiquer %(r)s") % {"r": premiere.code_ruche}, "url": reverse("suivi_sanitaire:diagnostic_ia") + f"?ruche={premiere.pk}"},
        {"label": _("Nouveau suivi pour %(r)s") % {"r": premiere.code_ruche}, "url": reverse("suivi_sanitaire:ajouter") + f"?ruche={premiere.pk}"},
    ], boutons=[{"label": _("Diagnostic guidé de %(r)s") % {"r": premiere.code_ruche}, "valeur": f"diagnostic {premiere.code_ruche}"},
                {"label": _("Menu"), "valeur": "menu"}])


# ===========================================================================
# Aiguillage
# ===========================================================================
def accueil():
    return _reponse([_("Bzz ! Je suis Butineuse, l'abeille du suivi sanitaire. Je peux diagnostiquer une ruche en vous posant "
                       "quelques questions, analyser une photo d'abeille, répondre sur les maladies ou vous dire quelles "
                       "ruches surveiller.")], boutons=MENU)


def repondre(message, session, stockage):
    """message : texte saisi ou valeur d'un bouton. session : dict (copie de request.session['butineuse'])."""
    texte = (message or "").strip()
    t = _normaliser(texte)
    etat = session.get("etat") or {}

    # --- commandes qui marchent partout ---
    if t in ("annuler", "stop", "arreter", "recommencer", "quitter", "cancel", "الغاء", "إلغاء", "توقف"):
        stockage.supprimer(etat.get("photo_tmp"))
        session["etat"] = None
        return _reponse([_("C'est annulé. Que voulez-vous faire ?")], boutons=MENU)
    if t in ("menu", "aide", "help", "") or _contient(t, ["bonjour", "salut", "bonsoir", "coucou", "que sais-tu", "que sais tu",
                                                         "hello", "hi ", "مرحبا", "السلام", "مساعدة"]):
        if etat.get("mode") == "diag" and t not in ("menu", "aide", "help"):
            pass
        else:
            return accueil()

    # --- diagnostic en cours ---
    if etat.get("mode") == "diag":
        if t.startswith("ruche:") and t[6:].isdigit():
            return _choisir_ruche(int(t[6:]), session)
        if etat.get("etape") == "ruche":
            return _demarrer_diagnostic(t, session)
        if etat.get("etape") == "photo":
            if t in ("photo:passer", "passer", "non", "pas de photo"):
                return _commencer_questions(session)
            return _reponse([_("Envoyez une photo avec le bouton photo, ou passez cette étape.")],
                            boutons=[{"label": _("Passer la photo"), "valeur": "photo:passer"}], attente_photo=True)
        if etat.get("etape") == "questions":
            for valeur, mots in (("oui", ("rep:oui", "oui", "o", "yes", "y", "ouais", "si", "نعم", "ايه", "اي")),
                                 ("non", ("rep:non", "non", "n", "no", "pas du tout", "لا")),
                                 ("nsp", ("rep:nsp", "je ne sais pas", "sais pas", "nsp", "?", "i don't know", "dont know",
                                          "don't know", "لا أعرف", "لا اعرف", "ما نعرفش"))):
                if t in mots:
                    return _repondre_question(valeur, session, stockage)
            return _reponse([_("Répondez par Oui, Non ou Je ne sais pas (ou « annuler » pour arrêter).")],
                            boutons=[{"label": _("Oui"), "valeur": "rep:oui"}, {"label": _("Non"), "valeur": "rep:non"},
                                     {"label": _("Je ne sais pas"), "valeur": "rep:nsp"}])

    # --- intentions ---
    if _contient(t, ["priorit", "surveill", "quelle ruche", "mes ruches", "urgent", "en retard", "controler en premier",
                     "which hive", "my hives", "watch", "overdue", "أولوية", "اولوية", "مراقبة", "خلاياي", "متأخر"]):
        return _priorites()
    if t == "photo" or _contient(t, ["analyser une photo", "envoyer une photo", "picture", "صورة"]):
        return _reponse([_("Envoyez une photo rapprochée et nette d'une seule abeille avec le bouton photo : "
                           "je vous dirai si du varroa est visible.")], attente_photo=True)
    fiche = trouver_maladie(t)
    if fiche is None:           # noms anglais et arabes des maladies
        slug = next((sl for mot, sl in SYNONYMES if mot in t), None)
        fiche = fiche_par_slug(slug) if slug else None
    if fiche is None:
        for m in MALADIES:      # mots du nom pris séparément (« plâtré », « coléoptère », « frelon »…)
            mots = [w for w in _normaliser(m["nom"]).split() if len(w) > 5]
            if any(w in t for w in mots):
                fiche = m
                break
    if fiche:
        return _repondre_maladie(fiche_par_slug(fiche["slug"]), t)
    if t == "maladies" or _contient(t, ["quelles maladies", "liste des maladies", "les maladies", "maladie",
                                        "disease", "مرض", "امراض", "أمراض"]):
        return _liste_maladies()
    if t.startswith("diagnostic") or _contient(t, ["diagnost", "malade", "va mal", "probleme", "analyser ma ruche",
                                                   "symptome", "bizarre", "inquiet", "sick", "problem",
                                                   "symptom", "تشخيص", "مريضة", "مريض", "مشكلة"]):
        return _demarrer_diagnostic(t, session)
    return _reponse([_("Je n'ai pas bien compris. Je sais faire ces quatre choses :")], boutons=MENU)
