// Outil « Filtrer » : les objets trouvés sont coloriés comme une sélection et restent seuls affichés.
// pas d'attente de « uicreated » : Lizmap l'a parfois déjà émis quand ce fichier arrive
(() => {
  const GARDEES = ['Limite de la sous-préfecture', 'Districts', 'Relief', 'Pentes', 'Courbes de niveau'];
  const filtres = new Set();    // couches actuellement filtrées
  const tours = {};             // ignore la réponse d'un filtre remplacé entre-temps
  let avant = null;             // couches affichées avant le premier filtre

  const feuilles = () => lizMap.mainLizmap.state.rootMapGroup.findMapLayers();

  const afficher = () => {
    if (filtres.size) {
      avant ??= new Map(feuilles().map((c) => [c.name, c.checked]));
      for (const c of feuilles()) {
        if (filtres.has(c.name)) c.checked = true;
        else if (!GARDEES.includes(c.name)) c.checked = false;
      }
    } else if (avant) {
      for (const c of feuilles()) c.checked = avant.get(c.name) ?? c.checked;
      avant = null;
    }
    // le fond de carte dessine lui aussi les maisons : on le masque pendant un filtre sur les bâtiments
    lizMap.mainLizmap.map.getLayers().getArray()
      .find((g) => g.getProperties().name === 'LizmapBaseLayersGroup')
      ?.setVisible(!filtres.has('Bâtiments'));
  };

  const colorier = (couche, identifiants) => {
    lizMap.config.layers[couche].selectedFeatures = identifiants;
    lizMap.events.triggerEvent('layerSelectionChanged',
      { featureType: couche, featureIds: identifiants, updateDrawing: true });
  };

  const zoomer = (objets) => {
    const bornes = [Infinity, Infinity, -Infinity, -Infinity];
    const lire = (c) => {
      if (typeof c[0] !== 'number') { c.forEach(lire); return; }
      const x = c[0] * 20037508.342789 / 180;
      const y = Math.log(Math.tan((90 + c[1]) * Math.PI / 360)) * 6378137;
      bornes[0] = Math.min(bornes[0], x); bornes[1] = Math.min(bornes[1], y);
      bornes[2] = Math.max(bornes[2], x); bornes[3] = Math.max(bornes[3], y);
    };
    for (const o of objets) if (o.geometry) lire(o.geometry.coordinates);
    if (bornes[0] !== Infinity) {
      lizMap.mainLizmap.map.getView().fit(bornes, { padding: [60, 60, 60, 60], minResolution: 2 });
    }
  };

  lizMap.events.on({
    layerFilterParamChanged: async (e) => {
      const couche = e.featureType;
      const config = lizMap.config.layers[couche];
      if (!config) return;
      const tour = (tours[couche] = (tours[couche] || 0) + 1);
      const expression = e.filter && config.request_params?.exp_filter;
      if (!expression) {
        if (filtres.delete(couche)) { colorier(couche, []); afficher(); }
        return;
      }
      const adresse = `${lizUrls.wms}?${new URLSearchParams(lizUrls.params)}`;
      const reponse = await fetch(adresse, { method: 'POST', body: new URLSearchParams({
        SERVICE: 'WFS', VERSION: '1.0.0', REQUEST: 'GetFeature', TYPENAME: config.typename || couche,
        OUTPUTFORMAT: 'GeoJSON', EXP_FILTER: expression }) });
      const objets = (await reponse.json()).features || [];
      if (tour !== tours[couche]) return;
      filtres.add(couche);
      afficher();
      colorier(couche, objets.map((o) => String(o.id).split('.').pop()));
      zoomer(objets);
    },
  });
})();
