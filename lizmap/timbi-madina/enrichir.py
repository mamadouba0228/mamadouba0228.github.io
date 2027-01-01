"""Ajoute aux deux projets : actions (croisements PostGIS), fiches atlas, image satellite, filtres,
accrochage et infobulles.

À lancer en dernier, après creer_projet.py et creer_agents.py (et à relancer après eux) :
  "C:\\Program Files\\QGIS 3.34.8\\bin\\python-qgis-ltr.bat" enrichir.py
"""
import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")

import psycopg2
from qgis.core import *  # noqa: F403 - script PyQGIS
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor, QFont

ICI = Path(__file__).resolve().parent
SERVICE = "lizmap_local"
MM = QgsUnitTypes.LayoutMillimeters
REFERENCES = ("equipements", "lieux", "sites_touristiques", "batiments")
SERVICES = ("signalements", "adr_voies", "adr_adresses", "fon_parcelles", "dech_points", "env_zones",
            "env_atteintes", "res_lampadaires", "res_points_eau", "mar_sites", "mar_places")

# ---------- Base : district de chaque objet et fonction des actions ----------
with psycopg2.connect(service=SERVICE) as base, base.cursor() as sql:
    sql.execute("SELECT to_regprocedure('public.lizmap_get_data(json)')")
    assert sql.fetchone()[0], "Exécutez d'abord actions.sql avec un administrateur de la base."
    for table in REFERENCES:
        sql.execute(f"ALTER TABLE timbi.{table} ADD COLUMN IF NOT EXISTS district text")
        sql.execute(f"""UPDATE timbi.{table} o SET district = coalesce((SELECT d.nom FROM timbi.districts d
            WHERE ST_Intersects(d.geom, ST_PointOnSurface(o.geom)) LIMIT 1), 'Non rattaché')""")
    sql.execute("""CREATE OR REPLACE FUNCTION timbi_services.district() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          NEW.district := coalesce((SELECT d.nom FROM timbi.districts d
            WHERE ST_Intersects(d.geom, ST_PointOnSurface(NEW.geom)) LIMIT 1), 'Non rattaché');
          RETURN NEW;
        END $$""")
    for table in SERVICES:
        sql.execute(f"ALTER TABLE timbi_services.{table} ADD COLUMN IF NOT EXISTS district text")
        sql.execute(f"DROP TRIGGER IF EXISTS district ON timbi_services.{table}")
        sql.execute(f"CREATE TRIGGER district BEFORE INSERT OR UPDATE ON timbi_services.{table} "
                    "FOR EACH ROW EXECUTE FUNCTION timbi_services.district()")
    sql.execute((ICI / "analyses.sql").read_text(encoding="utf-8"))
base.close()

app = QgsApplication([], True)
app.initQgis()


def format_texte(taille, gras=False, couleur="#222222"):
    police = QFont("Arial")
    police.setBold(gras)
    f = QgsTextFormat()
    f.setFont(police)
    f.setSize(taille)
    f.setColor(QColor(couleur))
    return f


# L'impression atlas de Lizmap ignore la visibilité par groupe : la fiche se protège elle-même
AUTORISE = ("(strpos(coalesce(try(array_to_string(@lizmap_user_groups), @lizmap_user_groups), ''), 'foncier') > 0 "
            "OR strpos(coalesce(try(array_to_string(@lizmap_user_groups), @lizmap_user_groups), ''), 'superviseur') > 0 "
            "OR strpos(coalesce(try(array_to_string(@lizmap_user_groups), @lizmap_user_groups), ''), 'admins') > 0)")
SENSIBLES = ("Parcelles", "Atteintes à l'environnement", "Places de marché")


