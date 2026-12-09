"""
Galerie 3D des produits BeeFlow : export du catalogue au format Word (.docx) avec python-docx.

Contenu : page de couverture, présentation, sommaire (champ Word, mis à jour à l'ouverture),
une section par produit (rendu 3D, tableau des informations), pied de page numéroté.
Images : rendu capturé depuis la scène 3D du Studio ; à défaut la photo du produit.
Dépendance : python-docx (recommandé). Sans lui, services_export_word_natif.py produit le même catalogue.
"""
import logging
from io import BytesIO

from django.utils import timezone
from PIL import Image

PROPOLIS = (0x2B, 0x1B, 0x0F)   # palette BeeFlow
OR = (0xC9, 0x8E, 0x1A)
MIEL_FONCE = (0x85, 0x5C, 0x0B)
GRIS = (0x7A, 0x6A, 0x5B)


def _docx():
    try:
        import docx  # noqa: F401
        from docx import Document
        from docx.enum.section import WD_SECTION
        from docx.enum.table import WD_TABLE_ALIGNMENT
        from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        from docx.shared import Cm, Pt, RGBColor
    except ImportError as exc:
        raise ImportError("python-docx n'est pas installé : pip install python-docx") from exc
    return locals()


def _champ(paragraphe, instruction, m, resultat=None):
    """Insère un champ Word (PAGE, NUMPAGES, TOC...)."""
    OxmlElement, qn = m["OxmlElement"], m["qn"]
    run = paragraphe.add_run()
    debut = OxmlElement("w:fldChar")
    debut.set(qn("w:fldCharType"), "begin")
    debut.set(qn("w:dirty"), "true")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = instruction
    sep = OxmlElement("w:fldChar")
    sep.set(qn("w:fldCharType"), "separate")
    texte = OxmlElement("w:t")
    texte.text = resultat if resultat is not None else "1"
    texte.set(qn("xml:space"), "preserve")
    fin = OxmlElement("w:fldChar")
    fin.set(qn("w:fldCharType"), "end")
    for el in (debut, instr, sep, texte, fin):
        run._r.append(el)
    return run


def _ombrer(cellule, hex_couleur, m):
    tcPr = cellule._tc.get_or_add_tcPr()
    shd = m["OxmlElement"]("w:shd")
    shd.set(m["qn"]("w:val"), "clear")
    shd.set(m["qn"]("w:color"), "auto")
    shd.set(m["qn"]("w:fill"), hex_couleur)
    tcPr.append(shd)


def _bordure_bas(paragraphe, couleur, m):
    pPr = paragraphe._p.get_or_add_pPr()
    bords = m["OxmlElement"]("w:pBdr")
    bas = m["OxmlElement"]("w:bottom")
    for k, v in (("w:val", "single"), ("w:sz", "12"), ("w:space", "4"), ("w:color", couleur)):
        bas.set(m["qn"](k), v)
    bords.append(bas)
    pPr.append(bords)


def _image_produit(fiche):
    """Rendu 3D (prioritaire) ou photo du produit, converti en PNG ; None sinon."""
    for champ in (fiche.rendu, fiche.produit.photo_produit):
        if not champ:
            continue
        try:
            with champ.open("rb") as f, Image.open(f) as im:
                im = im.convert("RGBA")
                im.thumbnail((1400, 1400))
                fond = Image.new("RGB", im.size, (255, 255, 255))
                fond.paste(im, mask=im.split()[3])
                buf = BytesIO()
                fond.save(buf, "PNG")
                buf.seek(0)
                return buf
        except Exception:
            continue
    return None


def _date(d):
    return d.strftime("%d/%m/%Y") if d else "—"


def lignes_fiche(fiche):
    p = fiche.produit
    lignes = [
        ("Catégorie", p.get_categorie_produit_display()),
        ("Origine florale", p.origine_florale or "—"),
        ("Quantité", f"{p.quantite.normalize():f} {'unité(s)' if p.unite == 'unite' else p.unite}"),
        ("Prix unitaire", f"{p.prix} TND"),
        ("Code-barres EAN-13", p.code_barre or "—"),
        ("Numéro de lot", fiche.numero_lot or "—"),
        ("Date de récolte", _date(fiche.date_recolte)),
        ("Date de conditionnement", _date(fiche.date_conditionnement)),
        ("Date de péremption", _date(fiche.date_peremption)),
        ("Durée de conservation", fiche.duree_conservation or "—"),
    ]
    return lignes


def generer_catalogue(fiches, titre="Catalogue des produits BeeFlow"):
    """Catalogue Word mis en page comme un catalogue d'apiculture (services_export_word_natif).
    Aucune dépendance externe : python-docx n'est plus nécessaire."""
    from .services_export_word_natif import generer_catalogue_natif
    return generer_catalogue_natif(list(fiches), titre, lignes_fiche, _image_produit)


