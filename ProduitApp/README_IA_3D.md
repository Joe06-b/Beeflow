# Module Produits · Inspecteur qualité IA BeeFlow, Studio de conception 3D et Galerie 3D des produits

Intégration limitée au module Produits : aucun fichier des autres gestions, ni settings, ni URLs globales,
ni layouts ou CSS/JS globaux ne sont modifiés. Interfaces dans la palette BeeFlow (miel, brun, cire), avec
le header et le footer d'origine. Accès depuis la liste et le détail des produits, et depuis le back-office :
voir **`INSTALLATION_IA_3D.md`**.

| Page | URL |
|---|---|
| Inspecteur qualité IA | `/produits/inspecteur-ia/` |
| Studio de conception 3D | `/produits/<id>/studio-3d/` |
| Galerie 3D des produits | `/produits/galerie-3d/` |
| Fiche imprimable | `/produits/<id>/fiche-3d/` (`?print=1` lance l'impression) |
| Export Word | `/produits/galerie-3d/export-word/` (`?ids=1,2` ou `?categorie=miel&q=thym`) |

## Inspecteur qualité IA · modèle

- **Architecture** : YOLO11n (Ultralytics) · détection d'objets · 10 classes · entrée 480×480 · ONNX. Transfer learning depuis YOLO11n pré-entraîné COCO, 9 époques, puis
  fine-tuning de 18 époques avec négatifs réels, sur CPU. Inférence Django via `onnxruntime`, modèle chargé
  une seule fois par processus, sans PyTorch en production.
- **Données** : Entraîné sur 118 photos réelles du dataset Kaggle « Product defects / jarlids » (couvercles intacts / endommagés, annotés par cadres) et 900 images synthétiques générées à partir des catégories du formulaire Produit (pot, étiquette et défauts associés). Les classes « couvercle intact / endommagé » sont apprises sur photos réelles ; les autres classes sont expérimentales tant qu'elles ne sont pas affinées avec des photos BeeFlow annotées.
- **Poids** : `ProduitApp/ml/weights/beeflow_inspector.onnx` et `beeflow_inspector.json`. Pipeline complet et
  reproductible : `ProduitApp/ml/README.md`.

### Métriques réellement mesurées (ensembles de test jamais vus à l'entraînement)

**Test réel (Kaggle jarlids)** : 25 images

| Classe | Précision | Rappel | F1 | mAP50 | mAP50-95 |
|---|---|---|---|---|---|
| Couvercle intact | 0.921 | 0.976 | 0.948 | 0.953 | 0.882 |
| Couvercle endommagé | 0.964 | 0.965 | 0.965 | 0.982 | 0.910 |
| **Toutes classes** | **0.943** | **0.970** | **0.956** | **0.968** | **0.896** |

**Test synthétique** : 150 images. Ces chiffres **ne reflètent pas** la performance sur photos réelles.

| Classe | Précision | Rappel | F1 | mAP50 | mAP50-95 |
|---|---|---|---|---|---|
| Couvercle intact | 0.945 | 1.000 | 0.972 | 0.996 | 0.954 |
| Couvercle endommagé | 0.870 | 0.857 | 0.863 | 0.887 | 0.836 |
| Pot / contenant | 0.998 | 1.000 | 0.999 | 1.000 | 0.990 |
| Étiquette | 0.972 | 1.000 | 0.986 | 1.000 | 0.968 |
| Étiquette mal positionnée | 0.920 | 1.000 | 0.958 | 1.000 | 0.913 |
| Étiquette déchirée / décollée | 0.900 | 0.778 | 0.835 | 0.853 | 0.490 |
| Étiquette pliée | 0.964 | 0.866 | 0.912 | 0.908 | 0.603 |
| Fissure du pot | 0.382 | 0.057 | 0.099 | 0.179 | 0.054 |
| Salissure / coulure | 0.877 | 0.648 | 0.745 | 0.739 | 0.383 |
| Couvercle mal aligné | 0.949 | 1.000 | 0.974 | 1.000 | 0.943 |
| **Toutes classes** | **0.878** | **0.821** | **0.848** | **0.856** | **0.713** |

**Photos réelles négatives** (sans pot ni couvercle) : 1 image(s) sur 48
avec une fausse détection, soit un taux de 2.1 %.

Précision et rappel sont ceux d'Ultralytics, au seuil de confiance maximisant le F1 moyen. Les matrices de
confusion et les courbes PR sont dans `ProduitApp/ml/reports/`.

### Seuils de décision (choisis sur la validation, jamais sur le test)

| Classe | Source | Seuil | Active |
|---|---|---|---|
| Couvercle intact | reel | 0.776 | oui |
| Couvercle endommagé | reel | 0.85 | oui |
| Pot / contenant | synthetique | 0.85 | oui |
| Étiquette | synthetique | 0.799 | oui |
| Étiquette mal positionnée | synthetique | 0.355 | oui |
| Étiquette déchirée / décollée | synthetique | 0.297 | oui |
| Étiquette pliée | synthetique | 0.493 | oui |
| Fissure du pot | synthetique | 0.25 | **non (désactivée)** |
| Salissure / coulure | synthetique | 0.281 | oui |
| Couvercle mal aligné | synthetique | 0.843 | oui |

### Garde-fous d'honnêteté du rapport

- **Rouge** (« défaut détecté ») : uniquement pour une classe apprise sur photos réelles (couvercle endommagé),
  au-dessus de son seuil, **et** dont le cadre est dans le domaine réel appris : forme et taille des couvercles
  vus de dessus, d'après les percentiles 1-99 du jeu d'entraînement.
- **Orange** (« à vérifier ») : classes synthétiques, cadre hors domaine, ou étiquette absente déduite.
- **Désactivée** : une classe dont le F1 de test est inférieur à 0,5 n'est jamais rapportée (aujourd'hui : fissure du pot).
- **Image non exploitable** : image trop sombre, surexposée, floue ou peu contrastée, ou aucun contenant reconnu.
- **Incertain** : indices sous le seuil de décision uniquement.
- Les cadres affichés sont ceux du modèle ; aucune zone n'est dessinée artificiellement.
- Un avertissement rappelle que l'analyse ne constitue pas une certification de sécurité alimentaire.