def fiche(projet, nom, couche, titre, lignes, avertissement, reservee=False):
    """Mise en page A4 en atlas : une page par objet de la couche."""
    gestion = projet.layoutManager()
    if gestion.layoutByName(nom):
        gestion.removeLayout(gestion.layoutByName(nom))
    page = QgsPrintLayout(projet)
    page.initializeDefaults()
    page.setName(nom)
    page.pageCollection().page(0).setPageSize("A4", QgsLayoutItemPage.Portrait)

    def poser(objet, x, y, l, h):
        page.addLayoutItem(objet)
        objet.attemptResize(QgsLayoutSize(l, h, MM))
        objet.attemptMove(QgsLayoutPoint(x, y, MM))
        return objet

    def etiquette(contenu, x, y, l, h, taille, gras=False, couleur="#222222"):
        e = QgsLayoutItemLabel(page)
        e.setText(contenu)
        e.setTextFormat(format_texte(taille, gras, couleur))
        e.setVAlign(Qt.AlignTop)
        return poser(e, x, y, l, h)

    etiquette(titre, 10, 8, 190, 12, 18, True, "#14395b")
    carte = QgsLayoutItemMap(page)
    carte.setId("carte")
    poser(carte, 10, 24, 190, 180)
    carte.zoomToExtent(projet.viewSettings().defaultViewExtent())
    carte.setAtlasDriven(True)
    carte.setAtlasScalingMode(QgsLayoutItemMap.Auto)
    carte.setAtlasMargin(1.5 if reservee else 0.15)
    carte.setFrameEnabled(True)
    exclues = [n for n in SENSIBLES if not (reservee and n == "Parcelles")]
    racine = projet.layerTreeRoot()
    carte.setLayers([c for c in racine.layerOrder()
                     if racine.findLayer(c.id()).isVisible() and c.name() not in exclues])
    carte.setKeepLayerSet(True)
    echelle = QgsLayoutItemScaleBar(page)
    echelle.setStyle("Single Box")
    echelle.setLinkedMap(carte)
    echelle.setUnits(QgsUnitTypes.DistanceMeters)
    echelle.setUnitLabel("m")
    echelle.setSegmentSizeMode(QgsScaleBarSettings.SegmentSizeFitWidth)
    echelle.setMaximumBarWidth(50)
    echelle.setNumberOfSegments(2)
    echelle.setNumberOfSegmentsLeft(0)
    echelle.setTextFormat(format_texte(8))
    nombres = QgsBasicNumericFormat()
    nombres.setNumberDecimalPlaces(0)
    echelle.setNumericFormat(nombres)
    echelle.setBackgroundEnabled(True)
    page.addLayoutItem(echelle)
    echelle.attemptMove(QgsLayoutPoint(13, 190, MM))
    if reservee:
        for objet in (carte, echelle):
            objet.dataDefinedProperties().setProperty(QgsLayoutObject.ExcludeFromExports,
                                                      QgsProperty.fromExpression("NOT " + AUTORISE))
    etiquette("\n".join(lignes), 10, 210, 190, 60, 11)
    etiquette(avertissement + "\nÉdité le [% format_date(now(), 'dd/MM/yyyy') %]. "
              "© les contributeurs d'OpenStreetMap.", 10, 275, 190, 14, 8, False, "#555555")
    atlas = page.atlas()
    atlas.setCoverageLayer(couche)
    atlas.setEnabled(True)
    assert gestion.addLayout(page)


def entree_mise_en_page(nom):
    # le module d'impression n'applique l'atlas qu'au format PDF
    return {"layout": nom, "enabled": True, "formats_available": ["pdf"], "default_format": "pdf",
            "dpi_available": ["100", "200", "300"], "default_dpi": "200"}


