"""Charge timbi_madina.gpkg dans PostGIS (schéma « timbi »), construit le projet QGIS et la configuration Lizmap.

La connexion passe par le service PostgreSQL « lizmap_local » : aucun mot de passe n'est écrit ici.
Attention : le script réécrit le projet ; après des retouches à la main dans QGIS, ne plus le relancer.

Lancer avec : "C:\\Program Files\\QGIS 3.34.8\\bin\\python-qgis-ltr.bat" creer_projet.py
"""
import base64
import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")

import psycopg2
from osgeo import gdal
from qgis.core import *  # noqa: F403 - script PyQGIS
from qgis.PyQt.QtCore import Qt, QSize
from qgis.PyQt.QtGui import QColor, QFont

gdal.UseExceptions()
ICI = Path(__file__).resolve().parent
GPKG = ICI / "timbi_madina.gpkg"
PROJET = ICI / "timbi_madina.qgs"
NORD = ICI.parent / "annecy-crues" / "symbole_nord.png"
SERVICE, SCHEMA, TITRE = "lizmap_local", "timbi", "WebSIG de la commune rurale de Timbi Madina"
MM = QgsUnitTypes.LayoutMillimeters

# table : (nom de la couche, type de géométrie, alias des champs)
COUCHES = {
    "sites_touristiques": ("Sites touristiques", "Point", {"nom": "Site"}),
    "equipements": ("Équipements", "Point", {"categorie": "Catégorie", "nom": "Nom"}),
    "lieux": ("Villages et hameaux", "Point", {"nom": "Localité", "type": "Type"}),
    "routes": ("Routes principales", "LineString", {"nom": "Route", "longueur_km": "Longueur (km)"}),
    "chemins_osm": ("Rues et pistes", "LineString", {"nom": "Nom", "classe": "Classe"}),
    "rivieres": ("Rivières", "LineString", {"nom": "Rivière", "longueur_km": "Longueur dans la zone (km)"}),
    "batiments": ("Bâtiments", "Polygon", {"nom": "Nom"}),
    "limite": ("Limite de la sous-préfecture", "Polygon", {"nom": "Nom", "superficie_km2": "Superficie (km²)"}),
    "courbes": ("Courbes de niveau", "LineString", {"altitude": "Altitude (m)", "type": "Type"}),
    "districts": ("Districts", "Polygon", {"nom": "District", "nb_batiments": "Bâtiments", "nb_equipements": "Équipements"}),
}

app = QgsApplication([], True)
app.initQgis()

# ---------- PostGIS ----------
with psycopg2.connect(service=SERVICE) as base, base.cursor() as sql:
    sql.execute("CREATE EXTENSION IF NOT EXISTS postgis")
    sql.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
base.close()
for table, (_, geometrie, _a) in COUCHES.items():
    gdal.VectorTranslate(f"PG:service={SERVICE}", str(GPKG), format="PostgreSQL", layers=[table],
                         accessMode="overwrite", layerName=f"{SCHEMA}.{table}",
                         geometryType=geometrie.upper(),
                         layerCreationOptions=["GEOMETRY_NAME=geom", "FID=fid"])
# statistiques par district
with psycopg2.connect(service=SERVICE) as base, base.cursor() as sql:
    for colonne, table in (("nb_batiments", "batiments"), ("nb_equipements", "equipements")):
        sql.execute(f"ALTER TABLE {SCHEMA}.districts ADD COLUMN {colonne} integer")
        sql.execute(f"UPDATE {SCHEMA}.districts d SET {colonne} = (SELECT count(*) FROM {SCHEMA}.{table} o "
                    "WHERE ST_Within(ST_PointOnSurface(o.geom), d.geom))")
    # pas d'inondation à Timbi Madina (connaissance du terrain) : l'aléa calculé par relief.py n'est pas publié
    sql.execute(f"ALTER TABLE {SCHEMA}.batiments DROP COLUMN IF EXISTS alea")
    sql.execute(f"DROP TABLE IF EXISTS {SCHEMA}.zones_inondables")
base.close()

