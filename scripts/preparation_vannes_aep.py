# -*- coding: utf-8 -*-
"""
Préparation de la couche des vannes d'eau potable (AEP) pour l'export vers l'exploitant (SAUR).

Traitements :
  1. lecture du shapefile des vannes et contrôle du système de coordonnées ;
  2. suppression des champs inutiles pour l'exploitant ;
  3. renommage des champs, puis noms de champs en majuscules ;
  4. ajout du champ EXP_SAUR (mois et année de l'export, ex. « Mai 2023 ») ;
  5. date de pose au format JJ/MM/AAAA (les dates vides ou invalides restent vides et sont signalées) ;
  6. reprojection en RGF93 / CC48 (EPSG:3948) ;
  7. contrôle de connexion au réseau : chaque vanne doit se trouver sur une conduite, à la tolérance près.
     Champs ajoutés : CONNECTEE (Oui / Non) et DIST_COND (distance à la conduite la plus proche, en mètres).
     Les vannes non connectées sont aussi enregistrées à part, pour correction ;
  8. enregistrement d'un nouveau shapefile en UTF-8 (le fichier d'origine n'est jamais écrasé).

Utilisation :
  python preparation_vannes_aep.py
  python preparation_vannes_aep.py --entree chemin/Eau_Vannes.shp --conduites chemin/Eau_Conduites.shp
                                   --sortie chemin/export.shp --mois "Mai 2023" --tolerance 0.05

Auteur : Mamadou BA - mai 2023
"""
import argparse
from datetime import date
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

# --- Paramètres ------------------------------------------------------------
ENTREE = Path("Y:/SHAPE_EXPORTES/AEP_ASS/AEP/Eau_Vannes.shp")
CONDUITES = Path("Y:/SHAPE_EXPORTES/AEP_ASS/AEP/Eau_Conduites.shp")  # à adapter : couche des conduites AEP
SORTIE = Path("Y:/SHAPE_EXPORTES/AEP_ASS/AEP/Eau_Vannes_export_SAUR.shp")
ENCODAGE_ENTREE = None        # ex. "latin-1" si les accents sont mal lus ; None = lecture automatique
CRS_CIBLE = "EPSG:3948"       # RGF93 / CC48
TOLERANCE_M = 0.05            # distance maximale vanne - conduite pour la considérer connectée (mètres)

CHAMPS_A_SUPPRIMER = ["Coordx_m", "Coordy_m", "Cod_contra", "Numero_loc"]
CHAMPS_A_RENOMMER = {"Proprietai": "PROPRIO", "Lib_contra": "CONTRAT"}
CHAMP_DATE = "DATE_POSE"      # nom après passage en majuscules
FORMAT_DATE_ENTREE = "%Y-%m-%d"
FORMAT_DATE_SORTIE = "%d/%m/%Y"

MOIS = ["Janvier", "Février", "Mars", "Avril", "Mai", "Juin", "Juillet",
        "Août", "Septembre", "Octobre", "Novembre", "Décembre"]


def mois_courant() -> str:
    """Mois et année du jour, en français : « Mai 2023 »."""
    aujourd_hui = date.today()
    return f"{MOIS[aujourd_hui.month - 1]} {aujourd_hui.year}"


def verifier_connexion(vannes: gpd.GeoDataFrame, conduites: gpd.GeoDataFrame,
                       tolerance: float) -> gpd.GeoDataFrame:
    """Ajoute CONNECTEE (Oui / Non) et DIST_COND (mètres) : distance de chaque vanne
    à la conduite la plus proche. Les deux couches doivent être dans un système métrique."""
    conduites = conduites.to_crs(vannes.crs)
    conduites = conduites[conduites.geometry.notna() & ~conduites.geometry.is_empty]
    if conduites.empty:
        raise ValueError("La couche des conduites ne contient aucune géométrie.")

    points = vannes[[vannes.geometry.name]]
    points = points[points.geometry.notna() & ~points.geometry.is_empty]
    proches = gpd.sjoin_nearest(points, conduites[[conduites.geometry.name]], how="left", distance_col="dist")
    distance = proches.groupby(level=0)["dist"].min()   # une seule ligne par vanne, même en cas d'égalité

    vannes = vannes.copy()
    vannes["DIST_COND"] = distance.reindex(vannes.index).round(2)   # vide si la vanne n'a pas de géométrie
    vannes["CONNECTEE"] = np.where(vannes["DIST_COND"] <= tolerance, "Oui", "Non")
    return vannes


