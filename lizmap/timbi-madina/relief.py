"""Relief de Timbi Madina à partir du MNT Copernicus GLO-30 (fichier mnt/copernicus_N11_W013.tif).

Reprend les fonctions de calcul du script relief.py du WebSIG de Labé (pentes, hauteur au-dessus
du drainage). À lancer après preparer_donnees.py et avant creer_projet.py :
  "C:\\Program Files\\QGIS 3.34.8\\bin\\python-qgis-ltr.bat" relief.py
"""
import importlib.util
import json
from pathlib import Path

import geopandas as gpd
import numpy as np
from osgeo import gdal, ogr, osr
from shapely.geometry import shape

gdal.UseExceptions()
ICI = Path(__file__).resolve().parent
GPKG = ICI / "timbi_madina.gpkg"
SORTIE = ICI / "relief"                 # rasters lus par le projet QGIS
MEDIA = ICI / "media" / "relief"        # grille d'altitude lue par le navigateur
UTM = 32628

spec = importlib.util.spec_from_file_location("relief_labe", "C:/Users/DELL/Documents/Labe/scripts/relief/relief.py")
labe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(labe)
labe.SOURCE = str(ICI / "mnt" / "copernicus_N11_W013.tif")

SORTIE.mkdir(exist_ok=True)
MEDIA.mkdir(parents=True, exist_ok=True)
limite = gpd.read_file(GPKG, layer="limite")
contour = limite.geometry.unary_union
bb = contour.bounds

# ---------- Hydrologie sur une fenêtre élargie ----------
marge = labe.MARGE_HYDRO
zh, gth = labe.lire_mnt((bb[0] - marge, max(bb[1] - marge, 11.0005),  
                         bb[2] + marge, bb[3] + marge))
ex, ey = labe.pas_metriques(gth, zh.shape[0])
zf, aval, ordre = labe.priority_flood(labe.lisser(zh))
hauteur, _, _ = labe.hand(zf, aval, ordre, ex, ey)

# ---------- Fenêtre de la sous-préfecture ----------
c0 = int((bb[0] - 0.003 - gth[0]) / gth[1]); c1 = int(np.ceil((bb[2] + 0.003 - gth[0]) / gth[1]))
r0 = int((bb[3] + 0.003 - gth[3]) / gth[5]); r1 = int(np.ceil((bb[1] - 0.003 - gth[3]) / gth[5]))
z, hd = zh[r0:r1, c0:c1], hauteur[r0:r1, c0:c1]
# lire_mnt donne le coin du premier pixel
gt = (gth[0] + c0 * gth[1], gth[1], 0, gth[3] + r0 * gth[5], 0, gth[5])
H, W = z.shape
srs = osr.SpatialReference()
srs.ImportFromEPSG(4326)
srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)


def memoire(tableau, type_gdal=gdal.GDT_Byte, nodata=0):
    ds = gdal.GetDriverByName("MEM").Create("", W, H, 1, type_gdal)
    ds.SetGeoTransform(gt)
    ds.SetProjection(srs.ExportToWkt())
    ds.GetRasterBand(1).SetNoDataValue(nodata)
    ds.GetRasterBand(1).WriteArray(tableau)
    return ds


masque = gdal.GetDriverByName("MEM").Create("", W, H, 1, gdal.GDT_Byte)
masque.SetGeoTransform(gt)
masque.SetProjection(srs.ExportToWkt())
vecteur = ogr.GetDriverByName("Memory").CreateDataSource("")
couche = vecteur.CreateLayer("c", srs, ogr.wkbUnknown)
entite = ogr.Feature(couche.GetLayerDefn())
entite.SetGeometry(ogr.CreateGeometryFromWkb(contour.wkb))
couche.CreateFeature(entite)
gdal.RasterizeLayer(masque, [1], couche, burn_values=[1])
dedans = masque.ReadAsArray().astype(bool)

