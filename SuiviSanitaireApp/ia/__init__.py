"""
MÉTIERS IA DU SUIVI SANITAIRE (BeeFlow)

  Modèle 1 — photo d'abeille  ->  probabilité de varroa
             CNN (MobileNetV3) entraîné sur des DONNÉES RÉELLES (VarroaDataset, TU Wien, 13 509 images).
             Notebook : SuiviSanitaireApp/notebooks/1_varroa_photo.ipynb  (Google Colab, GPU)

  Modèle 2 — symptômes + ruche + environnement + historique (+ résultat du modèle 1)
             ->  maladie probable (8 maladies de l'atlas + « aucune »)  et  niveau de risque (Faible / Moyen / Élevé)
             Entraîné sur des DONNÉES SYNTHÉTIQUES générées par simulation (generateur.py),
             puis ré-entraînable avec les vrais suivis validés par les apiculteurs :
                 python manage.py entrainer_ia
             Notebook : SuiviSanitaireApp/notebooks/2_maladie_risque.ipynb

Les modèles sont au format ONNX et exécutés avec onnxruntime (pas de TensorFlow ni PyTorch
dans le serveur Django). Les modules catalogue.py et generateur.py n'importent PAS Django :
ils sont utilisables tels quels dans les notebooks.
"""
