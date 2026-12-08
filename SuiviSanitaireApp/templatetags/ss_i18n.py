"""Filtres du module Suivi sanitaire liés à la langue."""
from django import template
from django.utils.translation import get_language

register = template.Library()


@register.filter
def ss_pluriel(valeur, suffixe="s"):
    """Comme |pluralize, mais sans « s » en arabe (le pluriel arabe ne se forme pas en ajoutant une lettre)."""
    if (get_language() or "fr").startswith("ar"):
        return ""
    try:
        return suffixe if float(valeur) != 1 else ""
    except (TypeError, ValueError):
        return ""


@register.filter
def ss_maladie(texte):
    """Nom de maladie enregistré dans un suivi, affiché dans la langue active."""
    from ..maladies import nom_affiche
    return nom_affiche(texte) if texte else texte


# Textes des scripts 3D / Évolution (evolution.js, evolution3d.js, bee3d.js).
# Ils sont traduits ici et envoyés à la page ; les scripts les lisent avec ssJ("texte").
JS_TEXTES = [
    "Critique", "Moyen", "Bon", "Traitement", "Couvain atteint", "Abeilles atteintes", "Pression des frelons",
    "S%(n)s", "Semaine %(n)s", "Semaine %(t)s sur %(s)s", "au départ", "%(d)s %% depuis le départ",
    ", après traitement", "Action en semaine %(n)s", "Moment idéal pour agir",
    "Passez en « Avec traitement » pour voir la différence.", "Lancer l'évolution", "Mettre en pause",
    "Sans traitement", "Avec traitement", "%(l)s : %(n)s abeilles",
    "Miel", "Pollen", "Couvain operculé", "Jeune larve", "Cellule vide", "Cire neuve", "Opercule percé",
    "Opercule affaissé, percé", "Larve tordue, jaunie", "Larve momifiée", "Galeries de larves", "Miel qui fermente",
    "Coléoptère", "Cire neuve (après transvasement)", "Varroa sur une abeille", "Abeille aux ailes froissées",
    "Traces de diarrhée", "Frelon asiatique",
    "touchée", "Où la maladie frappe", "Parties touchées :", ", ",
    "Cliquez sur un point doré de l'abeille, ou choisissez une partie dans la liste. Les points rouges sont les parties touchées.",
    "Partie touchée par la maladie", "Partie de l'abeille", "À surveiller :", "Avec la maladie",
    "Abeille saine : rien d'anormal ici", "%(p)s (partie touchée)",
    "La vue <strong>Évolution dans la ruche</strong> arrive à la prochaine étape.",
]


@register.simple_tag
def ss_textes_js():
    """Dictionnaire {texte français: traduction} pour les scripts, prêt à poser dans un <script>."""
    import json

    from django.utils.safestring import mark_safe
    from django.utils.translation import gettext
    donnees = {t: gettext(t) for t in JS_TEXTES}
    texte = json.dumps(donnees, ensure_ascii=False)
    for a, b in (("<", "\\u003c"), (">", "\\u003e"), ("&", "\\u0026"), (" ", "\\u2028"), (" ", "\\u2029")):
        texte = texte.replace(a, b)
    return mark_safe(texte)