pente = labe.pente_pct(labe.lisser(z), ex, ey)
classes_pente = np.where(dedans, np.digitize(pente, labe.CLASSES_PENTE) + 1, 0).astype(np.uint8)
ombre = np.where(dedans, np.clip(labe.ombrage(z, ex, ey) * 254 + 1, 1, 255), 0).astype(np.uint8)
for nom, tableau in (("pentes", classes_pente), ("ombrage", ombre)):
    gdal.GetDriverByName("GTiff").CreateCopy(str(SORTIE / f"{nom}.tif"), memoire(tableau), options=["COMPRESS=DEFLATE"])


def vectoriser(tableau):
    """Polygones des cellules non nulles, avec leur valeur."""
    source = memoire(tableau)
    ds = ogr.GetDriverByName("Memory").CreateDataSource("")
    lyr = ds.CreateLayer("p", srs, ogr.wkbPolygon)
    lyr.CreateField(ogr.FieldDefn("classe", ogr.OFTInteger))
    bande = source.GetRasterBand(1)
    gdal.Polygonize(bande, bande, lyr, 0)
    return gpd.GeoDataFrame(
        [{"classe": f.GetField("classe"), "geometry": shape(json.loads(f.GetGeometryRef().ExportToJson()))} for f in lyr],
        geometry="geometry", crs=4326)


# ---------- Zones inondables ----------
classes_hand = np.digitize(hd, labe.CLASSES_HAND)
zones = vectoriser(np.where(dedans & (classes_hand < 2), classes_hand + 1, 0).astype(np.uint8))
zones = zones.dissolve(by="classe", as_index=False)
zones["geometry"] = zones.simplify(0.00004)
zones["alea"] = zones["classe"].map({1: "Fort", 2: "Moyen"})
zones["critere"] = zones["classe"].map({1: "moins de 2 m au-dessus du drainage", 2: "de 2 à 5 m au-dessus du drainage"})
zones["surface_ha"] = (zones.to_crs(UTM).area / 1e4).round(0)
zones[["alea", "critere", "surface_ha", "geometry"]].to_file(GPKG, layer="zones_inondables", driver="GPKG")

# ---------- Courbes de niveau (20 m) ----------
lisse = labe.lisser(labe.lisser(z))
ds = ogr.GetDriverByName("Memory").CreateDataSource("")
lyr = ds.CreateLayer("courbes", srs, ogr.wkbLineString)
lyr.CreateField(ogr.FieldDefn("id", ogr.OFTInteger))
lyr.CreateField(ogr.FieldDefn("altitude", ogr.OFTReal))
source = memoire(lisse, gdal.GDT_Float32, -9999)
gdal.ContourGenerate(source.GetRasterBand(1), 20, 0, [], 1, -9999, lyr, 0, 1)
courbes = gpd.GeoDataFrame(
    [{"altitude": int(f.GetField("altitude")), "geometry": shape(json.loads(f.GetGeometryRef().ExportToJson()))} for f in lyr],
    geometry="geometry", crs=4326)
courbes = gpd.clip(courbes, contour).explode(index_parts=False)
courbes = courbes[(courbes.geom_type == "LineString") & (courbes.to_crs(UTM).length > 200)].copy()
courbes["geometry"] = courbes.simplify(0.00008)
courbes["type"] = np.where(courbes["altitude"] % 100 == 0, "Maîtresse", "Intermédiaire")
courbes.to_file(GPKG, layer="courbes", driver="GPKG")

# ---------- Aléa des bâtiments ----------
batiments = gpd.read_file(GPKG, layer="batiments")
points = batiments.geometry.representative_point()
colonnes = ((points.x.values - gt[0]) / gt[1]).astype(int).clip(0, W - 1)
lignes = ((points.y.values - gt[3]) / gt[5]).astype(int).clip(0, H - 1)
batiments["alea"] = np.array(["Fort", "Moyen", "Faible ou nul"])[classes_hand[lignes, colonnes]]
batiments.to_file(GPKG, layer="batiments", driver="GPKG")

# ---------- Grille d'altitude pour le profil en long ----------
(MEDIA / "altitude.bin").write_bytes(np.clip(np.round(z * 10), 0, 65535).astype("<u2").tobytes())
(MEDIA / "altitude.json").write_text(json.dumps(
    {"largeur": W, "hauteur": H, "x0": gt[0] + gt[1] / 2, "y0": gt[3] + gt[5] / 2, "dx": gt[1], "dy": gt[5]}),
    encoding="utf-8")