# ---------- Projet ----------
projet = QgsProject.instance()
projet.setFileName(str(PROJET))
projet.setTitle(TITRE)
web = QgsCoordinateReferenceSystem("EPSG:3857")
projet.setCrs(web)
c = {}
for table, (nom, geometrie, alias) in COUCHES.items():
    uri = QgsDataSourceUri()
    uri.setConnection(SERVICE, "", "", "")
    uri.setDataSource(SCHEMA, table, "geom", "", "fid")
    uri.setSrid("4326")
    uri.setWkbType(QgsWkbTypes.parseType(geometrie))
    couche = QgsVectorLayer(uri.uri(False), nom, "postgres")
    assert couche.isValid(), table
    for champ, libelle in alias.items():
        couche.setFieldAlias(couche.fields().indexOf(champ), libelle)
    projet.addMapLayer(couche, False)
    c[table] = couche


def trait(*couches_de_trait):
    """Ligne faite de traits superposés : (couleur, largeur, style)."""
    symbole = QgsLineSymbol()
    symbole.deleteSymbolLayer(0)
    for couleur, largeur, style in couches_de_trait:
        symbole.appendSymbolLayer(QgsSimpleLineSymbolLayer.create({
            "line_color": couleur, "line_width": str(largeur), "line_style": style,
            "capstyle": "round", "joinstyle": "round"}))
    return symbole


def aplat(couleur, contour="0,0,0,0", epaisseur=0.1, style="solid"):
    return QgsFillSymbol.createSimple({"color": couleur, "outline_color": contour,
                                       "outline_width": str(epaisseur), "outline_style": style})


def categories(couche, champ, valeurs):
    couche.setRenderer(QgsCategorizedSymbolRenderer(
        champ, [QgsRendererCategory(v, s, lib) for v, lib, s in valeurs]))


def etiquettes(couche, champ, taille, couleur, gras=False, italique=False, le_long=False,
               echelle_min=0):
    police = QFont("Arial")
    police.setBold(gras)
    police.setItalic(italique)
    texte = QgsTextFormat()
    texte.setFont(police)
    texte.setSize(taille)
    texte.setColor(QColor(couleur))
    halo = QgsTextBufferSettings()
    halo.setEnabled(True)
    halo.setSize(1)
    texte.setBuffer(halo)
    reglage = QgsPalLayerSettings()
    reglage.fieldName = champ
    reglage.setFormat(texte)
    if le_long:
        reglage.placement = QgsPalLayerSettings.Curved
        reglage.lineSettings().setMergeLines(True)
    elif couche.geometryType() == QgsWkbTypes.PointGeometry:
        reglage.placement = QgsPalLayerSettings.OrderedPositionsAroundPoint
        reglage.dist = 1.8
    if echelle_min:
        reglage.scaleVisibility = True
        reglage.minimumScale = echelle_min
        reglage.maximumScale = 0
    couche.setLabeling(QgsVectorLayerSimpleLabeling(reglage))
    couche.setLabelsEnabled(True)


def bulle(couche, titre, lignes):
    corps = "".join(f"<tr><th style='text-align:left;padding-right:10px'>{lib}</th><td>[% {e} %]</td></tr>"
                    for lib, e in lignes)
    couche.setMapTipTemplate(f"<h4>{titre}</h4><table>{corps}</table>")


NOMME = "coalesce(\"nom\", 'non renseigné')"

c["limite"].setRenderer(QgsSingleSymbolRenderer(aplat("0,0,0,0", "20,20,20,255", 0.8)))
c["districts"].setRenderer(QgsSingleSymbolRenderer(aplat("244,241,230,0", "120,110,90,255", 0.3, "dash")))
etiquettes(c["districts"], "nom", 9, "#6b5b3e", italique=True)
bulle(c["districts"], "District", [("Nom", NOMME)])
c["batiments"].setRenderer(QgsSingleSymbolRenderer(aplat("139,115,100,255", "100,80,70,255", 0.05)))
c["batiments"].setScaleBasedVisibility(True)
c["batiments"].setMinimumScale(100000)
c["rivieres"].setRenderer(QgsSingleSymbolRenderer(trait(("31,120,180,255", 0.6, "solid"))))
etiquettes(c["rivieres"], "nom", 8.5, "#1f5f99", italique=True, le_long=True)
bulle(c["rivieres"], "Rivière", [("Nom", NOMME), ("Longueur (km)", '"longueur_km"')])
categories(c["chemins_osm"], "classe", [
    ("Route principale", "Route principale (OSM)", trait(("0,0,0,255", 1.0, "solid"), ("255,255,255,255", 0.6, "solid"))),
    ("Route secondaire", "Route secondaire", trait(("80,80,80,255", 0.8, "solid"), ("255,255,255,255", 0.45, "solid"))),
    ("Rue", "Rue", trait(("130,130,130,255", 0.55, "solid"), ("255,255,255,255", 0.3, "solid"))),
    ("Piste", "Piste", trait(("140,90,40,255", 0.4, "dash"))),
    ("Sentier", "Sentier", trait(("140,90,40,255", 0.25, "dot")))])
