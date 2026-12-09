"""
Classes unifiées du modèle BeeFlow AI Quality Inspector.

Chaque classe est marquée par sa SOURCE de données d'entraînement :
  - "reel"        : apprise sur des photographies réelles annotées (Kaggle « jarlids »)
  - "synthetique" : apprise uniquement sur des images générées (voir generate_synthetic.py)

Le rapport d'inspection utilise cette information : une détection d'une classe
synthétique n'est JAMAIS présentée comme un défaut confirmé (orange « à vérifier »).
"""

CLASSES = [
    # id, nom technique, libellé, zone, est_defaut, source
    (0, "couvercle_intact", "Couvercle intact", "couvercle", False, "reel"),
    (1, "couvercle_endommage", "Couvercle endommagé", "couvercle", True, "reel"),
    (2, "pot", "Pot / contenant", "pot", False, "synthetique"),
    (3, "etiquette", "Étiquette", "etiquette", False, "synthetique"),
    (4, "etiquette_mal_positionnee", "Étiquette mal positionnée", "etiquette", True, "synthetique"),
    (5, "etiquette_dechiree", "Étiquette déchirée / décollée", "etiquette", True, "synthetique"),
    (6, "etiquette_pliee", "Étiquette pliée", "etiquette", True, "synthetique"),
    (7, "pot_fissure", "Fissure du pot", "pot", True, "synthetique"),
    (8, "pot_salissure", "Salissure / coulure", "pot", True, "synthetique"),
    (9, "couvercle_mal_aligne", "Couvercle mal aligné", "couvercle", True, "synthetique"),
]

NOMS = [c[1] for c in CLASSES]
ID = {c[1]: c[0] for c in CLASSES}
