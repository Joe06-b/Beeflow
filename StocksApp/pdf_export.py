"""
Export PDF du module Gestion du stock (back office).

generer_pdf_stocks(stocks, ...) -> bytes
  - en-tête BeeFlow + date + filtres appliqués
  - indicateurs clés (calculés sur les stocks exportés)
  - résumé (règles simples ; remplacé par le résumé IA à l'étape 7)
  - tableau détaillé des stocks
  - liste des stocks à surveiller
"""
from decimal import Decimal
from io import BytesIO

from django.utils import timezone
from django.utils.html import escape
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .models import UNITE, Stock, formater

# ---------------------------------------------------------------------------
# Charte graphique (couleurs BeeFlow)
# ---------------------------------------------------------------------------
MIEL = colors.HexColor("#E8A317")
BRUN = colors.HexColor("#2B1D0E")
CREME = colors.HexColor("#FFF8EC")
BORDURE = colors.HexColor("#EADBC4")
GRIS = colors.HexColor("#6B6F76")

Statut = Stock.Statut
COULEURS_STATUT = {
    Statut.VIDE: colors.HexColor("#B23A3A"),
    Statut.ALERTE_BASSE: colors.HexColor("#C98A12"),
    Statut.NORMAL: colors.HexColor("#3E7D4F"),
    Statut.ALERTE_HAUTE: colors.HexColor("#D9822B"),
    Statut.PLEIN: colors.HexColor("#7A2A1E"),
}

STYLE_TEXTE = ParagraphStyle("texte", fontName="Helvetica", fontSize=9.5, leading=13, textColor=BRUN)
STYLE_PETIT = ParagraphStyle("petit", parent=STYLE_TEXTE, fontSize=8.5, leading=11, textColor=GRIS)
STYLE_CELLULE = ParagraphStyle("cellule", parent=STYLE_TEXTE, fontSize=8.5, leading=10.5)
STYLE_TITRE = ParagraphStyle("titre", parent=STYLE_TEXTE, fontName="Helvetica-Bold", fontSize=12.5,
                             leading=16, spaceBefore=10, spaceAfter=6)
STYLE_KPI_VALEUR = ParagraphStyle("kpi_v", parent=STYLE_TEXTE, fontName="Helvetica-Bold", fontSize=15,
                                  leading=18, alignment=1)
STYLE_KPI_LIBELLE = ParagraphStyle("kpi_l", parent=STYLE_PETIT, alignment=1)


def P(html, style):
    """Paragraph qui affiche « m³ » en exposant (lisible quelle que soit la police du lecteur PDF)."""
    return Paragraph(html.replace("m³", "m<super>3</super>"), style)


# ---------------------------------------------------------------------------
# Calculs
# ---------------------------------------------------------------------------
def _pourcent(valeur):
    return f"{Decimal(valeur or 0):.1f}".replace(".", ",") + " %"


def indicateurs(stocks):
    """Mêmes indicateurs que la page Statistiques, mais sur les stocks exportés."""
    occupe = sum((s.quantite_actuelle or Decimal("0") for s in stocks), Decimal("0"))
    capacite = sum((s.capacite_max or Decimal("0") for s in stocks), Decimal("0"))
    return {
        "total": len(stocks),
        "nb_produits": sum(s.nb_produits for s in stocks),
        "nb_alertes": sum(1 for s in stocks if s.statut != Statut.NORMAL),
        "volume_occupe": occupe,
        "capacite_totale": capacite,
        "volume_libre": max(capacite - occupe, Decimal("0")),
        "taux_global": (occupe / capacite * 100) if capacite else Decimal("0"),
    }


