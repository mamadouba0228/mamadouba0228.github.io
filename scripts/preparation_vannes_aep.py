# -*- coding: utf-8 -*-
"""
Préparation et contrôle de la couche des vannes d'eau potable (AEP)
avant son intégration chez l'exploitant (SAUR).

Préparation :
  1. lecture du shapefile des vannes et contrôle du système de coordonnées ;
  2. suppression des champs inutiles pour l'exploitant ;
  3. renommage des champs, puis noms de champs en majuscules ;
  4. ajout du champ EXP_SAUR (mois et année de la livraison, ex. « Mai 2023 ») ;
  5. date de pose au format JJ/MM/AAAA (les dates vides ou invalides restent vides et sont signalées) ;
  6. reprojection en RGF93 / CC48 (EPSG:3948).

Contrôles qualité (chaque contrôle ajoute un champ ; un champ absent est signalé sans arrêter le traitement) :
  7. connexion au réseau : la vanne doit se trouver sur une conduite, à la tolérance près
     -> CONNECTEE (Oui / Non) et DIST_COND (distance à la conduite la plus proche, en mètres) ;
  8. doublons : deux vannes au même endroit ou avec le même identifiant -> DOUBLON ;
  9. champs obligatoires vides -> MANQUE (liste des champs non renseignés) ;
 10. valeurs hors liste (état, type de vanne...) -> HORS_LISTE (liste des champs concernés) ;
 11. diamètre de la vanne comparé à celui de la conduite -> DIAM_COND et DIAM_OK (Oui / Non) ;
 12. vannes hors du territoire de la collectivité -> HORS_TERR (Oui / Non).

Résultats :
  - un nouveau shapefile en UTF-8 (le fichier d'origine n'est jamais écrasé), avec le champ ANOMALIES
    qui résume les problèmes de chaque vanne ;
  - les vannes à corriger dans un shapefile à part (…_a_corriger.shp) ;
  - un rapport de contrôle (…_rapport.csv) qui compte les anomalies par type, à joindre à la livraison.

Utilisation :
  python preparation_vannes_aep.py
  python preparation_vannes_aep.py --entree chemin/Eau_Vannes.shp --conduites chemin/Eau_Conduites.shp
                                   --perimetre chemin/Perimetre.shp --sortie chemin/export.shp
                                   --mois "Mai 2023" --tolerance 0.05

Auteur : Mamadou BA - mai 2023
"""
import argparse
from datetime import date
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

# --- Paramètres ------------------------------------------------------------
DOSSIER = Path("Y:/SHAPE_EXPORTES/AEP_ASS/AEP")
ENTREE = DOSSIER / "Eau_Vannes.shp"
CONDUITES = DOSSIER / "Eau_Conduites.shp"            # couche des conduites AEP
PERIMETRE = DOSSIER / "Perimetre_collectivite.shp"   # contour du territoire (contrôle sauté s'il est absent)
SORTIE = DOSSIER / "Eau_Vannes_export_SAUR.shp"
ENCODAGE_ENTREE = None        # ex. "latin-1" si les accents sont mal lus ; None = lecture automatique
CRS_CIBLE = "EPSG:3948"       # RGF93 / CC48

TOLERANCE_M = 0.05            # distance maximale vanne - conduite pour la considérer connectée (mètres)
DISTANCE_DOUBLON_M = 0.10     # deux vannes plus proches que cette distance sont considérées en doublon

CHAMPS_A_SUPPRIMER = ["Coordx_m", "Coordy_m", "Cod_contra", "Numero_loc"]
CHAMPS_A_RENOMMER = {"Proprietai": "PROPRIO", "Lib_contra": "CONTRAT"}
CHAMP_DATE = "DATE_POSE"      # noms après passage en majuscules
FORMAT_DATE_ENTREE = "%Y-%m-%d"
FORMAT_DATE_SORTIE = "%d/%m/%Y"

CHAMP_ID = "ID_VANNE"
CHAMPS_OBLIGATOIRES = ["ID_VANNE", "DIAMETRE", "MATERIAU", "ETAT", "TYPE_VANNE"]
VALEURS_AUTORISEES = {
    "ETAT": ["Ouverte", "Fermée", "Partiellement ouverte"],
    "TYPE_VANNE": ["Sectionnement", "Vidange", "Purge", "Régulation"],
}
CHAMP_DIAM_VANNE = "DIAMETRE"       # diamètre nominal de la vanne (mm)
CHAMP_DIAM_CONDUITE = "DIAMETRE"    # diamètre nominal dans la couche des conduites (mm)

MOIS = ["Janvier", "Février", "Mars", "Avril", "Mai", "Juin", "Juillet",
        "Août", "Septembre", "Octobre", "Novembre", "Décembre"]