# routes : blanches à bordures noires
c["routes"].setRenderer(QgsSingleSymbolRenderer(trait(("0,0,0,255", 1.6, "solid"), ("255,255,255,255", 0.9, "solid"))))
routes_symbole = c["routes"].renderer().symbol()
for niveau, couche_trait in enumerate(routes_symbole.symbolLayers()):
    couche_trait.setRenderingPass(niveau)  # toutes les bordures sous tous les remplissages
c["routes"].renderer().setUsingSymbolLevels(True)
etiquettes(c["routes"], "nom", 8, "#222222", le_long=True, echelle_min=150000)
bulle(c["routes"], "Route", [("Nom", NOMME), ("Longueur (km)", '"longueur_km"')])


def point(forme, couleur, taille):
    return QgsMarkerSymbol.createSimple({"name": forme, "color": couleur, "size": str(taille),
                                         "outline_color": "255,255,255,255", "outline_width": "0.4"})


SVG = Path(QgsApplication.pkgDataPath()) / "svg"
LETTRE_H = (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
            b'<path d="M18 8h20v32h24V8h20v84H62V60H38v32H18z" fill="param(fill)"/></svg>')


def chercher_svg(nom):
    return next(SVG.rglob(nom)).read_bytes()


def pictogramme(couleur, image, carre=False):
    fond = QgsSimpleMarkerSymbolLayer()
    fond.setShape(QgsSimpleMarkerSymbolLayer.Square if carre else QgsSimpleMarkerSymbolLayer.Circle)
    fond.setSize(5.2 if carre else 5.6)
    fond.setColor(QColor(couleur))
    fond.setStrokeColor(QColor("white"))
    fond.setStrokeWidth(0.4)
    marque = QgsMarkerSymbol([fond])
    # image incluse dans le projet : elle s'affiche à l'identique sur le serveur
    dessin = QgsSvgMarkerSymbolLayer("base64:" + base64.b64encode(image).decode())
    dessin.setSize(3.5)
    dessin.setFillColor(QColor("white"))
    dessin.setStrokeColor(QColor("white"))
    dessin.setStrokeWidth(0)
    marque.appendSymbolLayer(dessin)
    return marque


categories(c["equipements"], "categorie", [
    ("Santé", "Santé", pictogramme("#00785a", LETTRE_H, carre=True)),
    ("Enseignement", "Enseignement", pictogramme("#54278f", chercher_svg("education_school.svg"))),
    ("Lieu de culte", "Mosquée et lieu de culte", pictogramme("#222222", chercher_svg("religion=muslim.svg"))),
    ("Marché et commerce", "Marché et commerce", pictogramme("#c51b8a", chercher_svg("shop=convenience.svg"))),
    ("Point d'eau", "Point d'eau", pictogramme("#1f6fb2", chercher_svg("food_drinkingtap.svg"))),
    ("Administration", "Administration", pictogramme("#8c510a", chercher_svg("flag.svg")))])
bulle(c["equipements"], '[% "categorie" %]', [("Nom", NOMME)])
c["lieux"].setRenderer(QgsSingleSymbolRenderer(point("circle", "20,20,20,255", 2.6)))
etiquettes(c["lieux"], "nom", 10, "#111111", gras=True)
bulle(c["lieux"], '[% "nom" %]', [("Type", "CASE WHEN \"type\"='village' THEN 'Village' ELSE 'Hameau' END")])
c["sites_touristiques"].setRenderer(QgsSingleSymbolRenderer(point("star", "230,85,13,255", 5)))
etiquettes(c["sites_touristiques"], "nom", 8.5, "#a63603", echelle_min=80000)
bulle(c["sites_touristiques"], "Site touristique", [("Nom", NOMME)])

