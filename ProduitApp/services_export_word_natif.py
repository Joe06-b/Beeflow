"""
Catalogue Word (.docx) des produits BeeFlow, mis en page comme un catalogue d'apiculture.

Aucune dépendance externe : bibliothèque standard + Pillow (déjà requis par le projet).
Structure : couverture illustrée · présentation des familles de produits · sommaire ·
une bannière par catégorie · une page par produit (visuel, prix, descriptions, fiche technique,
conservation) · grille tarifaire · quatrième de couverture.
Toutes les informations viennent des fiches validées ; seules les présentations générales des
catégories (ce qu'est le miel, le pollen…) sont des textes fixes.
"""
import math
import zipfile
from io import BytesIO
from xml.sax.saxutils import escape

from django.utils import timezone
from PIL import Image, ImageDraw, ImageFilter

# --------------------------------------------------------------------------- charte
PROPOLIS, MIEL, MIEL_FONCE, CIRE, GRIS, ENCRE = "2B1B0F", "E9B949", "855C0B", "FFF9ED", "7A6A5B", "2B2420"
TITRE, TEXTE = "Georgia", "Calibri"
CATEGORIES = {   # couleur du bandeau, couleur du texte, présentation générale de la famille
    "miel": ("E9B949", PROPOLIS, "Élaboré par les abeilles à partir du nectar des fleurs, chaque miel exprime la flore de son origine."),
    "pollen": ("D9A520", PROPOLIS, "Récolté par les abeilles sur les fleurs, le pollen est rapporté à la ruche sous forme de petites pelotes."),
    "propolis": ("8A4B1C", CIRE, "Résine récoltée par les abeilles sur les bourgeons et l'écorce des arbres, utilisée pour protéger la ruche."),
    "gelee_royale": ("D8C49A", PROPOLIS, "Sécrétée par les jeunes abeilles ouvrières, elle nourrit les larves et la reine."),
    "cire": ("C9A13B", PROPOLIS, "Produite par les abeilles pour bâtir les rayons, elle est récupérée lors de la récolte."),
}
ORDRE = ["miel", "pollen", "propolis", "gelee_royale", "cire"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]

EMU_CM, A4_W, A4_H = 360000, 7560000, 10692000
LARGEUR_TEXTE = 9638          # dxa : 21 cm - 2 × 2 cm de marges
NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
      'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
      'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
      'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"')


def _hex(c):
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def _t(v):
    return escape(str(v))


# --------------------------------------------------------------------------- illustrations (Pillow)
def _hexagone(cx, cy, r, angle=30):
    return [(cx + r * math.cos(math.radians(60 * k + angle)), cy + r * math.sin(math.radians(60 * k + angle))) for k in range(6)]


def _alveoles(img, r, couleur, epaisseur=2, zone=None):
    d = ImageDraw.Draw(img)
    w, h = img.size
    x0, y0, x1, y1 = zone or (0, 0, w, h)
    dx, dy = math.sqrt(3) * r, 1.5 * r
    ligne = 0
    y = y0 - r
    while y < y1 + r:
        x = x0 - dx + (dx / 2 if ligne % 2 else 0)
        while x < x1 + dx:
            d.polygon(_hexagone(x, y, r - 1), outline=couleur, width=epaisseur)
            x += dx
        y += dy
        ligne += 1


def _png(img):
    buf = BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def _coulures(d, largeur, y, couleur, graine=3, n=14, longueur=(30, 150), ech=1.0):
    import random
    rnd = random.Random(graine)
    pas = largeur / n
    for i in range(n):
        cx = i * pas + pas / 2 + rnd.uniform(-pas * .25, pas * .25)
        w = rnd.uniform(pas * .28, pas * .5) * ech
        L = rnd.uniform(*longueur) * ech
        d.rectangle([cx - w / 2, y - 2, cx + w / 2, y + L], fill=couleur)
        d.ellipse([cx - w / 2 - 2, y + L - w / 2, cx + w / 2 + 2, y + L + w * .75], fill=couleur)