def mois_courant() -> str:
    """Mois et année du jour, en français : « Mai 2023 »."""
    aujourd_hui = date.today()
    return f"{MOIS[aujourd_hui.month - 1]} {aujourd_hui.year}"


def est_vide(serie: pd.Series) -> pd.Series:
    """Vrai pour les valeurs nulles ou les textes vides."""
    return serie.isna() | (serie.astype(str).str.strip() == "")


def geometries_valides(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    return gdf[gdf.geometry.notna() & ~gdf.geometry.is_empty]


def fusionner(geometries: gpd.GeoSeries):
    """Union de toutes les géométries (compatible GeoPandas 0.x et 1.x)."""
    return geometries.union_all() if hasattr(geometries, "union_all") else geometries.unary_union


# --- Contrôles -------------------------------------------------------------
def controle_connexion(vannes: gpd.GeoDataFrame, conduites: gpd.GeoDataFrame,
                       tolerance: float) -> gpd.GeoDataFrame:
    """CONNECTEE et DIST_COND : distance de chaque vanne à la conduite la plus proche.
    DIAM_COND : diamètre de cette conduite, s'il est renseigné dans la couche des conduites."""
    conduites = geometries_valides(conduites.to_crs(vannes.crs))
    if conduites.empty:
        raise ValueError("La couche des conduites ne contient aucune géométrie.")
    colonnes = [conduites.geometry.name]
    if CHAMP_DIAM_CONDUITE in conduites.columns:
        conduites = conduites.rename(columns={CHAMP_DIAM_CONDUITE: "_diam_cond"})
        colonnes.append("_diam_cond")
    else:
        print(f"  Attention : champ {CHAMP_DIAM_CONDUITE} absent des conduites, diamètres non comparés")

    points = geometries_valides(vannes[[vannes.geometry.name]])
    proches = gpd.sjoin_nearest(points, conduites[colonnes], how="left", distance_col="dist")
    proches = proches.sort_values("dist")
    proches = proches[~proches.index.duplicated(keep="first")]   # une seule conduite par vanne

    vannes = vannes.copy()
    vannes["DIST_COND"] = proches["dist"].reindex(vannes.index).round(2)   # vide si pas de géométrie
    vannes["CONNECTEE"] = np.where(vannes["DIST_COND"] <= tolerance, "Oui", "Non")
    if "_diam_cond" in proches.columns:
        vannes["DIAM_COND"] = pd.to_numeric(proches["_diam_cond"], errors="coerce").reindex(vannes.index)
    return vannes


def controle_doublons(vannes: gpd.GeoDataFrame, distance: float) -> gpd.GeoDataFrame:
    """DOUBLON : Oui si une autre vanne est à moins de `distance` mètres ou porte le même identifiant."""
    points = geometries_valides(vannes[[vannes.geometry.name]])
    zones = gpd.GeoDataFrame(geometry=points.buffer(distance), crs=vannes.crs)
    paires = gpd.sjoin(points, zones, how="inner", predicate="intersects")
    proches = paires.index[paires.index != paires["index_right"]].unique()

    doublon = vannes.index.isin(proches)
    if CHAMP_ID in vannes.columns:
        ids = vannes[CHAMP_ID]
        doublon |= (~est_vide(ids) & ids.duplicated(keep=False)).to_numpy()
    else:
        print(f"  Attention : champ {CHAMP_ID} absent, doublons d'identifiant non contrôlés")
    vannes["DOUBLON"] = np.where(doublon, "Oui", "Non")
    return vannes


def controle_obligatoires(vannes: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """MANQUE : champs obligatoires non renseignés, ex. « DIAMETRE, ETAT »."""
    presents = [c for c in CHAMPS_OBLIGATOIRES if c in vannes.columns]
    absents = [c for c in CHAMPS_OBLIGATOIRES if c not in vannes.columns]
    if absents:
        print(f"  Attention : champs obligatoires absents de la couche : {', '.join(absents)}")
    manque = pd.Series("", index=vannes.index)
    for champ in presents:
        manque = manque.where(~est_vide(vannes[champ]), manque + ", " + champ)
    vannes["MANQUE"] = manque.str.lstrip(", ")
    return vannes


def controle_valeurs(vannes: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """HORS_LISTE : champs dont la valeur n'est pas dans la liste autorisée (majuscules et espaces ignorés).
    Une valeur vide n'est pas comptée ici : elle l'est déjà dans MANQUE."""
    hors_liste = pd.Series("", index=vannes.index)
    for champ, valeurs in VALEURS_AUTORISEES.items():
        if champ not in vannes.columns:
            print(f"  Attention : champ {champ} absent, valeurs non contrôlées")
            continue
        autorisees = {v.strip().lower() for v in valeurs}
        texte = vannes[champ].astype(str).str.strip().str.lower()
        fautif = ~est_vide(vannes[champ]) & ~texte.isin(autorisees)
        hors_liste = hors_liste.where(~fautif, hors_liste + ", " + champ)
        for valeur in sorted(vannes.loc[fautif, champ].astype(str).unique()):
            print(f"    {champ} : valeur non autorisée « {valeur} »")
    vannes["HORS_LISTE"] = hors_liste.str.lstrip(", ")
    return vannes


def controle_diametre(vannes: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """DIAM_OK : Oui si la vanne a le même diamètre que sa conduite, Non sinon.
    Vide si l'un des diamètres manque ou si la vanne n'est pas connectée."""
    if "DIAM_COND" not in vannes.columns or CHAMP_DIAM_VANNE not in vannes.columns:
        if CHAMP_DIAM_VANNE not in vannes.columns:
            print(f"  Attention : champ {CHAMP_DIAM_VANNE} absent, diamètres non comparés")
        return vannes
    diam_vanne = pd.to_numeric(vannes[CHAMP_DIAM_VANNE], errors="coerce")
    comparable = diam_vanne.notna() & vannes["DIAM_COND"].notna() & (vannes["CONNECTEE"] == "Oui")
    vannes["DIAM_OK"] = np.where(~comparable, "",
                                 np.where(diam_vanne == vannes["DIAM_COND"], "Oui", "Non"))
    return vannes


def controle_territoire(vannes: gpd.GeoDataFrame, perimetre_shp: Path | None) -> gpd.GeoDataFrame:
    """HORS_TERR : Oui si la vanne est en dehors du périmètre de la collectivité."""
    if perimetre_shp is None or not perimetre_shp.exists():
        print("  Attention : couche du périmètre introuvable, contrôle du territoire non fait")
        return vannes
    perimetre = gpd.read_file(perimetre_shp)
    if perimetre.crs is None:
        raise ValueError("La couche du périmètre n'a pas de système de coordonnées (fichier .prj manquant).")
    territoire = fusionner(geometries_valides(perimetre.to_crs(vannes.crs)).geometry)
    a_geometrie = vannes.geometry.notna() & ~vannes.geometry.is_empty
    dedans = vannes.geometry.within(territoire)
    vannes["HORS_TERR"] = np.where(~a_geometrie, "", np.where(dedans, "Non", "Oui"))
    return vannes


def resumer_anomalies(vannes: gpd.GeoDataFrame) -> pd.Series:
    """Texte qui liste les problèmes de chaque vanne, ex. « non connectée ; doublon ; manque ETAT »."""
    def colonne(nom):
        return vannes[nom] if nom in vannes.columns else pd.Series("", index=vannes.index)

    sans_geom = vannes.geometry.isna() | vannes.geometry.is_empty
    regles = [
        (sans_geom, lambda _: "sans géométrie"),
        (~sans_geom & (colonne("CONNECTEE") == "Non"), lambda _: "non connectée"),
        (colonne("DOUBLON") == "Oui", lambda _: "doublon"),
        (colonne("MANQUE") != "", lambda i: "manque " + vannes.at[i, "MANQUE"]),
        (colonne("HORS_LISTE") != "", lambda i: "hors liste " + vannes.at[i, "HORS_LISTE"]),
        (colonne("DIAM_OK") == "Non", lambda _: "diamètre différent de la conduite"),
        (colonne("HORS_TERR") == "Oui", lambda _: "hors territoire"),
    ]
    textes = {i: [] for i in vannes.index}
    for masque, libelle in regles:
        for i in vannes.index[masque.to_numpy()]:
            textes[i].append(libelle(i))
    return pd.Series({i: " ; ".join(t) for i, t in textes.items()})


def ecrire_rapport(vannes: gpd.GeoDataFrame, chemin: Path, entree: Path, mois_export: str,
                   tolerance: float) -> None:
    """Rapport CSV (séparateur « ; », lisible directement dans Excel) : nombre de vannes par anomalie."""
    def compte(nom, valeur):
        return int((vannes[nom] == valeur).sum()) if nom in vannes.columns else "non contrôlé"

    def compte_rempli(nom):
        return int((vannes[nom] != "").sum()) if nom in vannes.columns else "non contrôlé"

    lignes = [
        ("Fichier contrôlé", entree.name),
        ("Date du contrôle", date.today().strftime(FORMAT_DATE_SORTIE)),
        ("Livraison", mois_export),
        ("Vannes contrôlées", len(vannes)),
        (f"Non connectées (tolérance {tolerance} m)", compte("CONNECTEE", "Non")),
        ("Doublons", compte("DOUBLON", "Oui")),
        ("Champs obligatoires vides", compte_rempli("MANQUE")),
        ("Valeurs hors liste", compte_rempli("HORS_LISTE")),
        ("Diamètre différent de la conduite", compte("DIAM_OK", "Non")),
        ("Hors territoire", compte("HORS_TERR", "Oui")),
        ("Vannes avec au moins une anomalie", int((vannes["ANOMALIES"] != "").sum())),
    ]
    pd.DataFrame(lignes, columns=["Contrôle", "Nombre"]).to_csv(
        chemin, sep=";", index=False, encoding="utf-8-sig")


# --- Traitement complet ----------------------------------------------------
def preparer_vannes(entree: Path, conduites_shp: Path, perimetre_shp: Path | None, sortie: Path,
                    mois_export: str, tolerance: float = TOLERANCE_M) -> gpd.GeoDataFrame:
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

    # 4. Mois de la livraison
    vannes["EXP_SAUR"] = mois_export

    # 5. Date de pose au format JJ/MM/AAAA
    if CHAMP_DATE in vannes.columns:
        brut = vannes[CHAMP_DATE]
        dates = pd.to_datetime(brut, format=FORMAT_DATE_ENTREE, errors="coerce")
        invalides = dates.isna() & ~est_vide(brut)
        if invalides.any():
            print(f"  Attention : {invalides.sum()} date(s) de pose illisible(s), laissée(s) vide(s)")
        vannes[CHAMP_DATE] = dates.dt.strftime(FORMAT_DATE_SORTIE)
        print(f"  {dates.isna().sum()} vanne(s) sans date de pose")
    else:
        print(f"  Attention : champ {CHAMP_DATE} absent, dates non converties")

    # 6. Reprojection
    vannes = vannes.to_crs(CRS_CIBLE)

    # 7 à 12. Contrôles qualité
    conduites = gpd.read_file(conduites_shp)
    if conduites.crs is None:
        raise ValueError("La couche des conduites n'a pas de système de coordonnées (fichier .prj manquant).")
    print("Contrôles qualité :")
    vannes = controle_connexion(vannes, conduites, tolerance)
    vannes = controle_doublons(vannes, DISTANCE_DOUBLON_M)
    vannes = controle_obligatoires(vannes)
    vannes = controle_valeurs(vannes)
    vannes = controle_diametre(vannes)
    vannes = controle_territoire(vannes, perimetre_shp)
    vannes["ANOMALIES"] = resumer_anomalies(vannes)

    a_corriger = vannes[vannes["ANOMALIES"] != ""]
    print(f"  {len(vannes) - len(a_corriger)} vanne(s) sans anomalie, {len(a_corriger)} à corriger")

    # Contrôle des noms de champs (10 caractères au plus dans un shapefile), puis enregistrement
    trop_longs = [c for c in vannes.columns if c != geom and len(c) > 10]
    if trop_longs:
        raise ValueError(f"Noms de champs trop longs pour un shapefile : {', '.join(trop_longs)}")
    sortie.parent.mkdir(parents=True, exist_ok=True)
    vannes.to_file(sortie, driver="ESRI Shapefile", encoding="utf-8")
    print(f"{len(vannes)} vannes enregistrées dans {sortie} ({CRS_CIBLE})")

    # Vannes à corriger, dans un fichier à part (la liste d'un traitement précédent est effacée)
    fichier_corrections = sortie.with_name(sortie.stem + "_a_corriger.shp")
    for ancien in sortie.parent.glob(fichier_corrections.stem + ".*"):
        ancien.unlink()
    if not a_corriger.empty:
        a_corriger.to_file(fichier_corrections, driver="ESRI Shapefile", encoding="utf-8")
        print(f"  Vannes à corriger enregistrées dans {fichier_corrections}")

    # Rapport de contrôle
    rapport = sortie.with_name(sortie.stem + "_rapport.csv")
    ecrire_rapport(vannes, rapport, entree, mois_export, tolerance)
    print(f"  Rapport de contrôle enregistré dans {rapport}")
    return vannes


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Préparation et contrôle des vannes AEP avant intégration")
    parser.add_argument("--entree", type=Path, default=ENTREE, help="shapefile des vannes")
    parser.add_argument("--conduites", type=Path, default=CONDUITES, help="shapefile des conduites AEP")
    parser.add_argument("--perimetre", type=Path, default=PERIMETRE, help="shapefile du territoire")
    parser.add_argument("--sortie", type=Path, default=SORTIE, help="shapefile à créer")
    parser.add_argument("--mois", default=mois_courant(), help="valeur du champ EXP_SAUR, ex. « Mai 2023 »")
    parser.add_argument("--tolerance", type=float, default=TOLERANCE_M,
                        help="distance maximale vanne - conduite, en mètres")
    args = parser.parse_args()
    preparer_vannes(args.entree, args.conduites, args.perimetre, args.sortie, args.mois, args.tolerance)