fond = QgsRasterLayer("type=xyz&url=https://tile.openstreetmap.org/%7Bz%7D/%7Bx%7D/%7By%7D.png&zmin=0&zmax=19",
                      "OpenStreetMap", "wms")
projet.addMapLayer(fond, False)
# relief : courbes et rasters, masqués à l'ouverture
categories(c["courbes"], "type", [
    ("Maîtresse", "Tous les 100 m", trait(("140,109,70,255", 0.35, "solid"))),
    ("Intermédiaire", "Tous les 20 m", trait(("140,109,70,170", 0.15, "solid")))])
etiquettes(c["courbes"], "CASE WHEN \"type\" = 'Maîtresse' THEN \"altitude\" END", 7, "#6b5130",
           le_long=True, echelle_min=40000)
reglage = c["courbes"].labeling().settings()
reglage.isExpression = True
c["courbes"].setLabeling(QgsVectorLayerSimpleLabeling(reglage))


def raster(nom, titre):
    couche = QgsRasterLayer(f"./relief/{nom}.tif" if False else str(ICI / "relief" / f"{nom}.tif"), titre)
    assert couche.isValid(), nom
    projet.addMapLayer(couche, False)
    return couche


pentes = raster("pentes", "Pentes")
classes = [(1, "Faible (< 5 %)", "#f7f7f700"), (2, "Modérée (5 à 15 %)", "#ffd43b"),
           (3, "Forte (15 à 30 %)", "#f76707"), (4, "Très forte (30 % et plus)", "#c92a2a")]
palette = [QgsPalettedRasterRenderer.Class(v, QColor(0, 0, 0, 0) if v == 1 else QColor(coul), lib)
           for v, lib, coul in classes]
pentes.setRenderer(QgsPalettedRasterRenderer(pentes.dataProvider(), 1, palette))
pentes.renderer().setOpacity(0.6)
# relief coloré par altitude (rendu de la carte de l'atlas), produit par relief.py
ombrage = raster("relief_couleur", "Relief")
couleurs = QgsMultiBandColorRenderer(ombrage.dataProvider(), 1, 2, 3)
couleurs.setAlphaBand(4)
ombrage.setRenderer(couleurs)
MASQUEES = ("courbes",)
ORDRE = list(COUCHES)  # de haut en bas
racine = projet.layerTreeRoot()
for table in ORDRE:
    racine.addLayer(c[table])
for table in MASQUEES:
    racine.findLayer(c[table].id()).setItemVisibilityChecked(False)
for r_ in (pentes, ombrage):
    racine.addLayer(r_).setItemVisibilityChecked(False)
racine.addGroup("baselayers").addLayer(fond)

emprise = QgsCoordinateTransform(c["limite"].crs(), web, projet).transformBoundingBox(c["limite"].extent())
emprise.scale(1.08)
bornes = [emprise.xMinimum(), emprise.yMinimum(), emprise.xMaximum(), emprise.yMaximum()]
projet.viewSettings().setDefaultViewExtent(QgsReferencedRectangle(emprise, web))
projet.writeEntry("WMSServiceCapabilities", "/", True)
projet.writeEntry("WMSServiceTitle", "/", TITRE)
projet.writeEntry("WMSServiceAbstract", "/", "Carte de la sous-préfecture de Timbi Madina (préfecture de Pita, Guinée). "
                  "Sources : enquêtes de terrain, OpenStreetMap et MNT Copernicus GLO-30.")
projet.writeEntry("WMSExtent", "/", [str(v) for v in bornes])
projet.writeEntry("WMSCrsList", "/", ["EPSG:3857", "EPSG:4326", "EPSG:32628"])
projet.writeEntry("WFSLayers", "/", [c[t].id() for t in ORDRE])
for t in ORDRE:
    projet.writeEntry("WFSLayersPrecision", "/" + c[t].id(), 8)
projet.writeEntryBool("Paths", "/Absolute", False)

# ---------- Mise en page A4 ----------
page = QgsPrintLayout(projet)
page.initializeDefaults()
page.setName("A4 portrait")
page.pageCollection().page(0).setPageSize("A4", QgsLayoutItemPage.Portrait)