def _couverture():
    W, H = 1240, 1754
    img = Image.new("RGB", (W, H), _hex(PROPOLIS))
    haut = int(H * .52)
    miel = Image.new("RGB", (W, haut))
    dm = ImageDraw.Draw(miel)
    a, b = _hex("F7CD5C"), _hex("D9900F")
    for y in range(haut):
        k = y / haut
        dm.line([(0, y), (W, y)], fill=tuple(int(a[i] + (b[i] - a[i]) * k) for i in range(3)))
    motif = Image.new("RGBA", (W, haut), (0, 0, 0, 0))
    _alveoles(motif, 58, (255, 244, 210, 70), 3)
    miel.paste(motif, (0, 0), motif)
    img.paste(miel, (0, 0))
    d = ImageDraw.Draw(img)
    _coulures(d, W, haut, _hex("D9900F"), graine=7, n=11, longueur=(30, 105))
    # grand alvéole décoratif + petits alvéoles
    for (cx, cy, r, c, e) in [(960, 330, 190, (255, 249, 237), 10), (1120, 560, 80, (255, 249, 237), 6), (150, 190, 70, (255, 249, 237), 5)]:
        d.polygon(_hexagone(cx, cy, r), outline=c, width=e)
    d.polygon(_hexagone(960, 330, 150), fill=_hex(PROPOLIS))
    d.polygon(_hexagone(960, 330, 120), outline=_hex(MIEL), width=6)
    # alvéoles discrets dans la partie sombre
    sombre = Image.new("RGBA", (W, H - haut), (0, 0, 0, 0))
    _alveoles(sombre, 46, (233, 185, 73, 22), 2)
    img.paste(sombre, (0, haut), sombre)
    return _png(img)


def _quatrieme():
    W, H = 1240, 1754
    img = Image.new("RGB", (W, H), _hex(PROPOLIS))
    motif = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    _alveoles(motif, 52, (233, 185, 73, 26), 2)
    img.paste(motif, (0, 0), motif)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 60], fill=_hex("D9900F"))
    _coulures(d, W, 58, _hex("D9900F"), graine=11, n=13, longueur=(20, 110))
    d.polygon(_hexagone(W / 2, H * .44, 120), outline=_hex(MIEL), width=8)
    d.polygon(_hexagone(W / 2, H * .44, 80), fill=_hex(MIEL))
    return _png(img)