def _generer_python_docx(fiches, titre):
    m = _docx()
    Document, Pt, Cm, RGBColor = m["Document"], m["Pt"], m["Cm"], m["RGBColor"]
    ALIGN, BREAK = m["WD_ALIGN_PARAGRAPH"], m["WD_BREAK"]
    fiches = list(fiches)
    doc = Document()

    # Styles
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)
    normal.font.color.rgb = RGBColor(0x22, 0x26, 0x30)
    normal.paragraph_format.space_after = Pt(6)
    for nom, taille, couleur in (("Title", 34, PROPOLIS), ("Heading 1", 20, PROPOLIS), ("Heading 2", 13, MIEL_FONCE)):
        st = doc.styles[nom]
        st.font.name = "Calibri"
        st.font.size = Pt(taille)
        st.font.bold = True
        st.font.color.rgb = RGBColor(*couleur)
        st.paragraph_format.space_before = Pt(12 if nom != "Title" else 0)
        st.paragraph_format.space_after = Pt(8)
        st.paragraph_format.keep_with_next = True

    section = doc.sections[0]
    section.page_height, section.page_width = Cm(29.7), Cm(21.0)
    for marge in ("top_margin", "bottom_margin"):
        setattr(section, marge, Cm(2.2))
    section.left_margin = section.right_margin = Cm(2.2)
    section.different_first_page_header_footer = True

    # Pied de page numéroté (hors couverture)
    pied = section.footer.paragraphs[0]
    pied.alignment = ALIGN.CENTER
    r = pied.add_run("BeeFlow · Catalogue produits · page ")
    r.font.size, r.font.color.rgb = Pt(9), RGBColor(*GRIS)
    _champ(pied, "PAGE", m).font.size = Pt(9)
    r = pied.add_run(" / ")
    r.font.size = Pt(9)
    _champ(pied, "NUMPAGES", m).font.size = Pt(9)

    # --- Couverture ---
    for _ in range(5):
        doc.add_paragraph()
    p = doc.add_paragraph()
    r = p.add_run("BEEFLOW")
    r.bold, r.font.size, r.font.color.rgb = True, Pt(16), RGBColor(*OR)
    r.font.name = "Calibri"
    p = doc.add_paragraph(titre, style="Title")
    _bordure_bas(p, "C98E1A", m)
    p = doc.add_paragraph()
    r = p.add_run("Galerie 3D des produits — sélection de fiches produits validées")
    r.font.size, r.font.color.rgb = Pt(13), RGBColor(*MIEL_FONCE)
    doc.add_paragraph()
    maintenant = timezone.localtime()
    infos = doc.add_paragraph()
    r = infos.add_run(f"Généré le {maintenant.strftime('%d/%m/%Y à %H:%M')}\n{len(fiches)} produit{'s' if len(fiches) > 1 else ''}")
    r.font.size, r.font.color.rgb = Pt(11), RGBColor(*GRIS)
    doc.add_paragraph().add_run().add_break(BREAK.PAGE)

    # --- Présentation + sommaire ---
    doc.add_heading("Présentation", level=1)
    doc.add_paragraph(
        "Ce catalogue rassemble les fiches produits conçues et validées dans le Studio de conception 3D BeeFlow. "
        "Chaque fiche présente le rendu 3D du conditionnement, les informations commerciales et les données "
        "de traçabilité saisies par l'apiculteur. Les prix sont exprimés en dinars tunisiens (TND)."
    )
    cats = sorted({f.produit.get_categorie_produit_display() for f in fiches})
    if cats:
        doc.add_paragraph("Catégories présentes : " + ", ".join(cats) + ".")
    doc.add_heading("Sommaire", level=1)
    # Texte de repli (liste des produits) affiché tant que Word n'a pas recalculé le champ
    noms = " · ".join(f.nom_commercial or str(f.produit) for f in fiches) or "Aucun produit"
    _champ(doc.add_paragraph(), 'TOC \\o "1-1" \\h \\z \\u', m, resultat=noms)
    note = doc.add_paragraph()
    r = note.add_run("Le sommaire paginé se met à jour à l'ouverture du document dans Word (ou touche F9).")
    r.italic, r.font.size, r.font.color.rgb = True, Pt(9), RGBColor(*GRIS)

    # --- Une section par produit ---
    for fiche in fiches:
        p = fiche.produit
        doc.add_paragraph().add_run().add_break(BREAK.PAGE)
        doc.add_heading(fiche.nom_commercial or str(p), level=1)
        sous = doc.add_paragraph()
        r = sous.add_run(f"{p.get_categorie_produit_display()}" + (f" · {p.origine_florale}" if p.origine_florale else "") + f" · Produit #{p.pk}")
        r.font.color.rgb, r.font.size = RGBColor(*GRIS), Pt(10)

        image = _image_produit(fiche)
        if image:
            pi = doc.add_paragraph()
            pi.alignment = ALIGN.CENTER
            pi.add_run().add_picture(image, height=Cm(8.5))

        if fiche.description_marketing:
            doc.add_heading("Description", level=2)
            doc.add_paragraph(fiche.description_marketing)
        if fiche.description_sensorielle:
            doc.add_heading("Description sensorielle", level=2)
            doc.add_paragraph(fiche.description_sensorielle)

        doc.add_heading("Informations produit", level=2)
        lignes = lignes_fiche(fiche)
        table = doc.add_table(rows=len(lignes), cols=2)
        table.style = "Table Grid"
        table.alignment = m["WD_TABLE_ALIGNMENT"].CENTER
        for i, (k, v) in enumerate(lignes):
            a, b = table.rows[i].cells
            a.width, b.width = Cm(6), Cm(10.6)
            a.text, b.text = k, str(v)
            a.paragraphs[0].runs[0].bold = True
            _ombrer(a, "FFF9ED", m)

        if fiche.conditions_conservation or fiche.conseils_utilisation or fiche.informations_complementaires:
            doc.add_heading("Conservation et utilisation", level=2)
            for libelle, valeur in (("Conditions de conservation", fiche.conditions_conservation),
                                    ("Conseils d'utilisation", fiche.conseils_utilisation),
                                    ("Informations complémentaires", fiche.informations_complementaires)):
                if valeur:
                    para = doc.add_paragraph()
                    para.add_run(f"{libelle} : ").bold = True
                    para.add_run(valeur)

    if not fiches:
        doc.add_paragraph("Aucune fiche validée n'est disponible pour le moment.")

    buf = BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf
