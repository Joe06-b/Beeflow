"""P5 — Décisions humaines tracées (anomalies et modèles).

- Une décision change le statut d'une anomalie ET ajoute une ligne
  DecisionAnomalie (date, auteur, commentaire) dans la même transaction.
- Un rejet (artefact) exige un commentaire.
- Un modèle n'est adopté, rejeté ou désactivé que par une action explicite de
  l'administrateur ; l'adoption vérifie l'intégrité du snapshot et du fichier.
"""

from django.db import transaction

from ...models import (
    ActionModele,
    AnomalieEnvironnementale,
    DecisionAnomalie,
    DecisionModele,
    JournalModeleIA,
    ModeleIA,
    SnapshotAltereError,
    StatutAnomalie,
    TypeModeleIA,
    empreinte_octets,
)

STATUTS_EXIGEANT_COMMENTAIRE = {StatutAnomalie.ARTEFACT}


class DecisionRefusee(Exception):
    """Décision impossible (message destiné à l'utilisateur)."""


def _auteur(utilisateur):
    if utilisateur is None:
        return ""
    return getattr(utilisateur, "get_username", lambda: str(utilisateur))() or str(utilisateur)


def changer_statut(anomalie, nouveau_statut, utilisateur, commentaire=""):
    commentaire = (commentaire or "").strip()
    auteur = _auteur(utilisateur)
    if nouveau_statut not in StatutAnomalie.values:
        raise DecisionRefusee("Statut inconnu.")
    if not auteur:
        raise DecisionRefusee("Auteur de la décision inconnu.")
    if nouveau_statut in STATUTS_EXIGEANT_COMMENTAIRE and not commentaire:
        raise DecisionRefusee("Un rejet (artefact) doit être justifié par un commentaire.")
    with transaction.atomic():
        actuelle = AnomalieEnvironnementale.objects.select_for_update().get(pk=anomalie.pk)
        if actuelle.statut == nouveau_statut:
            raise DecisionRefusee("L'anomalie a déjà ce statut.")
        DecisionAnomalie.objects.create(
            anomalie=actuelle, ancien_statut=actuelle.statut,
            nouveau_statut=nouveau_statut, auteur=auteur[:150], commentaire=commentaire,
        )
        actuelle.statut = nouveau_statut
        actuelle.save(update_fields=["statut"])
    anomalie.statut = nouveau_statut
    return actuelle


def _verifier_integrite(modele):
    complet = ModeleIA.objects.get(pk=modele.pk)
    if not complet.snapshot_integre():
        raise DecisionRefusee("Snapshot des données d'apprentissage altéré : adoption refusée.")
    if complet.fichier is None or empreinte_octets(complet.fichier) != complet.empreinte_fichier:
        raise DecisionRefusee("Fichier du modèle absent ou altéré : adoption refusée.")
    return complet


def adopter_modele(modele, utilisateur, commentaire=""):
    auteur = _auteur(utilisateur)
    if modele.type != TypeModeleIA.ISOLATION_FOREST:
        raise DecisionRefusee("Seuls les modèles de détection d'anomalies sont gérés ici.")
    if modele.decision != DecisionModele.CANDIDAT:
        raise DecisionRefusee("Seul un modèle candidat peut être adopté.")
    if not (modele.metriques or {}).get("evaluation", {}).get("disponible"):
        raise DecisionRefusee("Modèle non évalué : adoption refusée.")
    try:
        _verifier_integrite(modele)
    except SnapshotAltereError as exc:
        raise DecisionRefusee(str(exc))
    with transaction.atomic():
        anciens = ModeleIA.objects.select_for_update().filter(
            type=modele.type, cle_cellule=modele.cle_cellule, actif=True)
        for ancien in anciens:
            ancien.actif = False
            ancien.save(update_fields=["actif"])
            JournalModeleIA.objects.create(
                modele=ancien, action=ActionModele.DESACTIVATION, auteur=auteur,
                commentaire=f"Remplacé par la version {modele.version}.")
        modele.decision = DecisionModele.ADOPTE
        modele.actif = True
        modele.save(update_fields=["decision", "actif"])
        JournalModeleIA.objects.create(
            modele=modele, action=ActionModele.ADOPTION, auteur=auteur,
            commentaire=(commentaire or "").strip(),
            details={"recommandation": modele.metriques.get("evaluation", {}).get("recommandation")})
    return modele


def rejeter_modele(modele, utilisateur, commentaire):
    auteur = _auteur(utilisateur)
    commentaire = (commentaire or "").strip()
    if not commentaire:
        raise DecisionRefusee("Le rejet d'un modèle doit être justifié par un commentaire.")
    if modele.decision != DecisionModele.CANDIDAT:
        raise DecisionRefusee("Seul un modèle candidat peut être rejeté.")
    with transaction.atomic():
        modele.decision = DecisionModele.REJETE
        modele.save(update_fields=["decision"])
        JournalModeleIA.objects.create(modele=modele, action=ActionModele.REJET,
                                       auteur=auteur, commentaire=commentaire)
    return modele


def desactiver_modele(modele, utilisateur, commentaire=""):
    """Met un modèle adopté hors service (il reste adopté et consultable)."""
    auteur = _auteur(utilisateur)
    if not modele.actif:
        raise DecisionRefusee("Ce modèle n'est pas actif.")
    with transaction.atomic():
        modele.actif = False
        modele.save(update_fields=["actif"])
        JournalModeleIA.objects.create(modele=modele, action=ActionModele.DESACTIVATION,
                                       auteur=auteur, commentaire=(commentaire or "").strip())
    return modele
