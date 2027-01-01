-- Indicateurs par district et suivi des signalements. Exécuté par enrichir.py (compte « lizmap »).
-- Distances à vol d'oiseau : 500 m pour l'eau, 2 km pour l'école.
ALTER TABLE timbi.batiments ADD COLUMN IF NOT EXISTS loin_eau boolean;
ALTER TABLE timbi.batiments ADD COLUMN IF NOT EXISTS loin_ecole boolean;
ALTER TABLE timbi.districts ADD COLUMN IF NOT EXISTS nb_loin_eau integer;
ALTER TABLE timbi.districts ADD COLUMN IF NOT EXISTS nb_loin_ecole integer;
ALTER TABLE timbi.districts ADD COLUMN IF NOT EXISTS detail_equipements text;
ALTER TABLE timbi.districts ADD COLUMN IF NOT EXISTS localites text;
ALTER TABLE timbi.districts ADD COLUMN IF NOT EXISTS nb_sites integer;

CREATE OR REPLACE FUNCTION timbi.actualiser_indicateurs() RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  -- un point d'eau « En panne » ou « Fermée » ne dessert personne
  WITH eau AS (
    SELECT geom::geography g FROM timbi.equipements WHERE categorie = 'Point d''eau'
    UNION ALL
    SELECT geom::geography FROM timbi_services.res_points_eau
     WHERE coalesce(etat, 'En service') NOT IN ('En panne', 'Fermée')),
  ecoles AS (SELECT geom::geography g FROM timbi.equipements WHERE categorie = 'Enseignement'),
  calcul AS (
    SELECT b.fid,
           NOT EXISTS (SELECT 1 FROM eau WHERE ST_DWithin(b.geom::geography, eau.g, 500)) AS sans_eau,
           NOT EXISTS (SELECT 1 FROM ecoles WHERE ST_DWithin(b.geom::geography, ecoles.g, 2000)) AS sans_ecole
      FROM timbi.batiments b)
  UPDATE timbi.batiments b SET loin_eau = c.sans_eau, loin_ecole = c.sans_ecole
    FROM calcul c
   WHERE c.fid = b.fid AND (b.loin_eau, b.loin_ecole) IS DISTINCT FROM (c.sans_eau, c.sans_ecole);

  UPDATE timbi.districts d SET
    nb_loin_eau = (SELECT count(*) FROM timbi.batiments b
                    WHERE b.loin_eau AND ST_Within(ST_PointOnSurface(b.geom), d.geom)),
    nb_loin_ecole = (SELECT count(*) FROM timbi.batiments b
                      WHERE b.loin_ecole AND ST_Within(ST_PointOnSurface(b.geom), d.geom)),
    detail_equipements = coalesce((SELECT string_agg(categorie || ' : ' || n, ', ' ORDER BY categorie)
        FROM (SELECT categorie, count(*) n FROM timbi.equipements e
               WHERE ST_Within(e.geom, d.geom) GROUP BY categorie) t), 'aucun connu'),
    localites = coalesce((SELECT string_agg(l.nom, ', ' ORDER BY l.nom) FROM timbi.lieux l
                           WHERE ST_Within(l.geom, d.geom)), 'aucune connue'),
    nb_sites = (SELECT count(*) FROM timbi.sites_touristiques s WHERE s.district = d.nom);
END $$;

CREATE OR REPLACE FUNCTION timbi_services.apres_point_eau() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  PERFORM timbi.actualiser_indicateurs();
  RETURN NULL;
END $$;
DROP TRIGGER IF EXISTS indicateurs ON timbi_services.res_points_eau;
CREATE TRIGGER indicateurs AFTER INSERT OR UPDATE OR DELETE ON timbi_services.res_points_eau
  FOR EACH STATEMENT EXECUTE FUNCTION timbi_services.apres_point_eau();

SELECT timbi.actualiser_indicateurs();

-- signalements ni traités ni rejetés, créés depuis plus de 15 jours
CREATE OR REPLACE VIEW timbi_services.signalements_retard AS
  SELECT fid, geom::geometry(Point, 4326) AS geom, numero, type, description, priorite, statut,
         coalesce(service_affecte, 'Non affecté') AS service_affecte, district, cree_le,
         (current_date - cree_le::date) AS jours
    FROM timbi_services.signalements
   WHERE coalesce(statut, 'À valider') NOT IN ('Traité', 'Rejeté')
     AND cree_le < now() - interval '15 days';