### Contrôle sur de vraies photos non annotées (`ml/reports/photos_reelles/`)

Neuf photos réelles vues de côté (médias du projet et photo de pots de confiture fournie) :

- huit ne donnent **aucune détection**, donc « Aucun contenant reconnu » ;
- une donne « couvercle endommagé » à 0,85, déclassée en orange « hors domaine » par le contrôle de domaine.

Un premier modèle, entraîné sans négatifs réels, signalait à tort des couvercles endommagés à 0,99 sur ces
photos. Ce raccourci d'apprentissage a été corrigé par les négatifs réels et le contrôle de domaine.

## Studio de conception 3D

- Palette BeeFlow (fonds cire / miel / propolis, étiquettes par défaut propolis et miel).
- Scène Three.js r187, en bundle local dans `static/produits/vendor/three` (licence MIT).
- 8 contenants procéduraux : classique, hexagonal, droit, bocal haut, trapu, flacon compte-gouttes, opaque,
  pain de cire.
- 6 couvercles : vis métallique, capsule dorée striée, bois, tissu vichy et ficelle, compte-gouttes, sans couvercle.
- Matériaux PBR, éclairage studio et ombres.
- Contenus distincts : miel liquide, miel crémeux, pelotes de pollen instanciées, propolis, gelée royale, cire.
- L'étiquette est dessinée sur canvas et **enroulée sur le contenant** (texture cylindrique). Logo importable.
- Navigation : rotation, zoom, déplacement, rotation automatique, réinitialisation, plein écran, trois éclairages.
- 8 sections de personnalisation, mises à jour en temps réel.
- Brouillon et reprise ; validation avec contrôles (nom, cohérence des dates, confirmation des dates).
- À chaque enregistrement, capture du rendu 3D (JPEG 1024 px) pour la galerie et le Word.
- Les informations du produit modifiées dans le Studio sont enregistrées dans `Produit`, avec les mêmes règles
  que le CRUD.
