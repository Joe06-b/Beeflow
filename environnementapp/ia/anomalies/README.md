# US 5.11 — Détection des anomalies environnementales

Une **anomalie** est une situation *inhabituelle* pour la saison ou pour la
zone. Ce n'est jamais une alerte de danger : les alertes 72 h (US 5.10),
l'évaluation des zones et la carte de synthèse ne lisent pas les anomalies et
ne sont pas modifiées par elles.

## Pipeline météorologique (apprentissage automatique)

| Étape | Module | Ce qui est fait réellement |
|---|---|---|
| P1 Import | `ingestion_era5.py`, commande `importer_series_climat` | API archive Open-Meteo. **ERA5-Land** (≈ 9 km) pour la température et l'humidité ; **ERA5** (≈ 25 km) en repli pour les précipitations et le vent, qu'ERA5-Land ne fournit pas pour ces cellules (vérifié par une sonde d'un jour, variable par variable). Unités contrôlées dans la réponse (°C, %, mm, km/h) ; import refusé sinon. Agrégation horaire → journalière en heure locale (≥ 20 h valides, 24 h pour un cumul de pluie). Trous et complétude enregistrés, jamais comblés. Reprises réseau (429, 5xx, erreurs de connexion). Une série identique n'est jamais importée deux fois. Données compressées + SHA-256. |
| P2 Références | `reference_saisonniere.py` | Par jour de l'année (fenêtre ± 15 jours, 29 février rattaché au 28) : médiane, MAD (× 1,4826), centiles 0–100. Pluie traitée de façon asymétrique (part de jours secs, rang parmi les jours pluvieux). Apprises uniquement sur les années d'apprentissage. Servent au prétraitement (écarts robustes) et aux explications. |
| P3 Modèle | `variables.py`, `modele_if.py`, commande `entrainer_modele_anomalies` | Un **Isolation Forest** (scikit-learn, 200 arbres, graine 511) par cellule. 15 années : les 3 dernières ne servent **jamais** à l'apprentissage (découpage chronologique), elles servent à l'évaluation. Seuils = centiles 99 / 99,7 / 99,9 des scores d'apprentissage. Évaluation : taux de jours signalés, rappel et AUC sur des anomalies synthétiques **injectées en mémoire** (jamais enregistrées), comparaison avec LOF, enveloppe elliptique et écart saisonnier univarié, stabilité selon la graine. Snapshot des données d'apprentissage + SHA-256, fichier joblib + SHA-256, versions des bibliothèques, scores de contrôle (reproductibilité vérifiable). Refus explicite si moins de 8 années ou complétude < 95 %. Le modèle est toujours **candidat**. |
| Gouvernance | `decisions.py`, back-office « Modèles et suivi » | Adoption, rejet (commentaire obligatoire), désactivation : uniquement par un administrateur, journalisés (`JournalModeleIA`). Un seul modèle actif par cellule. |
| P4 Détection | `detection.py`, `explication.py`, commande `detecter_anomalies_environnement` | Modèle **adopté** uniquement. Fenêtre des 120 derniers jours disponibles (réanalyse : 5 jours de décalage). Jours consécutifs signalés regroupés en épisodes ; pas de doublon ; un épisode qui en prolonge un autre y est relié. Contributions par variable calculées par le modèle (ablation : la variable est ramenée à sa normale saisonnière, la baisse du score est mesurée). Explication générée à partir des seuls nombres calculés. Groq peut **reformuler** (option) : la reformulation est rejetée si elle ajoute un nombre, perd le score, ou parle de danger. Sans Groq, tout fonctionne. |
| P5/P6 Interfaces | `views_anomalies.py` | Front-office (consultation) et back-office (décisions humaines tracées : Nouvelle, Confirmée, Artefact, Non vérifiable, Traitée ; rejet = commentaire obligatoire). |
| P8 Suivi | `suivi.py` | Précision et faux positifs **observés** (décisions humaines), taux de signalement en production (jours distincts) comparé à l'évaluation. Propositions seulement (relever le seuil, dérive) ; une version recalibrée est créée comme **candidate** sur action explicite. Aucun réentraînement automatique. |

## Relevés saisis (P7) — sans apprentissage automatique

`controle_saisies.py`, commande `controler_saisies_environnement`. Chaque zone
n'a qu'un relevé courant ; un historique (`ReleveZone`) commence à être
constitué à partir de l'US 5.11. Il est trop court pour apprendre quoi que ce
soit : les contrôles sont donc des **règles explicites** (bornes, valeurs
suspectes, incohérences entre champs, date future, variation brusque) et une
**comparaison avec la réanalyse du même jour** dans la cellule de la zone.
Aucune saisie n'est jamais corrigée.

## Limites connues

- Réanalyse = données passées reconstituées sur une maille de 9 à 25 km, pas
  une observation locale ; disponible avec 5 jours de décalage.
- Le modèle détecte ce qui est *rare* dans l'historique de la cellule ; il ne
  sait pas si c'est nuisible pour les abeilles.
- Les métriques d'évaluation reposent sur des anomalies synthétiques : elles
  mesurent la sensibilité du modèle, pas sa justesse sur de vrais évènements.
  La précision réelle n'est connue qu'à travers les décisions humaines (P8).
- Le texte reformulé par Groq (option) n'est pas traduit en arabe ; le texte
  automatique l'est.
