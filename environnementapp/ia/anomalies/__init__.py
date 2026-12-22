"""US 5.11 — Détection intelligente des anomalies environnementales.

Chaîne de traitement (chaque étape dans son propre module) :
    ingestion_era5        séries horaires ERA5-Land / ERA5 -> jours (P1)
    reference_saisonniere normales saisonnières robustes, centiles (P2)
    variables             variables du modèle (écarts saisonniers) (P3)
    modele_if             Isolation Forest par cellule, évaluation (P3)
    detection             scores, épisodes, exécutions (P4)
    explication           contributions et texte fidèle aux calculs (P4)
    decisions             validation humaine tracée (P5)
    controle_saisies      contrôles des relevés saisis, SÉPARÉS du ML (P7)
    suivi                 suivi des modèles et recalibrage proposé (P8)

Règles : une anomalie est une situation INHABITUELLE, pas un danger ; rien
ici ne lit ni n'écrit les évaluations de l'US 5.10 ; aucun modèle n'est
adopté, réentraîné ou remplacé automatiquement.
"""