def resume_regles(stocks, kpi):
    """Résumé automatique sans IA (sert aussi de secours si l'IA est indisponible)."""
    if not stocks:
        return ["Aucun stock ne correspond aux critères de l'export."]

    phrases = [
        f"L'export couvre {kpi['total']} stock(s) pour une capacité totale de "
        f"{formater(kpi['capacite_totale'])} {UNITE}, remplie à {_pourcent(kpi['taux_global'])}."
    ]
    bas = [s.nom_stock for s in stocks if s.statut in (Statut.VIDE, Statut.ALERTE_BASSE)]
    hauts = [s.nom_stock for s in stocks if s.statut in (Statut.ALERTE_HAUTE, Statut.PLEIN)]
    if bas:
        phrases.append(f"Niveau bas : {', '.join(bas)}. Prévoir un réapprovisionnement.")
    if hauts:
        phrases.append(f"Proche de la saturation : {', '.join(hauts)}. Prévoir une sortie ou un autre stock.")
    if not bas and not hauts:
        phrases.append("Tous les stocks sont dans leur zone normale.")

    plus_rempli = max(stocks, key=lambda s: s.taux_remplissage or 0)
    phrases.append(
        f"Le stock le plus rempli est « {plus_rempli.nom_stock} » "
        f"({_pourcent(plus_rempli.taux_remplissage)}), avec "
        f"{formater(kpi['volume_libre'])} {UNITE} encore libres au total."
    )
    return phrases


# ---------------------------------------------------------------------------
# Blocs du document
# ---------------------------------------------------------------------------
def _bloc_kpis(kpi):
    cases = [
        (str(kpi["total"]), "Stocks"),
        (str(kpi["nb_produits"]), "Produits stockés"),
        (str(kpi["nb_alertes"]), "Stocks en alerte"),
        (_pourcent(kpi["taux_global"]), "Remplissage global"),
        (f"{formater(kpi['volume_occupe'])} {UNITE}", f"occupés sur {formater(kpi['capacite_totale'])} {UNITE}"),
        (f"{formater(kpi['volume_libre'])} {UNITE}", "Espace libre"),
    ]
    cellules = [[P(escape(v), STYLE_KPI_VALEUR), P(escape(l), STYLE_KPI_LIBELLE)] for v, l in cases]
    lignes = [cellules[0:3], cellules[3:6]]
    table = Table(lignes, colWidths=[5.6 * cm] * 3, rowHeights=1.6 * cm)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), CREME),
        ("BOX", (0, 0), (-1, -1), 0.6, BORDURE),
        ("INNERGRID", (0, 0), (-1, -1), 0.6, BORDURE),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    return table


def _bloc_resume(phrases, ia=False):
    titre = "Résumé rédigé par l'IA (Gemini)" if ia else "Résumé automatique"
    contenu = [P(escape(p), STYLE_TEXTE) for p in phrases]
    contenu.append(P(
        "Analyse générée automatiquement à partir des données du rapport : à vérifier avant décision."
        if ia else "Résumé calculé par règles (IA indisponible ou non configurée).",
        STYLE_PETIT,
    ))
    cadre = Table([[contenu]], colWidths=[16.8 * cm])
    cadre.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.white),
        ("BOX", (0, 0), (-1, -1), 0.6, BORDURE),
        ("LINEBEFORE", (0, 0), (0, -1), 3, MIEL),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    return KeepTogether([P(titre, STYLE_TITRE), cadre])


def _bloc_tableau(stocks):
    entete = ["Stock", "Type", "Emplacement", f"Volume ({UNITE})", f"Capacité ({UNITE})", "Remplissage", "Statut"]
    lignes = [[P(f"<b>{e}</b>", STYLE_CELLULE) for e in entete]]
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), MIEL),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, BORDURE),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (3, 1), (5, -1), "RIGHT"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]
    for i, s in enumerate(stocks, start=1):
        couleur = COULEURS_STATUT.get(s.statut, BRUN)
        lignes.append([
            P(f"<b>{escape(s.nom_stock)}</b>", STYLE_CELLULE),
            P(escape(s.get_type_stock_display()), STYLE_CELLULE),
            P(escape(s.emplacement or "—"), STYLE_CELLULE),
            formater(s.quantite_actuelle or 0),
            formater(s.capacite_max or 0),
            _pourcent(s.taux_remplissage),
            P(f'<font color="{couleur.hexval()}"><b>{escape(s.get_statut_display())}</b></font>',
              STYLE_CELLULE),
        ])
        if i % 2 == 0:
            style.append(("BACKGROUND", (0, i), (-1, i), CREME))

    table = Table(lignes, colWidths=[3.2 * cm, 2.1 * cm, 2.6 * cm, 1.9 * cm, 2 * cm, 2.3 * cm, 2.9 * cm],
                  repeatRows=1)
    table.setStyle(TableStyle(style))
    table.hAlign = "LEFT"
    return table