def _embleme(cat):
    couleur = _hex(CATEGORIES.get(cat, CATEGORIES["miel"])[0])
    img = Image.new("RGBA", (220, 220), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.polygon(_hexagone(110, 110, 104), fill=(255, 249, 237))
    d.polygon(_hexagone(110, 110, 84), fill=couleur)
    for (x, y) in [(110, 78), (82, 126), (138, 126)]:
        d.polygon(_hexagone(x, y, 24), fill=(255, 249, 237, 235))
    return _png(img)


def _visuel_produit(image, cat):
    """Visuel carré : fond crème alvéolé, produit centré avec ombre douce, coins arrondis."""
    T = 900
    fond = Image.new("RGB", (T, T), _hex("FBF3E1"))
    motif = Image.new("RGBA", (T, T), (0, 0, 0, 0))
    _alveoles(motif, 40, (233, 185, 73, 45), 2)
    fond.paste(motif, (0, 0), motif)
    if image is not None:
        with Image.open(BytesIO(image.getvalue())) as im:
            im = im.convert("RGB")
            ech = (T - 120) / max(im.width, im.height)          # agrandit aussi les petites photos
            im = im.resize((max(1, round(im.width * ech)), max(1, round(im.height * ech))), Image.LANCZOS)
            x, y = (T - im.width) // 2, (T - im.height) // 2
            ombre = Image.new("RGBA", (T, T), (0, 0, 0, 0))
            ImageDraw.Draw(ombre).rounded_rectangle([x + 10, y + 22, x + im.width + 10, y + im.height + 22], 28, fill=(80, 50, 10, 90))
            ombre = ombre.filter(ImageFilter.GaussianBlur(22))
            fond.paste(ombre, (0, 0), ombre)
            masque = Image.new("L", im.size, 0)
            ImageDraw.Draw(masque).rounded_rectangle([0, 0, im.width - 1, im.height - 1], 24, fill=255)
            fond.paste(im, (x, y), masque)
    else:   # pas de visuel : emblème de la catégorie
        with Image.open(BytesIO(_embleme(cat))) as em:
            em = em.resize((420, 420))
            fond.paste(em, ((T - 420) // 2, (T - 420) // 2), em)
    masque = Image.new("L", (T, T), 0)
    ImageDraw.Draw(masque).rounded_rectangle([0, 0, T - 1, T - 1], 46, fill=255)
    final = Image.new("RGBA", (T, T), (0, 0, 0, 0))
    final.paste(fond, (0, 0), masque)
    return _png(final)


# --------------------------------------------------------------------------- briques WordprocessingML
def run(texte, gras=False, italique=False, taille=None, couleur=None, police=None, majuscules=False, espacement=None):
    p = ""
    if police:
        p += f'<w:rFonts w:ascii="{police}" w:hAnsi="{police}" w:cs="{police}"/>'
    if gras:
        p += "<w:b/>"
    if italique:
        p += "<w:i/>"
    if majuscules:
        p += "<w:caps/>"
    if couleur:
        p += f'<w:color w:val="{couleur}"/>'
    if espacement:
        p += f'<w:spacing w:val="{espacement}"/>'
    if taille:
        p += f'<w:sz w:val="{int(taille * 2)}"/><w:szCs w:val="{int(taille * 2)}"/>'
    rpr = f"<w:rPr>{p}</w:rPr>" if p else ""
    morceaux = str(texte).split("\n")
    return "<w:r>" + rpr + "<w:br/>".join(f'<w:t xml:space="preserve">{_t(m)}</w:t>' for m in morceaux) + "</w:r>"


def para(contenu="", style=None, aligne=None, avant=None, apres=None, saut=False, garder=False, bordure_bas=None, tabs=None, interligne=None, retrait=None):
    p = ""
    if style:
        p += f'<w:pStyle w:val="{style}"/>'
    if garder:
        p += "<w:keepNext/>"
    if saut:
        p += "<w:pageBreakBefore/>"
    if bordure_bas:
        p += f'<w:pBdr><w:bottom w:val="single" w:sz="{bordure_bas[1]}" w:space="6" w:color="{bordure_bas[0]}"/></w:pBdr>'
    if tabs:
        p += "<w:tabs>" + "".join(f'<w:tab w:val="{v}" w:leader="{l}" w:pos="{pos}"/>' for v, l, pos in tabs) + "</w:tabs>"
    if avant is not None or apres is not None or interligne:
        p += "<w:spacing" + (f' w:before="{avant}"' if avant is not None else "") + (f' w:after="{apres}"' if apres is not None else "") + \
             (f' w:line="{interligne}" w:lineRule="auto"' if interligne else "") + "/>"
    if retrait:
        p += f'<w:ind w:left="{retrait}"/>'
    if aligne:
        p += f'<w:jc w:val="{aligne}"/>'
    return f"<w:p>{f'<w:pPr>{p}</w:pPr>' if p else ''}{contenu}</w:p>"


def champ(instruction, resultat, **fmt):
    rpr = run("", **fmt)[5:].split("<w:t")[0] if fmt else ""
    rpr = rpr if rpr.startswith("<w:rPr>") else ""
    return (f'<w:r>{rpr}<w:fldChar w:fldCharType="begin"/></w:r><w:r>{rpr}<w:instrText xml:space="preserve"> {_t(instruction)} </w:instrText></w:r>'
            f'<w:r>{rpr}<w:fldChar w:fldCharType="separate"/></w:r><w:r>{rpr}<w:t xml:space="preserve">{_t(resultat)}</w:t></w:r>'
            f'<w:r>{rpr}<w:fldChar w:fldCharType="end"/></w:r>')


def signet(nom, ident, contenu):
    return f'<w:bookmarkStart w:id="{ident}" w:name="{nom}"/>{contenu}<w:bookmarkEnd w:id="{ident}"/>'


class Images:
    def __init__(self):
        self.fichiers = []

    def ajouter(self, donnees):
        self.fichiers.append(donnees)
        n = len(self.fichiers)
        return f"rIdImg{n}", n

    def inline(self, donnees, largeur_cm):
        rid, n = self.ajouter(donnees)
        with Image.open(BytesIO(donnees)) as im:
            w, h = im.size
        cx = int(largeur_cm * EMU_CM)
        cy = int(cx * h / w)
        return (f'<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="{cx}" cy="{cy}"/>'
                f'<wp:docPr id="{n}" name="Image {n}"/>{self._graphique(rid, n, cx, cy)}</wp:inline></w:drawing></w:r>')

    def pleine_page(self, donnees):
        rid, n = self.ajouter(donnees)
        return (f'<w:r><w:drawing><wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="0" behindDoc="1" '
                f'locked="1" layoutInCell="1" allowOverlap="1"><wp:simplePos x="0" y="0"/>'
                f'<wp:positionH relativeFrom="page"><wp:posOffset>0</wp:posOffset></wp:positionH>'
                f'<wp:positionV relativeFrom="page"><wp:posOffset>0</wp:posOffset></wp:positionV>'
                f'<wp:extent cx="{A4_W}" cy="{A4_H}"/><wp:effectExtent l="0" t="0" r="0" b="0"/><wp:wrapNone/>'
                f'<wp:docPr id="{n}" name="Fond {n}"/>{self._graphique(rid, n, A4_W, A4_H)}</wp:anchor></w:drawing></w:r>')

    @staticmethod
    def _graphique(rid, n, cx, cy):
        return (f'<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic>'
                f'<pic:nvPicPr><pic:cNvPr id="{n}" name="image{n}.png"/><pic:cNvPicPr/></pic:nvPicPr>'
                f'<pic:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
                f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
                f'</pic:pic></a:graphicData></a:graphic>')


def cellule(contenu, largeur, fond=None, marges=(120, 160, 120, 160), valign="top", bordures=None):
    tc = f'<w:tcW w:w="{largeur}" w:type="dxa"/>'
    if bordures:
        tc += "<w:tcBorders>" + bordures + "</w:tcBorders>"
    if fond:
        tc += f'<w:shd w:val="clear" w:color="auto" w:fill="{fond}"/>'
    h, d, b, g = marges
    tc += (f'<w:tcMar><w:top w:w="{h}" w:type="dxa"/><w:left w:w="{g}" w:type="dxa"/><w:bottom w:w="{b}" w:type="dxa"/>'
           f'<w:right w:w="{d}" w:type="dxa"/></w:tcMar><w:vAlign w:val="{valign}"/>')
    return f"<w:tc><w:tcPr>{tc}</w:tcPr>{contenu or para()}</w:tc>"


def tableau(lignes, colonnes, bordure=None, interieur=None, entete=False, insecable=True):
    def b(nom, spec):
        return f'<w:{nom} w:val="single" w:sz="{spec[1]}" w:space="0" w:color="{spec[0]}"/>' if spec else f'<w:{nom} w:val="nil"/>'
    bords = "".join(b(n, bordure) for n in ("top", "left", "bottom", "right")) + b("insideH", interieur) + b("insideV", None)
    xml = (f'<w:tbl><w:tblPr><w:tblW w:w="{sum(colonnes)}" w:type="dxa"/><w:jc w:val="center"/><w:tblBorders>{bords}</w:tblBorders>'
           f'<w:tblLayout w:type="fixed"/><w:tblCellMar><w:left w:w="0" w:type="dxa"/><w:right w:w="0" w:type="dxa"/></w:tblCellMar></w:tblPr>'
           "<w:tblGrid>" + "".join(f'<w:gridCol w:w="{c}"/>' for c in colonnes) + "</w:tblGrid>")
    for i, cells in enumerate(lignes):
        trpr = '<w:trPr>' + ('<w:cantSplit/>' if insecable else '') + ('<w:tblHeader/>' if entete and i == 0 else '') + '</w:trPr>'
        xml += f"<w:tr>{trpr}{''.join(cells)}</w:tr>"
    return xml + "</w:tbl>"


# --------------------------------------------------------------------------- document
STYLES = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles {NS}>
<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="{TEXTE}" w:hAnsi="{TEXTE}" w:cs="{TEXTE}" w:eastAsia="{TEXTE}"/><w:sz w:val="21"/><w:szCs w:val="21"/><w:color w:val="{ENCRE}"/><w:lang w:val="fr-FR"/></w:rPr></w:rPrDefault>
<w:pPrDefault><w:pPr><w:spacing w:after="100" w:line="276" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/>
<w:pPr><w:keepNext/><w:spacing w:before="0" w:after="60"/><w:outlineLvl w:val="0"/></w:pPr><w:rPr><w:rFonts w:ascii="{TITRE}" w:hAnsi="{TITRE}" w:cs="{TITRE}"/><w:b/><w:color w:val="{PROPOLIS}"/><w:sz w:val="52"/><w:szCs w:val="52"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/>
<w:pPr><w:keepNext/><w:spacing w:before="0" w:after="80"/><w:outlineLvl w:val="1"/></w:pPr><w:rPr><w:rFonts w:ascii="{TITRE}" w:hAnsi="{TITRE}" w:cs="{TITRE}"/><w:b/><w:color w:val="{PROPOLIS}"/><w:sz w:val="44"/><w:szCs w:val="44"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading3"><w:name w:val="heading 3"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/>
<w:pPr><w:keepNext/><w:spacing w:before="220" w:after="80"/></w:pPr><w:rPr><w:rFonts w:ascii="{TEXTE}" w:hAnsi="{TEXTE}"/><w:b/><w:caps/><w:spacing w:val="20"/><w:color w:val="{MIEL_FONCE}"/><w:sz w:val="19"/><w:szCs w:val="19"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Header"><w:name w:val="header"/><w:basedOn w:val="Normal"/></w:style>
<w:style w:type="paragraph" w:styleId="Footer"><w:name w:val="footer"/><w:basedOn w:val="Normal"/></w:style>
</w:styles>"""


def _sous_titre(produit):
    return produit.get_categorie_produit_display() + (f" · {produit.origine_florale}" if produit.origine_florale else "")


def _quantite(produit):
    q = f"{produit.quantite.normalize():f}".replace(".", ",")
    return f"{q} {'unité(s)' if produit.unite == 'unite' else produit.unite}"


def _prix(produit):
    return f"{produit.prix:.2f}".replace(".", ",") + " TND"


def generer_catalogue_natif(fiches, titre, lignes_fiche, image_produit):
    fiches = list(fiches)
    maintenant = timezone.localtime()
    edition = f"Édition {MOIS[maintenant.month - 1]} {maintenant.year}"
    images = Images()
    corps = []

    # regroupement par catégorie (ordre fixe du catalogue)
    groupes = {}
    for f in fiches:
        groupes.setdefault(f.produit.categorie_produit, []).append(f)
    ordre = [c for c in ORDRE if c in groupes] + [c for c in groupes if c not in ORDRE]

    # pagination prévisible : 1 couverture, 2 présentation, 3 sommaire, puis bannière + une page par produit
    page, pages = 4, {}
    for c in ordre:
        pages[("cat", c)] = page
        page += 1
        for f in groupes[c]:
            pages[("prod", f.pk)] = page
            page += 1
    page_tarifs = page

    # ---------------------------------------------------------------- 1. couverture
    corps.append(para(images.pleine_page(_couverture()), apres=0))
    corps.append(para(run("BEEFLOW", gras=True, taille=12, couleur=MIEL, espacement=60), avant=9000, apres=120))
    corps.append(para(run("Catalogue des produits", police=TITRE, gras=True, taille=40, couleur=CIRE), apres=0, interligne=230))
    corps.append(para(run("de la ruche", police=TITRE, italique=True, taille=40, couleur=MIEL), apres=260, interligne=230))
    corps.append(para(run(" · ".join(CATEGORIES_LIBELLES.get(c, c) for c in ORDRE), taille=11.5, couleur="E8D9B8", espacement=10), apres=600))
    corps.append(para(run(edition, gras=True, taille=11, couleur=MIEL) + run(f"    {len(fiches)} produit{'s' if len(fiches) > 1 else ''} sélectionné{'s' if len(fiches) > 1 else ''}", taille=11, couleur="E8D9B8"), apres=0))
    corps.append('<w:p><w:pPr><w:sectPr><w:headerReference w:type="default" r:id="rIdEnteteVide"/><w:footerReference w:type="default" r:id="rIdPiedVide"/>'
                 '<w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134" w:header="567" w:footer="567" w:gutter="0"/>'
                 '</w:sectPr></w:pPr></w:p>')

    # ---------------------------------------------------------------- 2. présentation
    corps.append(para(run("Bienvenue", taille=10, gras=True, couleur=MIEL_FONCE, majuscules=True, espacement=40), apres=60))
    corps.append(para(run("Les produits de la ruche", police=TITRE, gras=True, taille=28, couleur=PROPOLIS), apres=200, bordure_bas=(MIEL, 12)))
    corps.append(para(run(
        "Ce catalogue présente les produits dont la fiche a été conçue et validée dans BeeFlow. Pour chacun, vous "
        "trouverez son visuel, son prix, ses descriptions et sa fiche technique : lot, dates et conseils de "
        "conservation, tels qu'ils ont été saisis par l'apiculteur. Les prix sont indiqués en dinars tunisiens (TND).", taille=11.5),
        apres=320, interligne=300))
    corps.append(para(run("Nos familles de produits", police=TITRE, gras=True, taille=17, couleur=PROPOLIS), apres=160))
    lignes = []
    for c in ordre:
        couleur, _, texte = CATEGORIES.get(c, CATEGORIES["miel"])
        n = len(groupes[c])
        lignes.append([
            cellule(para(images.inline(_embleme(c), 1.5), aligne="center", apres=0), 1300, valign="center", marges=(140, 60, 140, 60)),
            cellule(para(run(groupes[c][0].produit.get_categorie_produit_display(), police=TITRE, gras=True, taille=14, couleur=PROPOLIS)
                         + run(f"   {n} produit{'s' if n > 1 else ''}", taille=10, couleur=GRIS), apres=40)
                    + para(run(texte, taille=10.5, couleur="4A3A2C"), apres=0), LARGEUR_TEXTE - 1300, valign="center", marges=(140, 120, 140, 120)),
        ])
    if lignes:
        corps.append(tableau(lignes, [1300, LARGEUR_TEXTE - 1300], interieur=("E8DCC4", 6)))

    # ---------------------------------------------------------------- 3. sommaire
    corps.append(para(run("Sommaire", police=TITRE, gras=True, taille=28, couleur=PROPOLIS), saut=True, apres=300, bordure_bas=(MIEL, 12)))
    tab = [("right", "dot", LARGEUR_TEXTE)]
    for c in ordre:
        corps.append(para(run(groupes[c][0].produit.get_categorie_produit_display(), police=TITRE, gras=True, taille=14, couleur=MIEL_FONCE)
                          + run("\t") + champ(f"PAGEREF cat_{c} \\h", str(pages[("cat", c)]), gras=True, couleur=MIEL_FONCE),
                          tabs=tab, avant=200, apres=80))
        for f in groupes[c]:
            corps.append(para(run(f.nom_commercial or str(f.produit), taille=11.5) + run(f"  —  {_prix(f.produit)}", taille=10, couleur=GRIS)
                              + run("\t") + champ(f"PAGEREF prod_{f.pk} \\h", str(pages[("prod", f.pk)])), tabs=tab, apres=60, retrait=300))
    corps.append(para(run("Grille tarifaire", police=TITRE, gras=True, taille=14, couleur=MIEL_FONCE) + run("\t")
                      + champ("PAGEREF tarifs \\h", str(page_tarifs), gras=True, couleur=MIEL_FONCE), tabs=tab, avant=300, apres=80))
    if not fiches:
        corps.append(para(run("Aucune fiche validée n'est disponible pour le moment.", italique=True, couleur=GRIS)))

    # ---------------------------------------------------------------- 4. catégories et produits
    ident = 10
    for c in ordre:
        couleur, encre, texte = CATEGORIES.get(c, CATEGORIES["miel"])
        libelle = groupes[c][0].produit.get_categorie_produit_display()
        n = len(groupes[c])
        bandeau = tableau([[
            cellule(para(images.inline(_embleme(c), 3.2), aligne="center", apres=0), 2600, fond=couleur, valign="center", marges=(500, 100, 500, 300)),
            cellule(para(run("Famille de produits", taille=10, gras=True, couleur=encre, majuscules=True, espacement=40), apres=80)
                    + para(signet(f"cat_{c}", ident, run(libelle, police=TITRE, gras=True, taille=34, couleur=encre)), style="Heading1", apres=120)
                    + para(run(texte, taille=11.5, couleur=encre), apres=60, interligne=290)
                    + para(run(f"{n} produit{'s' if n > 1 else ''} dans ce catalogue", taille=10, italique=True, couleur=encre), apres=0),
                    LARGEUR_TEXTE - 2600, fond=couleur, valign="center", marges=(500, 400, 500, 200)),
        ]], [2600, LARGEUR_TEXTE - 2600])
        ident += 1
        corps.append(para(saut=True, apres=0, avant=2400))
        corps.append(bandeau)

        for f in groupes[c]:
            p = f.produit
            nom = f.nom_commercial or str(p)
            corps.append(para(run(_sous_titre(p), taille=10, gras=True, couleur=MIEL_FONCE, majuscules=True, espacement=40), saut=True, apres=40))
            corps.append(para(signet(f"prod_{f.pk}", ident, run(nom)), style="Heading2", apres=160, bordure_bas=(MIEL, 12)))
            ident += 1
            # visuel + prix + descriptions
            visuel = images.inline(_visuel_produit(image_produit(f), c), 7.6)
            prix = tableau([[cellule(
                para(run("Prix", taille=9.5, gras=True, couleur=MIEL, majuscules=True, espacement=40), apres=20)
                + para(run(_prix(p), police=TITRE, gras=True, taille=24, couleur=CIRE), apres=20)
                + para(run(f"Contenance : {_quantite(p)}", taille=10, couleur="E8D9B8"), apres=0),
                LARGEUR_TEXTE - 4500, fond=PROPOLIS, marges=(200, 240, 200, 240))]], [LARGEUR_TEXTE - 4500])
            droite = prix + para(apres=80)
            if f.description_marketing:
                droite += para(run("Présentation"), style="Heading3") + para(run(f.description_marketing, taille=10.5), interligne=290)
            if f.description_sensorielle:
                droite += para(run("Notes de dégustation"), style="Heading3") + para(run(f.description_sensorielle, italique=True, taille=10.5, couleur="4A3A2C"), interligne=290)
            corps.append(tableau([[cellule(para(visuel, apres=0), 4500, marges=(0, 300, 0, 0)), cellule(droite, LARGEUR_TEXTE - 4500, marges=(0, 0, 0, 0))]],
                                 [4500, LARGEUR_TEXTE - 4500], insecable=False))
            # fiche technique
            corps.append(para(run("Fiche technique"), style="Heading3", avant=300))
            lignes = []
            lignes_utiles = [(cle, {"Quantité": _quantite(p), "Prix unitaire": _prix(p)}.get(cle, valeur))
                             for cle, valeur in lignes_fiche(f) if valeur and valeur != "—"]      # pas de ligne vide
            for i, (cle, valeur) in enumerate(lignes_utiles):
                fond = "FBF3E1" if i % 2 == 0 else None
                lignes.append([cellule(para(run(cle, taille=10, couleur=GRIS), apres=0), 3400, fond=fond, marges=(70, 140, 70, 160)),
                               cellule(para(run(valeur, taille=10.5, gras=True), apres=0), LARGEUR_TEXTE - 3400, fond=fond, marges=(70, 160, 70, 140))])
            corps.append(tableau(lignes, [3400, LARGEUR_TEXTE - 3400], bordure=("E8DCC4", 6)))
            # conservation et conseils
            extras = [(l, v) for l, v in (("Conservation", f.conditions_conservation), ("Conseils d'utilisation", f.conseils_utilisation),
                                          ("Informations complémentaires", f.informations_complementaires)) if v]
            if extras:
                corps.append(para(run("Conservation et conseils"), style="Heading3", avant=260))
                for libelle_x, valeur in extras:
                    corps.append(para(run(libelle_x + " : ", gras=True, taille=10.5, couleur=PROPOLIS) + run(valeur, taille=10.5), interligne=280, apres=80))

    # ---------------------------------------------------------------- 5. grille tarifaire
    corps.append(para(run("Récapitulatif", taille=10, gras=True, couleur=MIEL_FONCE, majuscules=True, espacement=40), saut=True, apres=60))
    corps.append(para(signet("tarifs", ident, run("Grille tarifaire")), style="Heading1", apres=240, bordure_bas=(MIEL, 12)))
    ident += 1
    col = [3900, 1900, 1500, 2338 - 0]
    col[-1] = LARGEUR_TEXTE - sum(col[:-1])
    entete = [cellule(para(run(t, gras=True, taille=10, couleur=MIEL), apres=0, aligne=a), w, fond=PROPOLIS, marges=(110, 140, 110, 140))
              for t, w, a in zip(("Produit", "Catégorie", "Contenance", "Prix"), col, (None, None, None, "right"))]
    lignes = [entete]
    i = 0
    for c in ordre:
        for f in groupes[c]:
            p = f.produit
            fond = "FBF3E1" if i % 2 == 0 else None
            lignes.append([
                cellule(para(run(f.nom_commercial or str(p), gras=True, taille=10.5) + run(f"\nLot {f.numero_lot}" if f.numero_lot else "", taille=9, couleur=GRIS), apres=0), col[0], fond=fond, marges=(90, 140, 90, 140)),
                cellule(para(run(p.get_categorie_produit_display(), taille=10), apres=0), col[1], fond=fond, marges=(90, 140, 90, 140), valign="center"),
                cellule(para(run(_quantite(p), taille=10), apres=0), col[2], fond=fond, marges=(90, 140, 90, 140), valign="center"),
                cellule(para(run(_prix(p), gras=True, taille=10.5, couleur=PROPOLIS), apres=0, aligne="right"), col[3], fond=fond, marges=(90, 140, 90, 140), valign="center"),
            ])
            i += 1
    corps.append(tableau(lignes, col, bordure=("E8DCC4", 6), interieur=("EFE5D2", 4), entete=True))
    corps.append(para(run("Prix unitaires en dinars tunisiens (TND), tels qu'enregistrés dans BeeFlow à la date d'édition du catalogue.",
                          taille=9, italique=True, couleur=GRIS), avant=160))
    corps.append('<w:p><w:pPr><w:sectPr><w:headerReference w:type="default" r:id="rIdEntete"/><w:footerReference w:type="default" r:id="rIdPied"/>'
                 '<w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134" w:header="567" w:footer="567" w:gutter="0"/>'
                 '</w:sectPr></w:pPr></w:p>')

    # ---------------------------------------------------------------- 6. quatrième de couverture
    corps.append(para(images.pleine_page(_quatrieme()), apres=0))
    corps.append(para(run("BeeFlow", police=TITRE, gras=True, taille=30, couleur=MIEL), aligne="center", avant=9300, apres=80))
    corps.append(para(run("La gestion apicole simple et moderne", taille=12, couleur="E8D9B8"), aligne="center", apres=600))
    corps.append(para(run(f"Catalogue généré le {maintenant.strftime('%d/%m/%Y à %H:%M')}", taille=10, couleur="BFAE8F"), aligne="center", apres=40))
    corps.append(para(run("Informations issues des fiches produits validées dans BeeFlow.", taille=10, couleur="BFAE8F"), aligne="center", apres=0))
    section_finale = ('<w:sectPr><w:headerReference w:type="default" r:id="rIdEnteteVide"/><w:footerReference w:type="default" r:id="rIdPiedVide"/>'
                      '<w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134" w:header="567" w:footer="567" w:gutter="0"/></w:sectPr>')

    document = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:document {NS}><w:body>{"".join(corps)}{section_finale}</w:body></w:document>'
    entete = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:hdr {NS}>'
              + para(run("BEEFLOW", gras=True, taille=8.5, couleur=MIEL_FONCE, espacement=40) + run("\t") + run("Catalogue des produits de la ruche", taille=8.5, couleur=GRIS, italique=True),
                     tabs=[("right", "none", LARGEUR_TEXTE)], bordure_bas=("E8DCC4", 6), apres=0) + "</w:hdr>")
    pied = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:ftr {NS}>'
            + para(run(edition, taille=8.5, couleur=GRIS) + run("\t") + champ("PAGE", "1", taille=8.5, gras=True, couleur=MIEL_FONCE)
                   + run(" / ", taille=8.5, couleur=GRIS) + champ("NUMPAGES", str(page_tarifs + 1), taille=8.5, couleur=GRIS),
                   tabs=[("right", "none", LARGEUR_TEXTE)], apres=0) + "</w:ftr>")
    vide_h = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:hdr {NS}><w:p/></w:hdr>'
    vide_f = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:ftr {NS}><w:p/></w:ftr>'

    ct_hf = ('<Override PartName="/word/{n}.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.{t}+xml"/>')
    rels_img = "".join(f'<Relationship Id="rIdImg{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/image{i}.png"/>'
                       for i in range(1, len(images.fichiers) + 1))
    rel = '<Relationship Id="{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/{t}" Target="{c}"/>'
    fichiers = {
        "[Content_Types].xml": ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
            '<Default Extension="png" ContentType="image/png"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
            '<Override PartName="/word/settings.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"/>'
            + ct_hf.format(n="header1", t="header") + ct_hf.format(n="header2", t="header") + ct_hf.format(n="footer1", t="footer") + ct_hf.format(n="footer2", t="footer")
            + '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/></Types>'),
        "_rels/.rels": ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/></Relationships>'),
        "docProps/core.xml": ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            f'<dc:title>{_t(titre)}</dc:title><dc:creator>BeeFlow</dc:creator><dc:language>fr-FR</dc:language>'
            f'<dcterms:created xsi:type="dcterms:W3CDTF">{maintenant.strftime("%Y-%m-%dT%H:%M:%S")}Z</dcterms:created></cp:coreProperties>'),
        "word/_rels/document.xml.rels": ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + rel.format(i="rIdStyles", t="styles", c="styles.xml") + rel.format(i="rIdSettings", t="settings", c="settings.xml")
            + rel.format(i="rIdEntete", t="header", c="header1.xml") + rel.format(i="rIdEnteteVide", t="header", c="header2.xml")
            + rel.format(i="rIdPied", t="footer", c="footer1.xml") + rel.format(i="rIdPiedVide", t="footer", c="footer2.xml")
            + rels_img + "</Relationships>"),
        "word/document.xml": document,
        "word/styles.xml": STYLES,
        "word/settings.xml": ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:settings xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                              '<w:defaultTabStop w:val="708"/><w:characterSpacingControl w:val="doNotCompress"/></w:settings>'),
        "word/header1.xml": entete, "word/header2.xml": vide_h, "word/footer1.xml": pied, "word/footer2.xml": vide_f,
    }
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for nom, contenu in fichiers.items():
            z.writestr(nom, contenu.encode("utf-8"))
        for i, donnees in enumerate(images.fichiers, 1):
            z.writestr(f"word/media/image{i}.png", donnees)
    buf.seek(0)
    return buf


CATEGORIES_LIBELLES = {"miel": "Miel", "pollen": "Pollen", "propolis": "Propolis", "gelee_royale": "Gelée royale", "cire": "Cire"}