def poser(objet, x, y, l, h):
    page.addLayoutItem(objet)
    objet.attemptResize(QgsLayoutSize(l, h, MM))
    objet.attemptMove(QgsLayoutPoint(x, y, MM))
    return objet


def format_texte(taille, gras=False, couleur="#222222"):
    police = QFont("Arial")
    police.setBold(gras)
    f = QgsTextFormat()
    f.setFont(police)
    f.setSize(taille)
    f.setColor(QColor(couleur))
    return f


def etiquette(ident, contenu, x, y, l, h, taille, gras=False, couleur="#222222"):
    e = QgsLayoutItemLabel(page)
    e.setId(ident)
    e.setText(contenu)
    e.setTextFormat(format_texte(taille, gras, couleur))
    e.setVAlign(Qt.AlignVCenter)
    return poser(e, x, y, l, h)


etiquette("titre", TITRE, 8, 5, 194, 11, 19, True, "#14395b")
carte = QgsLayoutItemMap(page)
carte.setId("carte")
poser(carte, 8, 19, 138, 268)
carte.zoomToExtent(emprise)
carte.setFrameEnabled(True)
legende = QgsLayoutItemLegend(page)
legende.setTitle("Légende")
legende.setLinkedMap(carte)
legende.setAutoUpdateModel(False)
groupe = legende.model().rootGroup()
groupe.removeChildNode(groupe.findGroup("baselayers"))
for noeud in list(groupe.children()):
    if noeud.name() in ("Courbes de niveau", "Pentes", "Relief"):
        groupe.removeChildNode(noeud)
legende.rstyle(QgsLegendStyle.Title).setTextFormat(format_texte(11, True))
legende.rstyle(QgsLegendStyle.Subgroup).setTextFormat(format_texte(8.5, True))
legende.rstyle(QgsLegendStyle.SymbolLabel).setTextFormat(format_texte(7.5))
legende.setSymbolWidth(5)
legende.setSymbolHeight(3.2)
poser(legende, 149, 19, 55, 200)
echelle = QgsLayoutItemScaleBar(page)
echelle.setStyle("Single Box")
echelle.setLinkedMap(carte)
echelle.setUnits(QgsUnitTypes.DistanceKilometers)
echelle.setUnitLabel("km")
echelle.setUnitsPerSegment(2)
echelle.setNumberOfSegments(2)
echelle.setNumberOfSegmentsLeft(0)
echelle.setHeight(2.5)
echelle.setTextFormat(format_texte(8))
page.addLayoutItem(echelle)
echelle.update()
echelle.attemptMove(QgsLayoutPoint(12, 275, MM))
nord = QgsLayoutItemPicture(page)
nord.setPicturePath(str(ICI / "symbole_nord.png"))
poser(nord, 130, 22, 13, 18)
etiquette("", "Sources : enquêtes de terrain,\n© les contributeurs d'OpenStreetMap,\nRelief : SRTM (NASA / USGS),\nCopernicus GLO-30 © DLR, Airbus.\n\nAuteur : Mamadou BA",
          149, 255, 55, 32, 7.5, False, "#555555")
(ICI / "symbole_nord.png").write_bytes(NORD.read_bytes())
nord.setPicturePath(str(ICI / "symbole_nord.png"))
assert projet.layoutManager().addLayout(page)
assert projet.write(), projet.error()

reglages = QgsLayoutExporter.ImageExportSettings()
reglages.dpi = 130
assert QgsLayoutExporter(page).exportToImage(str(ICI / "apercu.png"), reglages) == QgsLayoutExporter.Success

# ---------- Configuration Lizmap ----------
modele = json.loads((ICI.parent / "annecy-crues" / "annecy_crues.qgs.cfg").read_text(encoding="utf-8"))
options = modele["options"]
options.update(bbox=[str(v) for v in bornes], initialExtent=bornes, mapScales=[2500, 5000, 10000, 25000, 50000, 100000, 200000],
               minScale=2500, maxScale=200000, popupLocation="dock", datavizLocation="dock",
               measure="True", draw="True", geolocation="True", externalSearch="nominatim")
