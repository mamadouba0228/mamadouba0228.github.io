"""Espace agents de Timbi Madina : tables des services (schéma « timbi_services »), projet et configuration Lizmap.

Organisation reprise du WebSIG de Labé : saisie et suivi des signalements pour tous les agents, un jeu de
fiches par service communal, des superviseurs qui voient tout et valident.
Les tables sont créées si elles n'existent pas et ne sont jamais vidées : les saisies sont conservées.
La carte publique (timbi_madina) n'est pas modifiée.

À lancer après creer_projet.py :
  "C:\\Program Files\\QGIS 3.34.8\\bin\\python-qgis-ltr.bat" creer_agents.py
"""
import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import psycopg2
from qgis.core import *  # noqa: F403 - script PyQGIS
from qgis.PyQt.QtCore import Qt

ICI = Path(__file__).resolve().parent
SERVICE, SCHEMA = "lizmap_local", "timbi_services"

SERVICES = {"adressage": "Adressage", "foncier": "Foncier", "dechets": "Déchets",
            "environnement": "Environnement", "reseaux": "Réseaux (éclairage, eau)",
            "marches": "Marchés et gares routières"}
GROUPES = dict(SERVICES, agents="Agents (saisie et suivi)", superviseur="Superviseurs")
ENCADRANTS = ["superviseur", "admins"]
TOUS = list(GROUPES) + ["admins"]


def choix(*valeurs, defaut=None, obligatoire=True):
    return ("liste", list(valeurs), defaut or valeurs[0], obligatoire)


TEXTE, LONG, ENTIER, NOMBRE, DATE, PHOTO, OUINON = "texte", "long", "entier", "nombre", "date", "photo", "ouinon"