- **Génération intelligente** : moteur local et déterministe (`services_fiche.py`), sans API externe et sans
  modèle de langage. Il combine des règles de rédaction par catégorie, la palette de couleurs extraite de la
  photo du produit (avec un contraste WCAG d'au moins 4,5:1) et des préréglages de packaging.
  « Régénérer avec l'IA » produit une nouvelle variante ; l'abeille assistante la présente dans une bulle avec ✓ Garder / ✕ Rejeter (retour à la conception précédente) et un « bzzz » synthétisé en Web Audio. Le moteur n'invente ni origine, ni
  certification, ni propriété médicale, ni valeur nutritionnelle, ni date, ni lot.

## Galerie 3D des produits et export Word

- **L'Univers de la Ruche** (inspiré du parcours « rideau de chocolat → produits → zoom ») :
  1. entrée : un rideau de miel avec des coulures fond et dévoile le catalogue, la caméra s'avance ;
  2. un filet de miel tombe, forme une goutte vivante qui est absorbée par le premier pot, rempli de bas en haut ;
  3. les autres produits apparaissent par transitions liquides (remplissage avec ménisque doré et éclaboussure) ;
  4. des éléments naturels propres à la catégorie tournent autour du produit au premier plan (alvéoles, gouttes et
     fleurs pour le miel ; grains, pétales et feuilles pour le pollen ; résine et rameaux pour la propolis ; perles
     pour la gelée royale ; alvéoles de cire pour la cire) ;
  5. chaque catégorie a son univers (doré, naturel, ambré, nacré, cire) : fond, lumière et textes changent, avec une
     vague de miel aux couleurs de l'univers à chaque changement ;
  6. le produit choisi apparaît avec un zoom cinématographique (bandes cinéma, travelling, ruban de miel qui se
     dessine, titre animé), puis sa fiche se révèle ; le pot se fait tourner à 360°.
- Carrousel en éventail : molette, glisser, flèches, clavier, bandeau des noms ; défilement automatique désactivable ;
  bouton pour rejouer l'entrée ; « Passer l'introduction ». Respecte « réduire les animations ».
- Navigation précédent / suivant (et clavier), filtres par catégorie et recherche.
- Liste accessible aux lecteurs d'écran ; repli en grille d'images si WebGL est indisponible.
- Seules les fiches **validées** sont exposées.
- Le Word (python-docx) contient :
  - une couverture, une présentation et un sommaire (champ Word) ;
  - une section par produit, avec le rendu 3D et un tableau d'informations ;
  - des pages numérotées, au format A4, avec des marges de 2,2 cm.
- Export complet, filtré, ou de la sélection.

## Fichiers

- **Existants, complétés (ajouts uniquement)** :
  - `ProduitApp/models.py`, `ProduitApp/urls.py` (activation) ;
  - templates produits `liste.html`, `detail.html`, `_detail.html` (front) et `detail.html`, `_onglets.html` (back-office).
- **Nouveaux** :
  - `models_3d.py`, `urls_3d.py`, `admin_3d.py`, `forms_studio.py`, `templatetags/produits_3d.py` ;
  - `views_inspection.py`, `views_studio.py`, `views_galerie.py` ;
  - services `services_inference.py`, `services_inspection.py`, `services_fiche.py`, `services_config3d.py`,
    `services_export_word.py` ;
  - `tests_3d.py` (38 tests), `migrations/0005_fiche_produit_3d.py` ;
  - `static/produits/` (CSS, JS, Three.js) et `ml/` (pipeline, poids, rapports) ;
  - 4 gabarits dans `templates/frontoffice/produits/`.

## Limitations

- Le modèle n'est validé sur photos réelles que pour l'inspection des **couvercles vus de dessus**. Les
  catégories pot et étiquette restent expérimentales (données synthétiques) : sur de vraies photos de côté,
  elles ne reconnaissent pas encore les pots. Le résultat est alors « aucun contenant reconnu », pas une
  fausse alerte. La voie d'amélioration est prévue : photos BeeFlow annotées + `add_beeflow_photos.py` + fine-tuning.
- Fissure du pot désactivée (F1 de test insuffisant). Défauts d'impression non couverts.
- Les nouvelles pages du front office sont publiques, comme les pages produits existantes. Les droits suivront
  le module Utilisateurs.
- La 3D a été vérifiée dans Chrome avec un rendu WebGL logiciel (SwiftShader), pas sur un GPU physique.
- Ultralytics YOLO est distribué sous AGPL-3.0. Le dataset Kaggle et les images OpenCV / imageio ont chacun
  leur propre licence.
