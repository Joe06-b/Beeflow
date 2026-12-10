"""
Logique métier du module Stock (indépendante des vues, utilisée par le front ET le back) :
  - filtrer_stocks()          -> rechercherStock() + trierStocks()
  - calculer_statistiques()   -> tableau de bord / consulter alertes
  - evolution_volume()        -> évolution du volume total dans le temps (historique)
  - donnees_graphiques()      -> données des graphiques de la page Statistiques
"""
from bisect import bisect_right
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.db.models import Case, Count, IntegerField, Q, Sum, Value, When
from django.utils import timezone

from .models import HistoriqueStock, Stock

Statut = Stock.Statut
STATUTS_ALERTE = [Statut.VIDE, Statut.ALERTE_BASSE, Statut.ALERTE_HAUTE, Statut.PLEIN]

# ---------------------------------------------------------------------------
# Tri logique des statuts (les plus urgents d'abord)
# ---------------------------------------------------------------------------
RANG_STATUT = Case(
    When(statut=Statut.VIDE, then=Value(1)),
    When(statut=Statut.ALERTE_BASSE, then=Value(2)),
    When(statut=Statut.PLEIN, then=Value(3)),
    When(statut=Statut.ALERTE_HAUTE, then=Value(4)),
    When(statut=Statut.NORMAL, then=Value(5)),
    output_field=IntegerField(),
)
TRIS = {
    "nom": ["nom_stock"],
    "recent": ["-date_creation"],
    "alerte": ["rang_statut", "nom_stock"],
    "remplissage_desc": ["-taux_remplissage", "nom_stock"],
    "remplissage_asc": ["taux_remplissage", "nom_stock"],
}


def filtrer_stocks(donnees):
    """donnees = cleaned_data d'un RechercheStockForm (ou {})."""
    stocks = Stock.objects.annotate(rang_statut=RANG_STATUT).prefetch_related("responsables")

    q = (donnees.get("q") or "").strip()
    if q:
        stocks = stocks.filter(
            Q(nom_stock__icontains=q)
            | Q(emplacement__icontains=q)
            | Q(description__icontains=q)
        )
    if donnees.get("type_stock"):
        stocks = stocks.filter(type_stock=donnees["type_stock"])
    if donnees.get("statut"):
        stocks = stocks.filter(statut=donnees["statut"])

    return stocks.order_by(*TRIS.get(donnees.get("tri") or "nom", TRIS["nom"]))


# ---------------------------------------------------------------------------
# calculerStatistiques()
# ---------------------------------------------------------------------------
def _repartition(champ, choices):
    """Nombre de stocks par valeur d'une énumération, dans l'ordre de l'énumération."""
    comptes = dict(Stock.objects.order_by().values_list(champ).annotate(n=Count("id")))
    return [{"valeur": v, "label": l, "nb": comptes.get(v, 0)} for v, l in choices]


def calculer_statistiques():
    tous = Stock.objects.all()
    sommes = tous.aggregate(occupe=Sum("quantite_actuelle"), capacite=Sum("capacite_max"))
    occupe = sommes["occupe"] or Decimal("0")
    capacite = sommes["capacite"] or Decimal("0")

    return {
        "total": tous.count(),
        "nb_alertes": tous.filter(statut__in=STATUTS_ALERTE).count(),
        "nb_normaux": tous.filter(statut=Statut.NORMAL).count(),
        "volume_occupe": occupe,                 # m³
        "capacite_totale": capacite,             # m³
        "volume_libre": max(capacite - occupe, Decimal("0")),
        "taux_global": round(occupe * 100 / capacite, 1) if capacite else 0,
        "nb_produits": sum(s.nb_produits for s in tous),
        "par_statut": _repartition("statut", Statut.choices),
        "par_type": _repartition("type_stock", Stock.TypeStock.choices),
    }


# ---------------------------------------------------------------------------
# Évolution du volume total (à partir de l'historique)
# ---------------------------------------------------------------------------
def evolution_volume(jours=180, pas=7):
    """
    Volume total occupé et capacité totale de tous les stocks, un point tous les `pas` jours
    sur les `jours` derniers jours. Pour chaque date, on prend le dernier état connu de chaque stock.
    """
    fin = timezone.now()
    debut = fin - timedelta(days=jours)
    stocks = list(Stock.objects.all())

    points = defaultdict(list)   # stock_id -> [(date, volume, capacité), ...] triés par date
    for sid, d, v, c in HistoriqueStock.objects.filter(date__lte=fin).order_by("stock_id", "date", "id") \
            .values_list("stock_id", "date", "volume", "capacite"):
        points[sid].append((d, v, c))
    dates_par_stock = {sid: [p[0] for p in pts] for sid, pts in points.items()}

    dates = [debut + timedelta(days=k) for k in range(0, jours + 1, pas)]
    if dates[-1] < fin:
        dates.append(fin)                     # le dernier point est toujours aujourd'hui
    labels, occupe, capacite = [], [], []
    for i, d in enumerate(dates):
        dernier = i == len(dates) - 1
        total_v = total_c = Decimal("0")
        for s in stocks:
            if dernier:                       # aujourd'hui : l'état réel du stock
                total_v += s.quantite_actuelle
                total_c += s.capacite_max
                continue
            idx = bisect_right(dates_par_stock.get(s.pk, []), d) - 1
            if idx >= 0:                       # le stock existait déjà à cette date
                _, v, c = points[s.pk][idx]
                total_v += v
                total_c += c
        labels.append(timezone.localtime(d).strftime("%d/%m"))
        occupe.append(round(float(total_v), 3))
        capacite.append(round(float(total_c), 3))
    return {"labels": labels, "occupe": occupe, "capacite": capacite}


# ---------------------------------------------------------------------------
# Données des graphiques (page Statistiques du back office)
# ---------------------------------------------------------------------------
COULEURS_STATUT = {
    Statut.VIDE: "#A93C30",
    Statut.ALERTE_BASSE: "#E0A526",
    Statut.NORMAL: "#3F7A4A",
    Statut.ALERTE_HAUTE: "#D9822B",
    Statut.PLEIN: "#7A2A21",
}


def donnees_graphiques(stats):
    stocks = list(Stock.objects.order_by("-taux_remplissage", "nom_stock"))

    par_type = []
    for valeur, label in Stock.TypeStock.choices:
        sommes = Stock.objects.filter(type_stock=valeur).aggregate(v=Sum("quantite_actuelle"), c=Sum("capacite_max"))
        if sommes["c"]:
            par_type.append((label, float(sommes["v"] or 0), float(sommes["c"])))

    return {
        "statut": {
            "labels": [s["label"] for s in stats["par_statut"]],
            "data": [s["nb"] for s in stats["par_statut"]],
            "couleurs": [COULEURS_STATUT[s["valeur"]] for s in stats["par_statut"]],
        },
        "type": {
            "labels": [t[0] for t in par_type],
            "occupe": [round(t[1], 3) for t in par_type],
            "capacite": [round(t[2], 3) for t in par_type],
        },
        "stocks": {
            "labels": [s.nom_stock for s in stocks],
            "taux": [float(s.taux_remplissage) for s in stocks],
            "couleurs": [COULEURS_STATUT[s.statut] for s in stocks],
        },
        "evolution": evolution_volume(),
    }