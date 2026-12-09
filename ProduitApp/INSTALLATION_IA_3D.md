# Fonctionnalités avancées du module Produits : installation

Inspecteur qualité IA · Studio de conception 3D · Galerie 3D des produits · export Word.

Tout est déjà intégré dans ce dossier. Seuls des fichiers du module Produits ont été ajoutés ou complétés ;
aucun fichier des autres gestions (Stocks, Ruches, Suivi sanitaire, Utilisateurs, Environnement), ni
`settings.py`, ni les URLs globales, ni les layouts ou CSS/JS globaux ne sont modifiés.

## Lancer

```bash
env\Scripts\activate
# Aucune installation supplémentaire : onnxruntime, numpy et Pillow sont déjà dans env/ (python-docx n'est plus nécessaire)
python manage.py migrate ProduitApp     # 0005_fiche_produit_3d : déjà appliquée dans db.sqlite3 livré, sans effet si c'est le cas
python manage.py test ProduitApp.tests_3d   # 38 tests des fonctionnalités avancées
python manage.py runserver
```

## Où trouver les fonctionnalités

| Endroit | Ce qui a été ajouté |
|---|---|
| Liste des produits (`/produits/`) | Bandeau « Outils avancés » (Inspector, Galerie 3D avec compteur, Catalogue Word), bouton « Galerie 3D », pastille « Fiche 3D » sur les cartes, bouton 3D par carte |
| Détail d'un produit | Boutons « Ma fiche 3D » et « Inspecter (IA) », panneau « Fiche produit 3D » (rendu, statut, lot, raccourcis), encart « Contrôle qualité IA » |
| Back-office Production | Onglets « Inspecteur qualité IA » et « Galerie 3D », boutons dans le détail d'un produit |

L'« Étagère 3D » de l'équipe (vue de la liste, `static/js/produits_3d.js`) est conservée telle quelle.

## Interface

- **Inspecteur qualité IA** : animations d'ambiance 2D (alvéoles flottantes, abeilles en vol, pollen, fil lumineux
  qui tourne autour des blocs et accélère pendant l'analyse, cartes flottantes, rayon de scan). Respecte
  « réduire les animations » du système.
- **Galerie 3D des produits — L'Univers de la Ruche** : rideau de miel à l'entrée, filet de miel qui se transforme en pot, produits
  qui apparaissent en se remplissant comme du miel, éléments naturels en orbite selon la catégorie, décor qui change
  d'univers à chaque catégorie (avec une vague de miel), zoom cinématographique sur le produit choisi puis fiche et
  rotation 360°. Filtres, recherche, sélection et export Word sont conservés.
- **Studio de conception 3D** : l'abeille en bas à droite de l'aperçu remplace l'ancien panneau d'assistant. Elle s'ouvre
  dans une bulle sur l'aperçu 3D (les champs ne sont jamais recouverts), avec ✓ Garder / ✕ Rejeter la proposition
  et un petit « bzzz » synthétisé (coupé si le son BeeFlow est désactivé).

| Page | Adresse |
|---|---|
| Inspecteur qualité IA | `/produits/inspecteur-ia/` |
| Studio de conception 3D | `/produits/<id>/studio-3d/` |
| Galerie 3D des produits | `/produits/galerie-3d/` |
| Fiche imprimable | `/produits/<id>/fiche-3d/` |
| Export Word | `/produits/galerie-3d/export-word/` |

## Fichiers Produits existants complétés (ajouts uniquement, rien supprimé)

- `ProduitApp/models.py` et `ProduitApp/urls.py` : une ligne d'import et l'ajout des routes, à la fin.
- `ProduitApp/migrations/0005_fiche_produit_3d.py` : nouvelle migration (les migrations 0001 à 0004 ne sont pas modifiées).
- `templates/frontoffice/produits/liste.html`, `detail.html`, `_detail.html` : boutons et panneaux.
- `templates/backoffice/produits/detail.html`, `_onglets.html` : boutons et onglets.

Le reste est livré sous forme de nouveaux fichiers, dans `ProduitApp/` et `templates/frontoffice/produits/`.

## Administration Django (facultatif)

Pour voir les fiches 3D dans `/admin/`, ajoutez à la fin de `ProduitApp/admin.py` :

```python
from .admin_3d import *  # noqa: E402,F401,F403
```

Détails du modèle d'IA, métriques et limites : `README_IA_3D.md`. Pipeline d'entraînement : `ml/README.md`.

## Catalogue Word et sons (mise à jour)

- **Catalogue Word** : `services_export_word_natif.py` produit un catalogue mis en page comme un catalogue d'apiculture
  (couverture illustrée, familles de produits, sommaire paginé, une page par produit avec visuel, prix, descriptions et
  fiche technique, grille tarifaire, quatrième de couverture). Bibliothèque standard + Pillow uniquement.
- **Sons** (`static/produits/js/produits_sons.js`, Web Audio, aucun fichier audio, coupés si le son BeeFlow est désactivé) :
  galerie (ouverture, défilement, sélection, rotation, révélation de la fiche, retour), validation réussie, erreur de
  saisie, archivage d'un produit, ouverture de la fenêtre Statistiques.
