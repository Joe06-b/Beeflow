# Métier IA — Suivi sanitaire (BeeFlow)

Diagnostic d'une ruche à partir d'une **photo d'abeille** et des **symptômes observés** :
maladie la plus probable (8 maladies de l'atlas + « aucune ») et **niveau de risque** (Faible / Moyen / Élevé), avec l'explication.

## Les deux modèles

| | Modèle 1 — photo | Modèle 2 — maladie + risque |
|---|---|---|
| Entrée | Photo d'une abeille | 16 symptômes cochés + résultat du modèle 1 + ruche (reine, colonie, âge) + zone (saison, température, humidité) + historique (suivis critiques, contrôle en retard, traitement récent) = 29 caractéristiques |
| Sortie | P(varroa) + carte des zones décisives | Top 3 des maladies + niveau de risque + indices qui ont pesé |
| Données | **Réelles** : VarroaDataset (TU Wien, 13 509 images, Zenodo 10.5281/zenodo.4085043) | **Synthétiques** (simulation à variable cachée, `ia/generateur.py`) + **vrais suivis validés** par les apiculteurs |
| Modèles comparés | MobileNetV3-Large vs EfficientNet-B0 (*transfer learning*, PyTorch) | Régression logistique vs Random Forest vs Réseau de neurones MLP (scikit-learn) |
| Où l'entraîner | `notebooks/1_varroa_photo.ipynb` sur **Google Colab (GPU)** | `notebooks/2_maladie_risque.ipynb` ou `python manage.py entrainer_ia` |
| Fichiers | `ia/modeles/varroa.onnx` + `varroa_meta.json` (**à ajouter après Colab**) | `ia/modeles/maladie.onnx`, `risque.onnx`, `modele2_meta.json` (**déjà livrés**) |

Résultats actuels du modèle 2 (test, données simulées) : maladie F1-macro 0,644, **top-3 = 0,90** ; risque F1-macro 0,714, accuracy 0,734.

Dans Django, les deux modèles tournent avec **onnxruntime** (déjà dans le `.venv` de l'équipe) : pas besoin de TensorFlow ni de PyTorch sur le serveur.

## Installation (une fois)

```bash
python manage.py migrate SuiviSanitaireApp        # crée la table analyse_ia
python manage.py runserver
```
Puis : *Suivi sanitaire → Diagnostic IA* (`/suivis/diagnostic-ia/`).
Sans `varroa.onnx`, le diagnostic fonctionne quand même, avec les symptômes seulement (la photo est gardée mais pas analysée).

### Installer le modèle photo
1. Ouvrir `notebooks/1_varroa_photo.ipynb` dans Google Colab → *Exécution › Modifier le type d'exécution › GPU* → *Tout exécuter* (25 à 40 min).
2. Copier les 2 fichiers téléchargés (`varroa.onnx`, `varroa_meta.json`) dans `SuiviSanitaireApp/ia/modeles/`.
3. Redémarrer le serveur.

### Ré-entraîner le modèle 2 avec les vrais suivis (boucle de feedback)
```bash
pip install -r SuiviSanitaireApp/requirements-ia.txt
python manage.py entrainer_ia
```
Chaque diagnostic IA transformé en suivi (bouton *Créer le suivi avec ce diagnostic*) devient un exemple réel :
la maladie et le risque **validés ou corrigés par l'apiculteur** sont les étiquettes (poids × 5 par rapport aux données simulées).

## Parcours
1. **Front office** `/suivis/diagnostic-ia/` : ruche, photo (facultative), symptômes, observation.
2. **Résultat** `/suivis/diagnostic-ia/<n>/` : maladie probable (top 3), photo + carte des zones, risque, explications, fiche de l'atlas.
3. **Créer le suivi** : formulaire du suivi pré-rempli (maladie, symptômes, risque, état) ; l'analyse est liée au suivi enregistré.
4. **Back office** `/dashboard/suivis/analyses-ia/` : nombre de diagnostics, **taux d'accord apiculteur / IA**, métriques des modèles, liste et suppression des analyses.

## Fichiers ajoutés ou modifiés (uniquement dans le module Suivi sanitaire)
```
SuiviSanitaireApp/ia/              catalogue.py, generateur.py, entrainement.py, moteur.py, contexte.py, service.py, modeles/
SuiviSanitaireApp/notebooks/       1_varroa_photo.ipynb (Colab), 2_maladie_risque.ipynb (exécuté)
SuiviSanitaireApp/management/commands/entrainer_ia.py
SuiviSanitaireApp/views_ia.py, tests_ia.py, requirements-ia.txt, README_IA.md
SuiviSanitaireApp/migrations/0003_analyse_ia.py
SuiviSanitaireApp/models.py        + AnalyseIA, StatutPhoto
SuiviSanitaireApp/forms.py         + DiagnosticIAForm
SuiviSanitaireApp/views.py         ajouter_suivi (pré-remplissage + lien), detail_suivi (analyse d'origine)
SuiviSanitaireApp/views_backoffice.py, urls.py, urls_backoffice.py, admin.py
templates/frontoffice/suivi_sanitaire/  diagnostic_ia.html, resultat_ia.html, _explication_ia.html (+ boutons dans liste, détail, formulaire)
templates/backoffice/suivi_sanitaire/   analyses_ia.html (+ onglet dans _onglets.html)
static/css/diagnostic_ia.css, static/js/diagnostic_ia.js
```
Les modules des autres membres (rucheapp, environnementapp, UtilisateursApp, StocksApp, ProduitApp) et la configuration du projet (`BeeFlow/settings.py`, `BeeFlow/urls.py`) ne sont **pas modifiés** : la Ruche et l'Environnement sont seulement **lus**.

## Tests
```bash
python manage.py test SuiviSanitaireApp.tests_ia
```

## Limites à présenter honnêtement
- Modèle 1 : images d'entraînement prises dans un dispositif contrôlé → une photo de téléphone peut donner de moins bons résultats. Conseil : photo rapprochée d'une seule abeille.
- Modèle 2 : performances mesurées sur des données **simulées** ; la vraie précision se lit dans le **taux d'accord** du back office, qui monte avec les suivis validés.
- Aide à la décision : les maladies à déclaration obligatoire relèvent des services vétérinaires.

## Butineuse, l'abeille assistante (front office)
Une abeille en bas à droite des pages du Suivi sanitaire. Elle fonctionne **sans LLM, sans Internet et sans clé d'API** : tout vient des modèles et des données du projet.

| Fonction | Exemple | Ce qu'il y a derrière |
|---|---|---|
| Diagnostic guidé | « ma ruche R-001 va mal » → 4 à 8 questions oui/non → maladie + risque + liens | **Questionnement actif par gain d'information** : à chaque tour, la question qui réduit le plus l'entropie de Shannon de la croyance sur la maladie (règle de Bayes, a priori = modèle 2 sur le contexte de la ruche). Conclusion = analyse complète (modèles 1 et 2), enregistrée comme un diagnostic IA. |
| Photo | envoyer une photo dans la discussion | Modèle 1 (varroa) + carte des zones |
| Questions sur les maladies | « comment traiter la nosémose ? » | Atlas `maladies.py` (rien d'inventé) |
| Ruches à surveiller | « quelles ruches surveiller ? » | Suivis : contrôles en retard, risque élevé, état critique, reine absente, diagnostic IA non validé |

Fichiers : `ia/butineuse.py`, `views_butineuse.py` (`/suivis/butineuse/`), `templates/frontoffice/suivi_sanitaire/_butineuse.html` et `_butineuse_abeille.html`, `static/css/butineuse.css`, `static/js/butineuse.js`, `tests_butineuse.py`.
Validation : un apiculteur simulé répond aux questions pour chacune des 9 situations (8 maladies + aucune) → **9/9 trouvées en 4 à 8 questions** (`python manage.py test SuiviSanitaireApp.tests_butineuse`).