def _bloc_alertes(stocks):
    a_surveiller = [s for s in stocks if s.statut != Statut.NORMAL]
    elements = [P("Stocks à surveiller", STYLE_TITRE)]
    if not a_surveiller:
        elements.append(P("Aucun stock en alerte.", STYLE_TEXTE))
        return elements
    for s in sorted(a_surveiller, key=lambda x: x.taux_remplissage or 0, reverse=True):
        couleur = COULEURS_STATUT.get(s.statut, BRUN).hexval()
        elements.append(P(
            f'<font color="{couleur}"><b>{escape(s.get_statut_display())}</b></font> : '
            f"{escape(s.nom_stock)} - {formater(s.quantite_actuelle or 0)} / {formater(s.capacite_max)} {UNITE} "
            f"(seuils {formater(s.seuil_alerte_min)} à {formater(s.seuil_alerte_max)} {UNITE})",
            STYLE_TEXTE,
        ))
    return elements


def _decor_page(canvas, doc):
    """Bandeau en haut + pied de page sur chaque page."""
    largeur, hauteur = A4
    canvas.saveState()
    canvas.setFillColor(BRUN)
    canvas.rect(0, hauteur - 2.2 * cm, largeur, 2.2 * cm, fill=1, stroke=0)
    canvas.setFillColor(MIEL)
    canvas.setFont("Helvetica-Bold", 18)
    canvas.drawString(2 * cm, hauteur - 1.4 * cm, "BeeFlow")
    canvas.setFillColor(colors.white)
    canvas.setFont("Helvetica", 11)
    canvas.drawString(5 * cm, hauteur - 1.4 * cm, "Rapport - Gestion des stocks")
    canvas.setFont("Helvetica", 8.5)
    canvas.drawRightString(largeur - 2 * cm, hauteur - 1.4 * cm, doc.date_texte)

    canvas.setStrokeColor(BORDURE)
    canvas.line(2 * cm, 1.5 * cm, largeur - 2 * cm, 1.5 * cm)
    canvas.setFillColor(GRIS)
    canvas.setFont("Helvetica", 8)
    canvas.drawString(2 * cm, 1 * cm, f"Généré par {doc.auteur}")
    canvas.drawRightString(largeur - 2 * cm, 1 * cm, f"Page {doc.page}")
    canvas.restoreState()


# ---------------------------------------------------------------------------
# Point d'entrée
# ---------------------------------------------------------------------------
def generer_pdf_stocks(stocks, filtres="Aucun filtre (tous les stocks)", auteur="", resume=None):
    """
    stocks  : liste de Stock (déjà filtrés et triés)
    filtres : texte décrivant les filtres appliqués
    resume  : liste de phrases (résumé IA, étape 7). None -> résumé par règles.
    """
    stocks = list(stocks)
    kpi = indicateurs(stocks)

    tampon = BytesIO()
    doc = SimpleDocTemplate(
        tampon, pagesize=A4,
        leftMargin=2 * cm, rightMargin=2 * cm, topMargin=3 * cm, bottomMargin=2.2 * cm,
        title="BeeFlow - Rapport des stocks", author=str(auteur),
    )
    doc.date_texte = timezone.localtime().strftime("Le %d/%m/%Y à %H:%M")
    doc.auteur = str(auteur) or "BeeFlow"

    contenu = [
        P(f"<b>Filtres :</b> {escape(filtres)}", STYLE_PETIT),
        Spacer(1, 0.3 * cm),
        P("Indicateurs clés", STYLE_TITRE),
        _bloc_kpis(kpi),
        _bloc_resume(resume or resume_regles(stocks, kpi), ia=bool(resume)),
        P(f"Détail des stocks ({len(stocks)})", STYLE_TITRE),
    ]
    if stocks:
        contenu.append(_bloc_tableau(stocks))
    else:
        contenu.append(P("Aucun stock à afficher.", STYLE_TEXTE))
    contenu += _bloc_alertes(stocks)

    doc.build(contenu, onFirstPage=_decor_page, onLaterPages=_decor_page)
    return tampon.getvalue()