# table : titre, géométrie, service (None = tous les agents), sensible, préfixe du numéro, couleur, champs
TABLES = {
    "signalements": ("Signalements", "Point", None, False, "SG", "#e31a1c", [
        ("type", "Type", choix("Voirie dégradée", "Dépôt de déchets", "Point d'eau en panne", "Éclairage en panne",
                               "Atteinte à l'environnement", "Litige foncier", "Autre")),
        ("description", "Description", LONG),
        ("priorite", "Priorité", choix("Basse", "Normale", "Haute", "Urgente", defaut="Normale")),
        ("statut", "Statut", choix("À valider", "Validé", "Affecté", "En cours", "Traité", "Rejeté")),
        ("service_affecte", "Service affecté", choix(*SERVICES.values(), obligatoire=False)),
        ("echeance", "Échéance", DATE), ("motif_rejet", "Motif du rejet", TEXTE), ("photo", "Photo", PHOTO)]),
    "adr_voies": ("Voies", "LineString", "adressage", False, "VO", "#1f78b4", [
        ("type_voie", "Type de voie", choix("Rue", "Avenue", "Boulevard", "Route", "Impasse", "Allée", "Place")),
        ("nom", "Nom", TEXTE),
        ("statut_nom", "Statut du nom", choix("Sans nom", "Nom d'usage", "Proposé", "Officiel")),
        ("deliberation", "Délibération du conseil", TEXTE)]),
    "adr_adresses": ("Adresses", "Point", "adressage", False, "AD", "#08519c", [
        ("voie", "Voie", TEXTE), ("numero_porte", "Numéro de porte", ENTIER), ("complement", "Complément", TEXTE),
        ("statut", "Statut", choix("Proposée", "Validée", "Plaque posée"))]),
    "fon_parcelles": ("Parcelles", "Polygon", "foncier", True, "TM", "#b15928", [
        ("usage", "Usage", choix("Habitation", "Commerce", "Mixte", "Équipement public", "Culte", "Agricole",
                                 "Espace vert", "Réserve", "Non bâti", "Autre")),
        ("statut_juridique", "Statut juridique", choix("Non documenté", "Titre foncier", "Permis d'habiter",
                                                       "Attestation de cession", "Acte coutumier", "Domaine public",
                                                       "Réserve communale")),
        ("reference_acte", "Référence de l'acte", TEXTE), ("date_acte", "Date de l'acte", DATE),
        ("titulaire", "Titulaire", TEXTE), ("litige", "Litige en cours", OUINON),
        ("etat", "État de la fiche", choix("Provisoire", "Enregistrée", "Archivée")),
        ("observations", "Observations", LONG)]),
    "dech_points": ("Points de déchets", "Point", "dechets", False, "DS", "#33a02c", [
        ("type", "Type", choix("Dépôt sauvage", "Dépotoir autorisé", "Bac / conteneur", "Point de regroupement",
                               "Centre de transfert", "Décharge finale")),
        ("nom", "Nom", TEXTE), ("etat", "État", choix("Actif", "Saturé", "Fermé", "Résorbé")),
        ("volume_m3", "Volume présent (m³)", NOMBRE), ("capacite_m3", "Capacité (m³)", NOMBRE),
        ("acces", "Accès", choix("Camion", "Tricycle", "Charrette / à pied")),
        ("description", "Description", LONG), ("photo", "Photo", PHOTO)]),
    "env_zones": ("Zones protégées", "Polygon", "environnement", False, "ZP", "#006d2c", [
        ("type", "Type", choix("Berge de cours d'eau", "Périmètre de source", "Bas-fond / zone humide", "Pente forte",
                               "Forêt classée", "Boisement", "Espace vert", "Zone de reboisement", "Autre")),
        ("nom", "Nom", TEXTE),
        ("regle", "Règle", choix("Protection intégrale", "Inconstructible", "Constructible sous conditions",
                                 defaut="Inconstructible")),
        ("reference", "Arrêté ou plan de référence", TEXTE), ("observations", "Observations", LONG)]),
    "env_atteintes": ("Atteintes à l'environnement", "Point", "environnement", True, "AE", "#cab2d6", [
        ("type", "Type", choix("Coupe abusive d'arbres", "Feu de brousse", "Extraction de sable ou de gravier",
                               "Construction ou occupation de berge", "Rejet d'eaux usées",
                               "Pollution d'une source ou d'un cours d'eau", "Érosion / ravinement",
                               "Carrière sauvage", "Autre")),
        ("statut", "Statut", choix("Signalée", "Constatée", "Mise en demeure", "Sanctionnée", "Remise en état",
                                   "Close", "Classée sans suite")),
        ("gravite", "Gravité", choix("Faible", "Moyenne", "Grave", defaut="Moyenne")),
        ("description", "Description", LONG), ("responsable", "Personne ou entreprise en cause", TEXTE),
        ("echeance", "Délai de mise en demeure", DATE), ("amende_gnf", "Amende (GNF)", NOMBRE),
        ("photo", "Photo", PHOTO)]),
    "res_lampadaires": ("Lampadaires", "Point", "reseaux", False, "LP", "#ffb000", [
        ("alimentation", "Alimentation", choix("Solaire", "Réseau électrique")),
        ("etat", "État", choix("En service", "En panne", "Hors service", "Volé / détruit")),
        ("gestionnaire", "Gestionnaire", TEXTE), ("date_pose", "Date de pose", DATE),
        ("observations", "Observations", LONG), ("photo", "Photo", PHOTO)]),
    "res_points_eau": ("Points d'eau", "Point", "reseaux", False, "BF", "#00a6ca", [
        ("type", "Type", choix("Borne-fontaine", "Kiosque à eau", "Forage équipé (pompe)", "Puits", "Source aménagée")),
        ("nom", "Nom", TEXTE), ("etat", "État", choix("En service", "Débit faible", "En panne", "Fermée")),
        ("gestionnaire", "Gestionnaire", TEXTE), ("prix_gnf", "Prix du bidon de 20 L (GNF)", NOMBRE),
        ("observations", "Observations", LONG), ("photo", "Photo", PHOTO)]),
    "mar_sites": ("Marchés et gares", "Point", "marches", False, "MA", "#d01c8b", [
        ("type", "Type", choix("Marché quotidien", "Marché hebdomadaire", "Marché à bétail", "Gare routière")),
        ("nom", "Nom", TEXTE), ("etat", "État", choix("En activité", "En travaux", "Fermé")),
        ("gestion", "Gestion", choix("Régie communale", "Concession", "Syndicat ou association", "Autre")),
        ("jours", "Jours d'affluence", TEXTE), ("tarif_ticket_gnf", "Ticket journalier (GNF)", NOMBRE),
        ("observations", "Observations", LONG), ("photo", "Photo", PHOTO)]),
    "mar_places": ("Places de marché", "Point", "marches", True, "PL", "#7a0177", [
        ("site", "Marché", TEXTE),
        ("type", "Type", choix("Boutique", "Magasin", "Hangar ou étal", "Table", "Place au sol", "Kiosque", "Autre")),
        ("statut", "Statut", choix("Libre", "Occupée", "Hors service")), ("occupant", "Occupant", TEXTE),
        ("telephone", "Téléphone", TEXTE), ("activite", "Activité", TEXTE),
        ("loyer_gnf", "Loyer mensuel (GNF)", NOMBRE)]),
}
SQL_TYPES = {TEXTE: "text", LONG: "text", ENTIER: "integer", NOMBRE: "numeric", DATE: "date", PHOTO: "text",
             OUINON: "boolean", "liste": "text"}
