# Intégration future de capteurs (US 5.11 — P8)

**État actuel : aucun capteur n'est connecté à BeeFlow.** Aucune donnée de
capteur n'existe dans la base et aucune n'est simulée. Ce document décrit
seulement ce qui est déjà prévu dans le modèle de données et ce qu'il faudra
ajouter le jour où des capteurs réels existeront.

## Déjà en place

- `FamilleAnomalie.CAPTEUR`, `TypeDonnees.CAPTEUR` et
  `SourceObservation.CAPTEUR` existent ; une contrainte SQL impose qu'une
  anomalie de famille « capteur » ait le type et la source « capteur ».
- Les écrans (filtres, fiches, décisions humaines) gèrent déjà cette famille ;
  elle n'apparaît simplement jamais faute de données.
- `ExecutionDetection`, `DecisionAnomalie` et `JournalModeleIA` sont
  génériques : ils serviront tels quels.

## À construire quand des capteurs réels existeront

1. **Stockage des mesures** : une table de séries de capteur (identifiant du
   capteur, zone, rucher éventuel, variable, unité, horodatage UTC, valeur,
   indicateur de qualité). Jamais d'écriture dans `Environnement`.
2. **Contrôles de qualité par règles** (comme P7) : bornes physiques, valeurs
   figées (capteur bloqué), sauts, trous de transmission, dérive lente par
   rapport à la réanalyse de la même cellule.
3. **Apprentissage** uniquement quand l'historique le permet : au moins une
   année complète par capteur (cycle saisonnier) avant d'entraîner un
   candidat ; même gouvernance que les modèles météo (candidat → évaluation →
   adoption explicite, snapshot + SHA-256, suivi des décisions).
4. **Explications** : comparer chaque mesure avec la réanalyse du jour et
   avec l'historique du capteur ; ne jamais conclure à un danger.

## Ce qui ne sera jamais fait

- Inventer des mesures, des capteurs ou des étiquettes pour « tester » en
  production.
- Corriger automatiquement une mesure.
- Mélanger les anomalies de capteur avec les alertes de danger de l'US 5.10.