modele_couche = modele["layers"]["Communes"]
COURTS = {"limite": "Limite", "districts": "Districts"}
couches_cfg = {}
for ordre, table in enumerate(ORDRE):
    couche = c[table]
    nom = couche.name()
    e = couche.extent()
    entree = dict(modele_couche)
    entree.update(id=couche.id(), name=nom, title=nom, crs="EPSG:4326",
                  geometryType={0: "point", 1: "line", 2: "polygon"}[int(couche.geometryType())],
                  extent=[e.xMinimum(), e.yMinimum(), e.xMaximum(), e.yMaximum()],
                  toggled="False" if table in MASQUEES else "True", popup="False" if table in ("limite", "batiments", "chemins_osm") else "True")
    couches_cfg[nom] = entree
for r_ in (pentes, ombrage):
    e = r_.extent()
    entree = dict(modele_couche)
    entree.update(id=r_.id(), name=r_.name(), title=r_.name(), crs="EPSG:4326", toggled="False", popup="False",
                  extent=[e.xMinimum(), e.yMinimum(), e.xMaximum(), e.yMaximum()])
    entree.pop("geometryType", None)
    couches_cfg[r_.name()] = entree
for nom in ("baselayers", "OpenStreetMap"):
    entree = dict(modele["layers"][nom])
    if nom == "OpenStreetMap":
        entree.update(id=fond.id())
    couches_cfg[nom] = entree
TABLES = ["lieux", "districts", "equipements", "sites_touristiques", "routes", "rivieres"]
modele["layers"] = couches_cfg
modele["metadata"]["instance_target_repository"] = "timbi"
modele["attributeLayers"] = {
    c[t].name(): {"layerId": c[t].id(), "primaryKey": "fid", "export_enabled": True, "pivot": "False",
                  "hideAsChild": "False", "hideLayer": "False", "custom_config": "False", "order": i}
    for i, t in enumerate(TABLES)}
modele["locateByLayer"] = {
    c[t].name(): {"layerId": c[t].id(), "fieldName": champ, "displayGeom": "True", "minLength": 0,
                  "filterOnLocate": "False", "order": i}
    for i, (t, champ) in enumerate([("lieux", "nom"), ("districts", "nom"), ("sites_touristiques", "nom")])}
modele["formFilterLayers"] = {"0": {
    "layerId": c["equipements"].id(), "title": "Catégorie d'équipement", "type": "uniquevalues",
    "field": "categorie", "format": "checkboxes", "order": 0, "provider": "postgres"}}
modele["datavizLayers"] = {"0": {
    "type": "bar", "title": "Équipements par catégorie", "layerId": c["equipements"].id(),
    "x_field": "categorie", "aggregation": "count",
    "traces": [{"color": "#1f6fb2", "colorfield": "", "y_field": "fid", "z_field": ""}],
    "popup_display_child_plot": "False", "trigger_filter": True, "stacked": "False", "horizontal": "True",
    "only_show_child": "False", "display_legend": "False", "display_when_layer_visible": "False",
    "uuid": "equipements_plot_bar", "order": 0}}
for i, (champ, titre) in enumerate([("nb_batiments", "Bâtiments par district"),
                                    ("nb_equipements", "Équipements par district")], start=1):
    modele["datavizLayers"][str(i)] = dict(modele["datavizLayers"]["0"], type="bar", title=titre,
        layerId=c["districts"].id(), x_field="nom", aggregation="sum", order=i, uuid=f"districts_{champ}",
        traces=[{"color": "#1f6fb2", "colorfield": "", "y_field": champ, "z_field": ""}])
modele["filter_by_polygon"] = {"config": {"polygon_layer_id": c["limite"].id(), "group_field": "fid",
                                          "filter_by_user": False}, "layers": []}
modele["layouts"] = {"config": {"default_popup_print": False},
                     "list": [{"layout": "A4 portrait", "enabled": True, "formats_available": ["pdf", "png", "jpg"],
                               "default_format": "pdf", "dpi_available": ["100", "200", "300"], "default_dpi": "200"}]}
(ICI / "timbi_madina.qgs.cfg").write_text(json.dumps(modele, indent=4), encoding="utf-8")

assert "password=" not in PROJET.read_text(encoding="utf-8")
for t in ORDRE:
    print(c[t].name(), sum(1 for _ in c[t].getFeatures()))
app.exitQgis()