def preparer_vannes(entree: Path, conduites_shp: Path, sortie: Path, mois_export: str,
                    tolerance: float = TOLERANCE_M) -> gpd.GeoDataFrame:
    for fichier in (entree, conduites_shp):
        if not fichier.exists():
            raise FileNotFoundError(f"Fichier introuvable : {fichier}")
    if entree.resolve() == sortie.resolve():
        raise ValueError("Le fichier de sortie doit être différent du fichier d'entrée.")

    # 1. Lecture et contrôle du système de coordonnées
    vannes = gpd.read_file(entree, encoding=ENCODAGE_ENTREE) if ENCODAGE_ENTREE else gpd.read_file(entree)
    print(f"{len(vannes)} vannes lues dans {entree.name} ({vannes.crs})")
    if vannes.crs is None:
        raise ValueError("La couche n'a pas de système de coordonnées (fichier .prj manquant).")

    # 2. Suppression des champs inutiles (un champ absent est signalé, sans arrêter le traitement)
    absents = [c for c in CHAMPS_A_SUPPRIMER if c not in vannes.columns]
    if absents:
        print(f"  Attention : champs à supprimer absents de la couche : {', '.join(absents)}")
    vannes = vannes.drop(columns=[c for c in CHAMPS_A_SUPPRIMER if c in vannes.columns])

    # 3. Renommage, puis noms de champs en majuscules (sauf la géométrie)
    vannes = vannes.rename(columns=CHAMPS_A_RENOMMER)
    geom = vannes.geometry.name
    vannes = vannes.rename(columns={c: c.upper() for c in vannes.columns if c != geom})

    # 4. Mois de l'export
    vannes["EXP_SAUR"] = mois_export

    # 5. Date de pose au format JJ/MM/AAAA
    if CHAMP_DATE in vannes.columns:
        brut = vannes[CHAMP_DATE]
        dates = pd.to_datetime(brut, format=FORMAT_DATE_ENTREE, errors="coerce")
        invalides = dates.isna() & brut.notna() & (brut.astype(str).str.strip() != "")
        if invalides.any():
            print(f"  Attention : {invalides.sum()} date(s) de pose illisible(s), laissée(s) vide(s)")
        vannes[CHAMP_DATE] = dates.dt.strftime(FORMAT_DATE_SORTIE)
        print(f"  {dates.isna().sum()} vanne(s) sans date de pose")
    else:
        print(f"  Attention : champ {CHAMP_DATE} absent, dates non converties")

    # 6. Reprojection
    vannes = vannes.to_crs(CRS_CIBLE)

    # 7. Contrôle de connexion au réseau de conduites
    conduites = gpd.read_file(conduites_shp)
    if conduites.crs is None:
        raise ValueError("La couche des conduites n'a pas de système de coordonnées (fichier .prj manquant).")
    vannes = verifier_connexion(vannes, conduites, tolerance)
    non_connectees = vannes[vannes["CONNECTEE"] == "Non"]
    print(f"  Connexion au réseau (tolérance {tolerance} m) : "
          f"{len(vannes) - len(non_connectees)} vanne(s) connectée(s), {len(non_connectees)} non connectée(s)")

    # 8. Contrôle des noms de champs (10 caractères au plus dans un shapefile), puis enregistrement
    trop_longs = [c for c in vannes.columns if c != geom and len(c) > 10]
    if trop_longs:
        raise ValueError(f"Noms de champs trop longs pour un shapefile : {', '.join(trop_longs)}")
    sortie.parent.mkdir(parents=True, exist_ok=True)
    vannes.to_file(sortie, driver="ESRI Shapefile", encoding="utf-8")
    print(f"{len(vannes)} vannes exportées dans {sortie} ({CRS_CIBLE})")

    # Liste des vannes à corriger, dans un fichier à part
    anomalies = sortie.with_name(sortie.stem + "_non_connectees.shp")
    for ancien in sortie.parent.glob(anomalies.stem + ".*"):   # efface la liste d'un traitement précédent
        ancien.unlink()
    if not non_connectees.empty:
        non_connectees.to_file(anomalies, driver="ESRI Shapefile", encoding="utf-8")
        print(f"  Vannes à corriger enregistrées dans {anomalies}")
    return vannes


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Préparation des vannes AEP pour l'export SAUR")
    parser.add_argument("--entree", type=Path, default=ENTREE, help="shapefile des vannes")
    parser.add_argument("--conduites", type=Path, default=CONDUITES, help="shapefile des conduites AEP")
    parser.add_argument("--sortie", type=Path, default=SORTIE, help="shapefile à créer")
    parser.add_argument("--mois", default=mois_courant(), help="valeur du champ EXP_SAUR, ex. « Mai 2023 »")
    parser.add_argument("--tolerance", type=float, default=TOLERANCE_M,
                        help="distance maximale vanne - conduite, en mètres")
    args = parser.parse_args()
    preparer_vannes(args.entree, args.conduites, args.sortie, args.mois, args.tolerance)
