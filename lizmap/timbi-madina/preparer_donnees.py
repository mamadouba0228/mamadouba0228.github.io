"""Prépare les données du webSIG de Timbi Madina (GeoPackage timbi_madina.gpkg).

Sources : shapefiles du dossier sous_prefectures/Timbi madina et OpenStreetMap (Overpass).
Lancer avec : "C:\\Program Files\\QGIS 3.34.8\\bin\\python-qgis-ltr.bat" preparer_donnees.py
"""
import json
import urllib.parse
import urllib.request
from pathlib import Path

import geopandas as gpd
from shapely import make_valid
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

ICI = Path(__file__).resolve().parent
SOURCE = Path("F:/projet/sous_prefectures/Timbi madina")
CACHE = ICI / "osm_timbi.json"
SORTIE = ICI / "timbi_madina.gpkg"
UTM = 32628

# La couche des districts fait référence (c'est elle qui a servi à subdiviser Timbi Madina) :
# « Madina centre » y est dessiné comme le contour de toute la sous-préfecture.
source = gpd.read_file(SOURCE / "Limites_districts.shp").to_crs(UTM)
source = source[source.geometry.notna()]


def surfaces(forme):
    """Répare un tracé qui se recoupe et ne garde que ses parties surfaciques."""
    parties = getattr(make_valid(forme), "geoms", [make_valid(forme)])
    return unary_union([g for g in parties if g.geom_type in ("Polygon", "MultiPolygon")])


formes = {nom: surfaces(g) for nom, g in zip(source["NAME_4"], source.geometry)}
contour_utm = formes.pop("Madina centre")
# Le district « Madina centre » lui-même est la partie du contour qu'aucun autre district n'occupe.
reste = contour_utm.difference(unary_union(list(formes.values())))
formes["Madina centre"] = max(getattr(reste, "geoms", [reste]), key=lambda g: g.area)

limite = gpd.GeoDataFrame(geometry=[contour_utm], crs=UTM).to_crs(4326)
zone = limite.geometry.iloc[0]


def telecharger():
    if CACHE.exists():
        return json.loads(CACHE.read_text(encoding="utf-8"))
    o, s, e, n = zone.bounds
    bbox = f"{s},{o},{n},{e}"
    requete = f"""[out:json][timeout:180];(
      node["place"]({bbox});
      nwr["amenity"]({bbox}); nwr["healthcare"]({bbox}); nwr["shop"]({bbox});
      nwr["man_made"~"water_well|water_tap|water_tower"]({bbox});
      node["natural"="spring"]({bbox}); nwr["office"="government"]({bbox});
      way["building"]({bbox}); way["highway"]({bbox}););
      out geom;"""
    corps = urllib.parse.urlencode({"data": requete}).encode()
    for url in ("https://overpass-api.de/api/interpreter",
                "https://overpass.kumi.systems/api/interpreter"):
        try:
            req = urllib.request.Request(url, data=corps,
                                         headers={"User-Agent": "websig-timbi-script"})
            texte = urllib.request.urlopen(req, timeout=240).read().decode("utf-8")
            json.loads(texte)
            CACHE.write_text(texte, encoding="utf-8")
            return json.loads(texte)
        except Exception as erreur:
            print("Échec", url, erreur)
    raise SystemExit("OpenStreetMap injoignable")


def categorie(t):
    a, h = t.get("amenity"), t.get("healthcare")
    if a in ("hospital", "clinic", "doctors", "pharmacy") or h:
        return "Santé"
    if a in ("school", "college", "kindergarten", "university"):
        return "Enseignement"
    if a == "place_of_worship":
        return "Lieu de culte"
    if a == "marketplace" or "shop" in t:
        return "Marché et commerce"
    if a in ("drinking_water", "water_point") or t.get("natural") == "spring" \
            or t.get("man_made") in ("water_well", "water_tap", "water_tower"):
        return "Point d'eau"
    if a in ("townhall", "police", "post_office", "courthouse") or t.get("office") == "government":
        return "Administration"
    return None


ROUTES_OSM = {"primary": "Route principale", "secondary": "Route principale",
              "tertiary": "Route secondaire", "unclassified": "Route secondaire",
              "residential": "Rue", "living_street": "Rue", "service": "Rue",
              "track": "Piste", "path": "Sentier", "footway": "Sentier"}