def traiter(nom_projet, agents):
    projet = QgsProject.instance()
    projet.clear()
    assert projet.read(str(ICI / f"{nom_projet}.qgs"))
    config = json.loads((ICI / f"{nom_projet}.qgs.cfg").read_text(encoding="utf-8"))

    def couche(nom):
        trouvees = projet.mapLayersByName(nom)
        assert len(trouvees) == 1, (nom, len(trouvees))
        return trouvees[0]

    # ----- champ district -----
    noms = ["Équipements", "Villages et hameaux", "Sites touristiques", "Bâtiments"]
    if agents:
        noms += [couche_.name() for couche_ in projet.mapLayers().values()
                 if isinstance(couche_, QgsVectorLayer) and 'table="timbi_services".' in couche_.source()]
    for nom in noms:
        c = couche(nom)
        c.dataProvider().reloadData()
        c.updateFields()
        i = c.fields().indexOf("district")
        assert i >= 0, nom
        c.setFieldAlias(i, "District")
        formulaire = c.editFormConfig()
        formulaire.setReadOnly(i, True)
        c.setEditFormConfig(formulaire)

    # ----- indicateurs de desserte par district -----
    districts = couche("Districts")
    districts.dataProvider().reloadData()
    districts.updateFields()
    for champ, alias in (("nb_loin_eau", "Bâtiments à plus de 500 m d’un point d’eau"),
                         ("nb_loin_ecole", "Bâtiments à plus de 2 km d’une école"),
                         ("detail_equipements", "Détail des équipements"), ("localites", "Localités"),
                         ("nb_sites", "Sites touristiques")):
        i = districts.fields().indexOf(champ)
        assert i >= 0, champ
        districts.setFieldAlias(i, alias)

    def graphique(uuid, titre, c, x, y, agregation, couleur):
        graphes = {k: v for k, v in config["datavizLayers"].items() if v["uuid"] != uuid}
        numero = max(map(int, graphes)) + 1
        graphes[str(numero)] = dict(
            graphes["0"], type="bar", title=titre, layerId=c.id(), x_field=x, aggregation=agregation, order=numero,
            uuid=uuid, traces=[{"color": couleur, "colorfield": "", "y_field": y, "z_field": ""}])
        config["datavizLayers"] = graphes

    graphique("loin_eau", "Bâtiments loin d’un point d’eau", districts, "nom", "nb_loin_eau", "sum", "#00a6ca")
    graphique("loin_ecole", "Bâtiments loin d’une école", districts, "nom", "nb_loin_ecole", "sum", "#6a3d9a")

    # ----- signalements ouverts depuis plus de 15 jours (agents) -----
    if agents:
        nom = "Signalements en retard"
        for ancienne in projet.mapLayersByName(nom):
            projet.removeMapLayer(ancienne.id())
        uri = QgsDataSourceUri()
        uri.setConnection(SERVICE, "", "", "")
        uri.setDataSource("timbi_services", "signalements_retard", "geom", "", "fid")
        uri.setSrid("4326")
        uri.setWkbType(QgsWkbTypes.Point)
        retard = QgsVectorLayer(uri.uri(False), nom, "postgres")
        assert retard.isValid()
        retard.setRenderer(QgsSingleSymbolRenderer(QgsMarkerSymbol.createSimple(
            {"name": "circle", "size": "5", "color": "0,0,0,0", "outline_color": "#d7191c",
             "outline_width": "1"})))
        for champ, alias in (("numero", "Numéro"), ("type", "Type"), ("priorite", "Priorité"), ("statut", "Statut"),
                             ("service_affecte", "Service"), ("district", "District"), ("cree_le", "Créé le"),
                             ("jours", "Ouvert depuis (jours)")):
            retard.setFieldAlias(retard.fields().indexOf(champ), alias)
        projet.addMapLayer(retard, False)
        projet.layerTreeRoot().findGroup("Saisie et suivi").insertLayer(0, retard)
        config["layers"][nom] = dict(config["layers"]["Signalements"], id=retard.id(), name=nom, title=nom)
        rang = config["attributeLayers"].get(nom, {}).get("order", len(config["attributeLayers"]))
        config["attributeLayers"][nom] = dict(config["attributeLayers"]["Signalements"], layerId=retard.id(),
                                              order=rang)
        graphique("retard_service", "Signalements en retard par service", retard, "service_affecte", "fid",
                  "count", "#d7191c")

    # ----- image satellite -----
    for ancienne in projet.mapLayersByName("Image satellite"):
        projet.removeMapLayer(ancienne.id())
    satellite = QgsRasterLayer(
        "type=xyz&url=https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/"
        "%7Bz%7D/%7By%7D/%7Bx%7D&zmin=0&zmax=17", "Image satellite", "wms")
    assert satellite.isValid()
    satellite.setAttribution("Image : Esri, Maxar, Earthstar Geographics")
    projet.addMapLayer(satellite, False)
    projet.layerTreeRoot().findGroup("baselayers").addLayer(satellite).setItemVisibilityChecked(False)
    config["layers"]["Image satellite"] = dict(config["layers"]["OpenStreetMap"], id=satellite.id(),
                                               name="Image satellite", title="Image satellite", toggled="False")

    # ----- filtres -----
    def filtre(titre, c, champ, genre="uniquevalues", forme="select"):
        numero = len(config["formFilterLayers"])
        entree = {"layerId": c.id(), "title": titre, "type": genre, "field": champ, "format": forme,
                  "order": numero, "provider": "postgres"}
        if genre == "date":
            entree.update(start_field=champ, end_field=champ)
        config["formFilterLayers"][str(numero)] = entree

    config["formFilterLayers"] = {k: v for k, v in config["formFilterLayers"].items()
                                  if v["field"] not in ("district", "priorite", "service_affecte", "cree_le")}
    filtre("Équipements : district", couche("Équipements"), "district")
    filtre("Bâtiments : district", couche("Bâtiments"), "district")
    filtre("Sites touristiques : district", couche("Sites touristiques"), "district")
    if agents:
        signalements = couche("Signalements")
        filtre("Signalements : district", signalements, "district")
        filtre("Signalements : priorité", signalements, "priorite", forme="checkboxes")
        filtre("Signalements : service affecté", signalements, "service_affecte")
        filtre("Signalements : date de création", signalements, "cree_le", genre="date")

    # ----- infobulles au survol -----
    bulles = [("Villages et hameaux", "nom"), ("Équipements", "nom"), ("Sites touristiques", "nom"),
              ("Districts", "nom")]
    if agents:
        bulles += [("Signalements", "numero"), ("Points de déchets", "numero"), ("Points d'eau", "nom")]
    config["tooltipLayers"] = {
        nom: {"layerId": couche(nom).id(), "fields": champ, "displayGeom": "False", "colorGeom": "blue",
              "template": "", "order": i} for i, (nom, champ) in enumerate(bulles)}

    # ----- accrochage à la saisie -----
    if agents:
        reperes = [couche(n).id() for n in ("Parcelles", "Voies", "Zones protégées", "Rues et pistes",
                                            "Limite de la sous-préfecture")]
        for nom in ("Parcelles", "Voies", "Zones protégées", "Adresses"):
            config["editionLayers"][nom].update(
                snap_vertices="True", snap_segments="True", snap_intersections="True", snap_layers=reperes,
                snap_vertices_tolerance=10, snap_segments_tolerance=10, snap_intersections_tolerance=10)

    # ----- fiches atlas -----
    lignes = ["Localités : [% \"localites\" %]",
              "Équipements : [% \"detail_equipements\" %]",
              "Sites touristiques : [% \"nb_sites\" %]",
              "Bâtiments : [% \"nb_batiments\" %]",
              "  à plus de 500 m d’un point d’eau connu : [% \"nb_loin_eau\" %]",
              "  à plus de 2 km d’une école connue : [% \"nb_loin_ecole\" %]"]
    if agents:
        ouverts = ("aggregate(layer:='Signalements', aggregate:='count', expression:=\"fid\", "
                   "filter:=\"district\" = attribute(@atlas_feature, 'nom') "
                   "AND \"statut\" NOT IN ('Traité', 'Rejeté'))")
        retards = ("aggregate(layer:='Signalements en retard', aggregate:='count', expression:=\"fid\", "
                   "filter:=\"district\" = attribute(@atlas_feature, 'nom'))")
        lignes.append(f"Signalements ouverts : [% {ouverts} %], dont depuis plus de 15 jours : [% {retards} %]")
    fiche(projet, "Fiche district", couche("Districts"), "District de [% \"nom\" %]", lignes,
          "Données à vérifier sur le terrain.")
    mises_en_page = [m for m in config["layouts"]["list"] if not m["layout"].startswith("Fiche ")]
    mises_en_page.append(entree_mise_en_page("Fiche district"))
    if agents:
        def reserve(expression, sinon="''"):
            return f"[% CASE WHEN {AUTORISE} THEN {expression} ELSE {sinon} END %]"

        fiche(projet, "Fiche parcelle", couche("Parcelles"),
              reserve("'Parcelle ' || \"numero\"", "'Fiche réservée au service foncier'"),
              [reserve("'District : ' || \"district\""),
               reserve("'Usage : ' || coalesce(\"usage\", '—')"),
               reserve("'Statut juridique : ' || coalesce(\"statut_juridique\", '—')"),
               reserve("'Référence de l’acte : ' || coalesce(\"reference_acte\", '—')"),
               reserve("'Titulaire : ' || coalesce(\"titulaire\", '—')"),
               reserve("'Superficie : ' || format_number(\"superficie_m2\", 0, 'fr') || ' m²'"),
               reserve("'État de la fiche : ' || coalesce(\"etat\", '—')")],
              "Document interne, ne constitue ni un titre de propriété ni un certificat.", reservee=True)
        mises_en_page.append(entree_mise_en_page("Fiche parcelle"))
    config["layouts"]["list"] = mises_en_page

    # ----- actions -----
    def action(nom, titre, couches, couleur):
        return {"name": nom, "title": titre, "icon": "icon-screenshot", "scope": "feature",
                "layers": [couche(n).id() for n in couches], "options": {},
                "style": {"circle-radius": 7, "circle-fill-color": couleur, "circle-stroke-color": "#ffffff",
                          "circle-stroke-width": 2, "fill-color": couleur + "73", "stroke-color": couleur,
                          "stroke-width": 2},
                "callbacks": [{"method": "zoom"}]}

    actions = [
        action("batiments_500m", "Bâtiments à moins de 500 m",
               ["Équipements"] + (["Points d'eau"] if agents else []), "#d9480f"),
        action("equipements_district", "Équipements du district", ["Districts"], "#2b8a3e"),
        action("batiments_loin_eau", "Bâtiments loin d’un point d’eau", ["Districts"], "#0b7285"),
        action("batiments_loin_ecole", "Bâtiments loin d’une école", ["Districts"], "#5f3dc4")]
    (ICI / f"{nom_projet}.qgs.action").write_text(json.dumps(actions, ensure_ascii=False, indent=2), encoding="utf-8")

    assert projet.write(), projet.error()
    (ICI / f"{nom_projet}.qgs.cfg").write_text(json.dumps(config, indent=4), encoding="utf-8")
    assert "password=" not in (ICI / f"{nom_projet}.qgs").read_text(encoding="utf-8")
    print(nom_projet, ": filtres", len(config["formFilterLayers"]), "| actions", len(actions),
          "| mises en page", [m["layout"] for m in mises_en_page])


traiter("timbi_madina", False)
traiter("timbi_agents", True)
app.exitQgis()
