-- Fonction appelée par les actions Lizmap. À exécuter une fois avec un administrateur de la base
-- (le compte « lizmap » ne peut pas créer dans le schéma public) :
--   docker exec -i lizmap-serveur-postgis-1 psql -U postgres -d lizmap -v ON_ERROR_STOP=1 < actions.sql
CREATE OR REPLACE FUNCTION public.lizmap_get_data(p json) RETURNS json LANGUAGE plpgsql STABLE AS $f$
DECLARE
  nom_action text := p->>'action_name';
  id_objet   bigint := (p->>'feature_id')::bigint;
  table_     text := p->>'layer_schema' || '.' || (p->>'layer_table');
  source     geometry;
  libelle    text;
  message    text;
  resultats  json;
BEGIN
  -- seules les couples action / table prévus sont acceptés
  IF NOT ((nom_action = 'batiments_500m' AND table_ IN ('timbi.equipements', 'timbi_services.res_points_eau'))
       OR (nom_action IN ('equipements_district', 'batiments_loin_eau', 'batiments_loin_ecole') AND table_ = 'timbi.districts')) THEN
    RAISE EXCEPTION 'action non prévue';
  END IF;
  EXECUTE format('SELECT geom FROM %I.%I WHERE fid = $1', p->>'layer_schema', p->>'layer_table')
    INTO source USING id_objet;
  IF source IS NULL THEN RETURN json_build_object('type', 'FeatureCollection', 'features', '[]'::json); END IF;

  IF nom_action = 'batiments_500m' THEN
    SELECT json_agg(ST_AsGeoJSON(geom)::json), count(*) INTO resultats, libelle
      FROM timbi.batiments WHERE ST_DWithin(geom::geography, source::geography, 500);
    message := libelle || ' bâtiments à moins de 500 m';
  ELSIF nom_action IN ('batiments_loin_eau', 'batiments_loin_ecole') THEN
    SELECT json_agg(ST_AsGeoJSON(geom)::json),
           count(*) || CASE WHEN nom_action = 'batiments_loin_eau' THEN ' bâtiments à plus de 500 m d''un point d''eau'
                            ELSE ' bâtiments à plus de 2 km d''une école' END
      INTO resultats, message
      FROM timbi.batiments
     WHERE CASE WHEN nom_action = 'batiments_loin_eau' THEN loin_eau ELSE loin_ecole END
       AND ST_Within(ST_PointOnSurface(geom), source);
  ELSIF nom_action = 'equipements_district' THEN
    SELECT json_agg(ST_AsGeoJSON(geom)::json) INTO resultats FROM timbi.equipements WHERE ST_Within(geom, source);
    SELECT coalesce(string_agg(categorie || ' : ' || n, ', ' ORDER BY categorie), 'Aucun équipement connu')
      INTO message
      FROM (SELECT categorie, count(*) n FROM timbi.equipements WHERE ST_Within(geom, source) GROUP BY categorie) t;
  END IF;

  -- le premier objet est toujours la source : il porte le message affiché par Lizmap
  RETURN json_build_object('type', 'FeatureCollection', 'features',
    (SELECT json_agg(f ORDER BY rang) FROM (
       SELECT 0 AS rang, json_build_object('type', 'Feature', 'geometry', ST_AsGeoJSON(source)::json,
                                           'properties', json_build_object('message', message)) AS f
       UNION ALL
       SELECT 1, json_build_object('type', 'Feature', 'geometry', g, 'properties', json_build_object())
       FROM json_array_elements(coalesce(resultats, '[]'::json)) AS g) t));
END $f$;