lieux, batiments, equipements, chemins = [], [], [], []
for el in telecharger()["elements"]:
    t = el.get("tags", {})
    if el["type"] == "node":
        forme = point = Point(el["lon"], el["lat"])
    elif "geometry" in el:
        pts = [(p["lon"], p["lat"]) for p in el["geometry"]]
        ferme = len(pts) > 3 and pts[0] == pts[-1]
        forme = Polygon(pts) if ferme and "highway" not in t else LineString(pts)
        point = forme.representative_point()
    else:  # relation : hors périmètre de ce webSIG
        continue
    if "highway" in t:
        if t["highway"] in ROUTES_OSM and forme.intersects(zone):
            chemins.append({"nom": t.get("name"), "classe": ROUTES_OSM[t["highway"]],
                            "geometry": forme})
        continue
    if not point.within(zone):
        continue
    if "place" in t and t.get("name"):
        lieux.append({"nom": t["name"], "type": t["place"], "geometry": point})
    if "building" in t and isinstance(forme, Polygon):
        batiments.append({"nom": t.get("name"), "geometry": forme})
    cat = categorie(t)
    if cat:
        equipements.append({"categorie": cat, "nom": t.get("name"), "geometry": point})


def cadre(lignes):
    return gpd.GeoDataFrame(lignes, geometry="geometry", crs=4326)


def decouper(couche):
    morceaux = gpd.clip(couche, zone)
    morceaux = morceaux[~morceaux.geometry.is_empty].explode(index_parts=False)
    return morceaux[morceaux.geom_type == "LineString"].copy()


def km(couche):
    return (couche.to_crs(UTM).length / 1000).round(2)


routes = decouper(gpd.read_file(SOURCE / "Routes.shp").to_crs(4326))[["Nom", "geometry"]]
routes = routes.rename(columns={"Nom": "nom"})
routes["longueur_km"] = km(routes)
rivieres = gpd.read_file(SOURCE / "rivieres.shp").to_crs(4326)
# Les rivières de bordure dépassent légèrement la limite : marge d'environ 100 m.
rivieres = gpd.clip(rivieres, zone.buffer(0.001)).explode(index_parts=False)
rivieres = rivieres[rivieres.geom_type == "LineString"][["Nom", "geometry"]].rename(columns={"Nom": "nom"})
rivieres["longueur_km"] = km(rivieres)
sites = gpd.read_file(SOURCE / "Sites_tourisqtiques_TM.shp").to_crs(4326)[["nom", "geometry"]]
sites["nom"] = sites["nom"].replace({"Ponrt de Dieu": "Pont de Dieu"})
districts = gpd.GeoDataFrame({"nom": list(formes)}, geometry=list(formes.values()), crs=UTM).to_crs(4326)
# le changement de projection peut recréer un recoupement : nouvelle réparation
# la couche publiée n'accepte que des polygones simples : les éclats de quelques m² sont retirés
districts["geometry"] = districts.geometry.apply(
    lambda g: max(getattr(surfaces(g), "geoms", [surfaces(g)]), key=lambda p: p.area))

contour = limite[["geometry"]].assign(
    nom="Timbi Madina", superficie_km2=(limite.to_crs(UTM).area / 1e6).round(1))

couches = {
    "limite": contour, "districts": districts, "routes": routes, "rivieres": rivieres,
    "sites_touristiques": sites, "lieux": cadre(lieux), "batiments": cadre(batiments),
    "equipements": cadre(equipements), "chemins_osm": decouper(cadre(chemins)),
}
SORTIE.unlink(missing_ok=True)
for nom, couche in couches.items():
    if len(couche):
        couche.to_file(SORTIE, layer=nom, driver="GPKG")
    print(f"{nom:20s} {len(couche):6d}  {sorted(couche.geom_type.unique())}")
for colonne, nom in (("categorie", "equipements"), ("type", "lieux"), ("classe", "chemins_osm")):
    if len(couches[nom]):
        print(couches[nom][colonne].value_counts().to_dict())
print("Districts :", list(districts["nom"]))
print("Sites :", list(sites["nom"]))
print("Superficie km² :", contour["superficie_km2"].iloc[0])