HORODATAGE = {"display_format": "dd/MM/yyyy HH:mm:ss", "field_format": "yyyy-MM-dd HH:mm:ss", "allow_null": True}
SURFACES = ("fon_parcelles", "env_zones")


def genre(spec):
    return spec if isinstance(spec, str) else spec[0]


def creer_tables():
    with psycopg2.connect(service=SERVICE) as base, base.cursor() as sql:
        sql.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
        # numéro lisible (ex. DS-00012), date de modification et surface calculés par la base
        sql.execute(f"""CREATE OR REPLACE FUNCTION {SCHEMA}.completer() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
              IF NEW.numero IS NULL OR NEW.numero = '' THEN
                NEW.numero := TG_ARGV[0] || '-' || lpad(NEW.fid::text, 5, '0');
              END IF;
              IF TG_OP = 'UPDATE' THEN
                NEW.cree_par := OLD.cree_par; NEW.cree_le := OLD.cree_le; NEW.modifie_le := now();
              ELSE
                NEW.cree_le := now();
              END IF;
              RETURN NEW;
            END $$""")
        sql.execute(f"""CREATE OR REPLACE FUNCTION {SCHEMA}.surface() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN NEW.superficie_m2 := round(ST_Area(NEW.geom::geography)::numeric, 1); RETURN NEW; END $$""")
        for table, (_, geometrie, _s, _x, prefixe, _c, champs) in TABLES.items():
            colonnes = ", ".join(f"{n} {SQL_TYPES[genre(s)]}" for n, _a, s in champs)
            if table in SURFACES:
                colonnes += ", superficie_m2 numeric"
            sql.execute(f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.{table} (
                fid serial PRIMARY KEY, geom geometry({geometrie}, 4326), numero text, {colonnes},
                cree_par text, cree_le timestamp(0), modifie_par text, modifie_le timestamp(0))""")
            sql.execute(f"CREATE INDEX IF NOT EXISTS {table}_geom ON {SCHEMA}.{table} USING gist (geom)")
            sql.execute(f"DROP TRIGGER IF EXISTS completer ON {SCHEMA}.{table}")
            sql.execute(f"CREATE TRIGGER completer BEFORE INSERT OR UPDATE ON {SCHEMA}.{table} "
                        f"FOR EACH ROW EXECUTE FUNCTION {SCHEMA}.completer('{prefixe}')")
            if table in SURFACES:
                sql.execute(f"DROP TRIGGER IF EXISTS surface ON {SCHEMA}.{table}")
                sql.execute(f"CREATE TRIGGER surface BEFORE INSERT OR UPDATE ON {SCHEMA}.{table} "
                            f"FOR EACH ROW EXECUTE FUNCTION {SCHEMA}.surface()")
    base.close()


app = QgsApplication([], True)
app.initQgis()
creer_tables()
projet = QgsProject.instance()
assert projet.read(str(ICI / "timbi_madina.qgs"))
projet.setFileName(str(ICI / "timbi_agents.qgs"))
projet.setTitle("WebSIG de la commune rurale de Timbi Madina – Espace agents")


def widget(couche, nom, alias, type_widget, config=None, defaut=None, a_la_maj=False, lecture=False):
    i = couche.fields().indexOf(nom)
    assert i >= 0, nom
    couche.setFieldAlias(i, alias)
    couche.setEditorWidgetSetup(i, QgsEditorWidgetSetup(type_widget, config or {}))
    if defaut:
        couche.setDefaultValueDefinition(i, QgsDefaultValue(defaut, a_la_maj))
    # Lizmap traite comme en lecture seule tout champ non déclaré modifiable dans le projet
    formulaire = couche.editFormConfig()
    formulaire.setReadOnly(i, lecture)
    couche.setEditFormConfig(formulaire)


def formulaire(couche, table, champs):
    widget(couche, "fid", "Identifiant", "Hidden")
    widget(couche, "numero", "Numéro", "TextEdit", lecture=True)
    for nom, alias, spec in champs:
        type_champ = genre(spec)
        if type_champ == "liste":
            _, valeurs, defaut, obligatoire = spec
            paires = [{v: v} for v in valeurs]
            if not obligatoire:
                paires.insert(0, {"—": "{2839923C-8B7D-419E-B84B-CA2FE9B80EC7}"})  # valeur vide de QGIS
            widget(couche, nom, alias, "ValueMap", {"map": paires},
                   defaut="'" + defaut.replace("'", "''") + "'" if obligatoire else None)
        elif type_champ == PHOTO:
            widget(couche, nom, alias, "ExternalResource",
                   {"DocumentViewer": 1, "FileWidget": True, "FileWidgetButton": True, "RelativeStorage": 1,
                    "StorageMode": 0, "DefaultRoot": "media/upload", "FileWidgetFilter": "Images (*.jpg *.jpeg *.png)"})
        elif type_champ == DATE:
            widget(couche, nom, alias, "DateTime", {"display_format": "dd/MM/yyyy", "field_format": "yyyy-MM-dd",
                                                    "calendar_popup": True, "allow_null": True})
        elif type_champ == OUINON:
            widget(couche, nom, alias, "CheckBox", {})
        else:
            widget(couche, nom, alias, "Range" if type_champ in (ENTIER, NOMBRE) else "TextEdit",
                   {"Min": 0, "AllowNull": True} if type_champ in (ENTIER, NOMBRE) else {"IsMultiline": type_champ == LONG})
    if table in SURFACES:
        widget(couche, "superficie_m2", "Superficie (m²)", "TextEdit", lecture=True)
    widget(couche, "cree_par", "Créé par", "TextEdit", defaut="@lizmap_user", lecture=True)
    widget(couche, "cree_le", "Créé le", "DateTime", HORODATAGE, lecture=True)
    widget(couche, "modifie_par", "Modifié par", "TextEdit", defaut="@lizmap_user", a_la_maj=True, lecture=True)
    widget(couche, "modifie_le", "Modifié le", "DateTime", HORODATAGE, lecture=True)


def symbole(geometrie, couleur):
    if geometrie == "LineString":
        return QgsLineSymbol.createSimple({"line_color": couleur, "line_width": "1"})
    if geometrie == "Polygon":
        remplissage = QColor(couleur)
        remplissage.setAlpha(70)
        return QgsFillSymbol.createSimple({"color": f"{remplissage.red()},{remplissage.green()},{remplissage.blue()},70",
                                           "outline_color": couleur, "outline_width": "0.6"})
    return QgsMarkerSymbol.createSimple({"name": "diamond", "color": couleur, "size": "4",
                                         "outline_color": "#ffffff", "outline_width": "0.4"})


from qgis.PyQt.QtGui import QColor  # noqa: E402

couches, racine = {}, projet.layerTreeRoot()
groupes_arbre = {}
position = 0
for table, (titre, geometrie, service, sensible, _p, couleur, champs) in TABLES.items():
    uri = QgsDataSourceUri()
    uri.setConnection(SERVICE, "", "", "")
    uri.setDataSource(SCHEMA, table, "geom", "", "fid")
    uri.setSrid("4326")
    uri.setWkbType(QgsWkbTypes.parseType(geometrie))
    couche = QgsVectorLayer(uri.uri(False), titre, "postgres")
    assert couche.isValid(), table
    projet.addMapLayer(couche, False)
    formulaire(couche, table, champs)
    if table == "signalements":
        teintes = {"À valider": "#e31a1c", "Validé": "#ff7f00", "Affecté": "#fdbf6f", "En cours": "#6a3d9a",
                   "Traité": "#33a02c", "Rejeté": "#969696"}
        couche.setRenderer(QgsCategorizedSymbolRenderer(
            "statut", [QgsRendererCategory(v, symbole("Point", c), v) for v, c in teintes.items()]))
        # seul un superviseur (ou un administrateur) fait avancer un signalement
        i = couche.fields().indexOf("statut")
        # Lizmap fournit les groupes sous forme de liste ou de texte selon le traitement : les deux sont acceptés
        groupes = "coalesce(try(array_to_string(@lizmap_user_groups), @lizmap_user_groups), '')"
        couche.setConstraintExpression(
            i, f"\"statut\" = 'À valider' OR strpos({groupes}, 'superviseur') > 0 OR strpos({groupes}, 'admins') > 0",
            "Seul un superviseur peut changer le statut d'un signalement.")
        couche.setFieldConstraint(i, QgsFieldConstraints.ConstraintExpression,
                                  QgsFieldConstraints.ConstraintStrengthHard)
    else:
        couche.setRenderer(QgsSingleSymbolRenderer(symbole(geometrie, couleur)))
    nom_groupe = "Saisie et suivi" if service is None else "Service " + SERVICES[service].split(" (")[0]
    if nom_groupe not in groupes_arbre:
        groupes_arbre[nom_groupe] = (racine.insertGroup(len(groupes_arbre), nom_groupe), service)
    groupes_arbre[nom_groupe][0].addLayer(couche)
    couches[table] = couche

ids = list(projet.readListEntry("WFSLayers", "/")[0]) + [c.id() for c in couches.values()]
projet.writeEntry("WFSLayers", "/", ids)
for operation in ("Insert", "Update"):
    projet.writeEntry("WFSTLayers", operation, [c.id() for c in couches.values()])
for c in couches.values():
    projet.writeEntry("WFSLayersPrecision", "/" + c.id(), 8)
projet.writeEntry("WMSServiceTitle", "/", "WebSIG de la commune rurale de Timbi Madina – Espace agents")
assert projet.write(), projet.error()


def visibles(service, sensible):
    """Groupes qui voient une couche : tous les agents, sauf données sensibles (le service et l'encadrement)."""
    return [service] + ENCADRANTS if sensible else TOUS


config = json.loads((ICI / "timbi_madina.qgs.cfg").read_text(encoding="utf-8"))
config["metadata"]["instance_target_repository"] = "timbiagents"
modele = config["layers"]["Districts"]
ajout_couches, edition = {}, {}
ordre_table = len(config["attributeLayers"])
for ordre, (table, (titre, geometrie, service, sensible, *_)) in enumerate(TABLES.items()):
    couche = couches[table]
    entree = dict(modele, id=couche.id(), name=titre, title=titre, toggled="True", popup="True", popupSource="auto",
                  geometryType={"Point": "point", "LineString": "line", "Polygon": "polygon"}[geometrie],
                  group_visibility=visibles(service, sensible))
    ajout_couches[titre] = entree
    edition[titre] = {
        "layerId": couche.id(), "geometryType": entree["geometryType"], "order": ordre,
        "capabilities": {"createFeature": "True", "modifyAttribute": "True", "modifyGeometry": "True",
                         "deleteFeature": "False", "allow_without_geom": "False"},
        "acl": ",".join(TOUS if service is None else [service] + ENCADRANTS),
        "snap_vertices": "False", "snap_segments": "False", "snap_intersections": "False", "snap_layers": []}
    config["attributeLayers"][titre] = {
        "layerId": couche.id(), "primaryKey": "fid", "export_enabled": True, "pivot": "False", "hideAsChild": "False",
        "hideLayer": "False", "custom_config": "False", "order": ordre_table + ordre}
for nom_groupe, (_, service) in groupes_arbre.items():
    ajout_couches[nom_groupe] = dict(config["layers"]["baselayers"], id=nom_groupe, name=nom_groupe, title=nom_groupe)
config["layers"] = {**ajout_couches, **config["layers"]}
config["editionLayers"] = edition
numero = len(config["datavizLayers"])
for table, champ, titre in (("signalements", "statut", "Signalements par statut"),
                            ("signalements", "service_affecte", "Signalements par service"),
                            ("dech_points", "etat", "Points de déchets par état"),
                            ("res_points_eau", "etat", "Points d'eau par état")):
    config["datavizLayers"][str(numero)] = dict(
        config["datavizLayers"]["0"], title=titre, layerId=couches[table].id(), x_field=champ, aggregation="count",
        order=numero, uuid=f"{table}_{champ}", traces=[{"color": "#1f6fb2", "colorfield": "", "y_field": "fid",
                                                        "z_field": ""}])
    numero += 1
config["formFilterLayers"]["1"] = {"layerId": couches["signalements"].id(), "title": "Signalements : statut",
                                   "type": "uniquevalues", "field": "statut", "format": "checkboxes", "order": 1,
                                   "provider": "postgres"}
(ICI / "timbi_agents.qgs.cfg").write_text(json.dumps(config, indent=4), encoding="utf-8")
(ICI / "groupes.json").write_text(json.dumps(GROUPES, ensure_ascii=False, indent=1), encoding="utf-8")
assert "password=" not in (ICI / "timbi_agents.qgs").read_text(encoding="utf-8")
for table, c in couches.items():
    print(c.name(), "|", c.featureCount(), "| édition :", edition[c.name()]["acl"])
app.exitQgis()