print("Grille :", W, "x", H, "| altitude", round(z[dedans].min()), "à", round(z[dedans].max()), "m")
print(zones[["alea", "surface_ha"]].to_dict("records"))
print("Courbes :", len(courbes), "| bâtiments :", batiments["alea"].value_counts().to_dict())

# ---------- Relief coloré : même rendu que la carte du relief de l'atlas (SRTM 1", NASA/USGS) ----------
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LightSource, LinearSegmentedColormap
from matplotlib.patches import PathPatch
from matplotlib.path import Path as Trace

B = (bb[0] - 0.002, bb[1] - 0.002, bb[2] + 0.002, bb[3] + 0.002)
srtm = gdal.Warp("", [str(ICI / "mnt" / f"{t}_w013_1arc_v3.tif") for t in ("n10", "n11")], format="MEM",
                 outputBounds=B, xRes=1 / 3600, yRes=1 / 3600, dstNodata=-9999, outputType=gdal.GDT_Float32)
alt, g = srtm.ReadAsArray(), srtm.GetGeoTransform()
teintes = ["#2f7d4f", "#5fa463", "#94c078", "#c9d98e", "#eee3a0", "#f0cf86", "#e3ac5c", "#c98445", "#9c5532", "#6e3620"]
rampe = LinearSegmentedColormap.from_list("relief", teintes)
eclairage = LightSource(315, 45).hillshade(alt, vert_exag=2.4, dx=30.3, dy=30.7)
h = np.clip(eclairage / 0.707, 0.3, 1.35)[..., None]
rvb = rampe(np.clip((alt - 300) / 910, 0, 1))[..., :3]
rvb = np.clip(np.where(h < 1, rvb * (0.25 + 0.75 * h), rvb + (1 - rvb) * (h - 1) * 0.7), 0, 1)
lisse_srtm = alt.copy()
noyau = np.ones(7) / 7
for _ in range(2):
    for axe in (0, 1):
        lisse_srtm = np.apply_along_axis(
            lambda a: np.convolve(np.pad(a, 3, "edge"), noyau, "valid"), axe, lisse_srtm)

# image quatre fois plus fine que le MNT, pour des courbes et un bord nets au zoom
larg, haut = alt.shape[1] * 4, alt.shape[0] * 4
x1, y1 = g[0] + alt.shape[1] * g[1], g[3] + alt.shape[0] * g[5]
fig = plt.figure(figsize=(larg / 200, haut / 200), dpi=200)
ax = fig.add_axes((0, 0, 1, 1))
ax.axis("off")
sommets, codes = [], []
for poly in getattr(contour, "geoms", [contour]):
    for anneau in [poly.exterior, *poly.interiors]:
        pts = list(anneau.coords)
        sommets += pts
        codes += [Trace.MOVETO] + [Trace.LINETO] * (len(pts) - 1)
bord = PathPatch(Trace(sommets, codes), transform=ax.transData, fc="none", ec="none")
ax.add_patch(bord)
ax.imshow(rvb, extent=(g[0], x1, y1, g[3]), interpolation="bilinear", aspect="auto").set_clip_path(bord)
X = g[0] + (np.arange(alt.shape[1]) + 0.5) * g[1]
Y = g[3] + (np.arange(alt.shape[0]) + 0.5) * g[5]
for niveaux, trait in ((list(range(400, 1000, 100)) + [1100], 0.45), ([1000], 1.0)):
    ax.contour(X, Y, lisse_srtm, levels=niveaux, colors="#4a2f1b", linewidths=trait, alpha=0.6).set_clip_path(bord)
ax.set_xlim(g[0], x1)
ax.set_ylim(y1, g[3])
png = SORTIE / "relief_couleur.png"
fig.savefig(png, dpi=200, transparent=True)
plt.close(fig)
gdal.Translate(str(SORTIE / "relief_couleur.tif"), str(png), outputSRS="EPSG:4326",
               outputBounds=(g[0], g[3], x1, y1), creationOptions=["COMPRESS=DEFLATE"])
png.unlink()
print("Relief coloré :", larg, "x", haut)
