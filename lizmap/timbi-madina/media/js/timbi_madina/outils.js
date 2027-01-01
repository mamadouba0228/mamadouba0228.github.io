/* WebSIG de Timbi Madina : itinéraire (export GPX), isochrones et tampons.
 * Les calculs sont faits dans le navigateur, à partir des couches lues en WFS. */
(function () {
  'use strict';

  var LAT0 = 11.2, KX = 111320 * Math.cos(LAT0 * Math.PI / 180), KY = 110574;
  // vitesses estimées en km/h ; un véhicule n'emprunte pas les sentiers
  var VITESSES = { 'Route principale': 40, 'Route secondaire': 30, 'Rue': 20, 'Piste': 12 };
  var PIETON = 4.5, ACCROCHAGE_MAX = 600;
  var COULEURS = ['#08519c', '#3182bd', '#9ecae1'];

  lizMap.events.on({ uicreated: initialiser });

  function initialiser() {
    var ol = lizMap.ol, carte = lizMap.mainLizmap.map, donnees = {}, graphe = null;
    var source = new ol.source.Vector();
    var couche = new ol.layer.Vector({ source: source });
    couche.setZIndex(1000);
    carte.addToolLayer(couche);

    // ---------- Données ----------
    function wfs(nom) {
      if (!donnees[nom]) {
        var p = new URLSearchParams({
          repository: lizUrls.params.repository, project: lizUrls.params.project,
          SERVICE: 'WFS', VERSION: '1.0.0', REQUEST: 'GetFeature', TYPENAME: nom, OUTPUTFORMAT: 'GeoJSON'
        });
        donnees[nom] = fetch(lizUrls.wms + '?' + p).then(function (r) {
          if (!r.ok) throw new Error('Couche ' + nom + ' indisponible (' + r.status + ')');
          return r.json();
        }).catch(function (e) { delete donnees[nom]; throw e; });
      }
      return donnees[nom];
    }

    // ---------- Réseau ----------
    function metres(a, b) { return Math.hypot((b[0] - a[0]) * KX, (b[1] - a[1]) * KY); }
    function reseau() {
      if (graphe) return Promise.resolve(graphe);
      return wfs('Rues_et_pistes').then(function (fc) {
        var index = {}, noeuds = [], voisins = [];
        function noeud(c) {
          var k = c[0].toFixed(6) + ',' + c[1].toFixed(6);
          if (!(k in index)) { index[k] = noeuds.length; noeuds.push(c); voisins.push([]); }
          return index[k];
        }
        fc.features.forEach(function (f) {
          var g = f.geometry;
          var lignes = g.type === 'MultiLineString' ? g.coordinates : [g.coordinates];
          lignes.forEach(function (ligne) {
            for (var i = 1; i < ligne.length; i++) {
              var a = noeud(ligne[i - 1]), b = noeud(ligne[i]);
              if (a === b) continue;
              var arc = { m: metres(noeuds[a], noeuds[b]), classe: f.properties.classe };
              voisins[a].push({ vers: b, arc: arc });
              voisins[b].push({ vers: a, arc: arc });
            }
          });
        });
        graphe = { noeuds: noeuds, voisins: voisins };
        return graphe;
      });
    }
    function vitesse(classe, mode) { return mode === 'pied' ? PIETON : VITESSES[classe]; }
    function plusProche(g, c, mode) {
      var meilleur = -1, d = ACCROCHAGE_MAX;
      g.noeuds.forEach(function (n, i) {
        var dn = metres(c, n);
        if (dn < d && g.voisins[i].some(function (v) { return vitesse(v.arc.classe, mode); })) { d = dn; meilleur = i; }
      });
      return meilleur;
    }
    // Dijkstra avec tas binaire : temps (s) depuis le départ
    function dijkstra(g, depart, mode, limite) {
      var temps = new Array(g.noeuds.length).fill(Infinity), avant = [], tas = [[0, depart]];
      temps[depart] = 0;
      function ajouter(e) {
        var i = tas.push(e) - 1;
        while (i && tas[(i - 1) >> 1][0] > e[0]) { tas[i] = tas[(i - 1) >> 1]; i = (i - 1) >> 1; }
        tas[i] = e;
      }
      function retirer() {
        var tete = tas[0], dernier = tas.pop(), i = 0, n = tas.length;
        if (!n) return tete;
        for (;;) {
          var f = 2 * i + 1;
          if (f >= n) break;
          if (f + 1 < n && tas[f + 1][0] < tas[f][0]) f++;
          if (tas[f][0] >= dernier[0]) break;
          tas[i] = tas[f]; i = f;
        }
        tas[i] = dernier;
        return tete;
      }
      while (tas.length) {
        var e = retirer(), t = e[0], u = e[1];
        if (t > temps[u] || t > limite) continue;
        g.voisins[u].forEach(function (v) {
          var kmh = vitesse(v.arc.classe, mode);
          if (!kmh) return;
          var tv = t + v.arc.m / (kmh / 3.6);
          if (tv < temps[v.vers]) { temps[v.vers] = tv; avant[v.vers] = { de: u, m: v.arc.m }; ajouter([tv, v.vers]); }
        });
      }
      return { temps: temps, avant: avant };
    }

    // ---------- Dessin et saisie ----------
    function versCarte(c) { return ol.proj.transform(c, 'EPSG:4326', carte.getView().getProjection()); }
    function depuisCarte(c) { return ol.proj.transform(c, carte.getView().getProjection(), 'EPSG:4326'); }
    function dessiner(geometrie, style, groupe) {
      var f = new ol.Feature(geometrie);
      f.setStyle(style);
      f.set('groupe', groupe);
      source.addFeature(f);
    }
    function effacer(groupe) {
      source.getFeatures().filter(function (f) { return f.get('groupe') === groupe; })
        .forEach(function (f) { source.removeFeature(f); });
    }
    function trait(couleur, largeur) { return new ol.style.Style({ stroke: new ol.style.Stroke({ color: couleur, width: largeur }) }); }
    function marqueur(c, texte, groupe) {
      dessiner(new ol.geom.Point(versCarte(c)), new ol.style.Style({
        image: new ol.style.Circle({ radius: 11, fill: new ol.style.Fill({ color: '#d9480f' }), stroke: new ol.style.Stroke({ color: '#fff', width: 2 }) }),
        text: new ol.style.Text({ text: texte, fill: new ol.style.Fill({ color: '#fff' }), font: 'bold 12px sans-serif' })
      }), groupe);
    }
    // un clic sur la carte, sans ouvrir d'infobulle
    var enAttente = null, aide = null, minuterie = null;
    function choisirPoint(message, suite) {
      var popup = lizMap.mainLizmap.popup;
      if (enAttente) { carte.un('singleclick', enAttente.f); popup.active = enAttente.popup; }
      var avant = enAttente ? enAttente.popup : popup.active;
      clearTimeout(minuterie);
      popup.active = false;
      var f = function (evt) {
        carte.un('singleclick', f);
        enAttente = null;
        if (aide) aide.remove();
        minuterie = setTimeout(function () { popup.active = avant; }, 300);
        suite(depuisCarte(evt.coordinate));
      };
      enAttente = { f: f, popup: avant };
      carte.on('singleclick', f);
      if (aide) aide.remove();
      aide = lizMap.addMessage(message, 'info', true);
    }
    function maPosition(suite) {
      navigator.geolocation.getCurrentPosition(
        function (p) { suite([p.coords.longitude, p.coords.latitude]); },
        function () { lizMap.addMessage('Position indisponible.', 'error', true); });
    }
    function telecharger(nom, contenu, type) {
      var a = document.createElement('a');
      a.href = URL.createObjectURL(new Blob([contenu], { type: type }));
      a.download = nom;
      a.click();
      URL.revokeObjectURL(a.href);
    }
    function duree(s) {
      var min = Math.round(s / 60);
      return min < 60 ? min + ' min' : Math.floor(min / 60) + ' h ' + String(min % 60).padStart(2, '0');
    }
    var MODES = '<option value="vehicule">En véhicule</option><option value="pied">À pied</option>';
    function $id(i) { return document.getElementById(i); }
    function erreur(e) { lizMap.addMessage(e.message, 'error', true); }

    // ---------- Panneau Itinéraire ----------
    lizMap.addDock('itineraire', 'Itinéraire', 'minidock',
      '<div class="menu-content"><label>Mode <select id="iti-mode">' + MODES + '</select></label>' +
      '<p><button class="btn btn-sm" id="iti-pick">+ Point sur la carte</button> ' +
      '<button class="btn btn-sm" id="iti-gps">Ma position</button></p>' +
      '<ol id="iti-points"></ol><div id="iti-resultat"></div>' +
      '<p><button class="btn btn-sm" id="iti-gpx" disabled>Exporter GPX</button> ' +
      '<button class="btn btn-sm" id="iti-effacer">Effacer</button></p></div>', 'icon-road');

    var etapes = [], trace = null;
    function ajouterEtape(c) { etapes.push(c); calculerItineraire(); }
    function calculerItineraire() {
      effacer('iti');
      trace = null;
      $id('iti-gpx').disabled = true;
      $id('iti-points').innerHTML = etapes.map(function (c) { return '<li>' + c[1].toFixed(5) + ', ' + c[0].toFixed(5) + '</li>'; }).join('');
      etapes.forEach(function (c, i) { marqueur(c, String(i + 1), 'iti'); });
      $id('iti-resultat').textContent = etapes.length < 2 ? 'Placez au moins deux points.' : 'Calcul…';
      if (etapes.length < 2) return;
      var mode = $id('iti-mode').value;
      reseau().then(function (g) {
        var chemin = [], m = 0, s = 0;
        for (var k = 1; k < etapes.length; k++) {
          var a = plusProche(g, etapes[k - 1], mode), b = plusProche(g, etapes[k], mode);
          if (a < 0 || b < 0) throw new Error('Un point est à plus de ' + ACCROCHAGE_MAX + ' m d’une voie utilisable.');
          var r = dijkstra(g, a, mode, Infinity);
          if (r.temps[b] === Infinity) throw new Error('Aucun chemin trouvé entre les points ' + k + ' et ' + (k + 1) + '.');
          var morceau = [g.noeuds[b]];
          for (var n = b; n !== a; n = r.avant[n].de) { m += r.avant[n].m; morceau.unshift(g.noeuds[r.avant[n].de]); }
          s += r.temps[b];
          chemin = chemin.concat(morceau);
        }
        trace = chemin;
        var ligne = new ol.geom.LineString(chemin.map(versCarte));
        dessiner(ligne, trait('#ffffff', 9), 'iti');
        dessiner(ligne.clone(), trait('#e8590c', 5), 'iti');
        $id('iti-resultat').innerHTML = '<strong>' + (m / 1000).toFixed(1) + ' km</strong>, environ ' + duree(s);
        $id('iti-gpx').disabled = false;
      }).catch(function (e) { $id('iti-resultat').textContent = e.message; });
    }
    $id('iti-pick').onclick = function () { choisirPoint('Cliquez sur la carte pour placer le point.', ajouterEtape); };
    $id('iti-gps').onclick = function () { maPosition(ajouterEtape); };
    $id('iti-mode').onchange = calculerItineraire;
    $id('iti-effacer').onclick = function () { etapes = []; calculerItineraire(); $id('iti-resultat').textContent = ''; };
    $id('iti-gpx').onclick = function () {
      telecharger('itineraire-timbi-madina.gpx',
        '<?xml version="1.0" encoding="UTF-8"?>\n<gpx version="1.1" creator="WebSIG Timbi Madina" xmlns="http://www.topografix.com/GPX/1/1"><trk><trkseg>' +
        trace.map(function (c) { return '<trkpt lat="' + c[1] + '" lon="' + c[0] + '"/>'; }).join('') +
        '</trkseg></trk></gpx>', 'application/gpx+xml');
    };

    // ---------- Panneau Analyses ----------
    lizMap.addDock('analyses', 'Analyses', 'minidock',
      '<div class="menu-content"><h4>Isochrones</h4>' +
      '<label>Mode <select id="iso-mode">' + MODES + '</select></label>' +
      '<label>Durées (minutes) <input id="iso-durees" value="10, 20, 30"></label>' +
      '<p><button class="btn btn-sm" id="iso-pick">Départ sur la carte</button></p><div id="iso-resultat"></div>' +
      '<h4>Tampon autour d’un point</h4>' +
      '<label>Rayon (mètres) <input id="tam-rayon" type="number" value="1000" min="50" max="20000" step="50"></label>' +
      '<p><button class="btn btn-sm" id="tam-pick">Centre sur la carte</button></p><div id="tam-resultat"></div>' +
      '<p><button class="btn btn-sm" id="tam-csv" disabled>CSV des équipements</button> ' +
      '<button class="btn btn-sm" id="ana-effacer">Effacer</button></p>' +
      '<h4>Profil en long</h4>' +
      '<p><button class="btn btn-sm" id="pro-pick">Départ puis arrivée</button> ' +
      '<button class="btn btn-sm" id="pro-csv" disabled>CSV du profil</button></p><div id="pro-resultat"></div></div>', 'icon-screenshot');

    $id('iso-pick').onclick = function () {
      var minutes = $id('iso-durees').value.split(/[;,\s]+/).map(Number)
        .filter(function (v) { return v > 0; }).sort(function (a, b) { return a - b; }).slice(0, 3);
      if (!minutes.length) return erreur(new Error('Indiquez au moins une durée.'));
      var mode = $id('iso-mode').value;
      choisirPoint('Cliquez sur le point de départ.', function (c) {
        reseau().then(function (g) {
          effacer('iso');
          var depart = plusProche(g, c, mode);
          if (depart < 0) throw new Error('Aucune voie utilisable à moins de ' + ACCROCHAGE_MAX + ' m.');
          var r = dijkstra(g, depart, mode, minutes[minutes.length - 1] * 60);
          var classes = minutes.map(function () { return { lignes: [], m: 0 }; });
          g.voisins.forEach(function (liste, u) {
            liste.forEach(function (v) {
              if (v.vers < u || !vitesse(v.arc.classe, mode)) return;
              var t = Math.max(r.temps[u], r.temps[v.vers]);
              var k = minutes.findIndex(function (x) { return t <= x * 60; });
              if (k < 0) return;
              classes[k].lignes.push([versCarte(g.noeuds[u]), versCarte(g.noeuds[v.vers])]);
              classes[k].m += v.arc.m;
            });
          });
          classes.forEach(function (cl, k) {
            dessiner(new ol.geom.MultiLineString(cl.lignes), trait(COULEURS[k], 4), 'iso');
          });
          marqueur(c, 'D', 'iso');
          $id('iso-resultat').innerHTML = minutes.map(function (x, k) {
            return '<div><span style="color:' + COULEURS[k] + '">▆</span> jusqu’à ' + x + ' min : ' + (classes[k].m / 1000).toFixed(1) + ' km de voies</div>';
          }).join('');
        }).catch(erreur);
      });
    };

    var lignesCsv = null;
    $id('tam-pick').onclick = function () {
      var rayon = Number($id('tam-rayon').value);
      if (!(rayon > 0)) return erreur(new Error('Indiquez un rayon en mètres.'));
      choisirPoint('Cliquez sur le centre du tampon.', function (c) {
        effacer('tam');
        var contour = [];
        for (var i = 0; i <= 72; i++) {
          var a = i * Math.PI / 36;
          contour.push(versCarte([c[0] + rayon * Math.cos(a) / KX, c[1] + rayon * Math.sin(a) / KY]));
        }
        dessiner(new ol.geom.Polygon([contour]), new ol.style.Style({
          stroke: new ol.style.Stroke({ color: '#d9480f', width: 3 }), fill: new ol.style.Fill({ color: 'rgba(247,103,7,0.12)' })
        }), 'tam');
        marqueur(c, 'C', 'tam');
        Promise.all([wfs('Équipements'.replace(/ /g, '_')), wfs('Bâtiments'), wfs('Villages_et_hameaux')]).then(function (r) {
          function dedans(f) {
            var g = f.geometry;
            var p = g.type === 'Point' ? g.coordinates : g.type === 'Polygon' ? g.coordinates[0][0] : g.coordinates[0][0][0];
            return metres(c, p) <= rayon;
          }
          var equipements = r[0].features.filter(dedans), batiments = r[1].features.filter(dedans).length;
          var villages = r[2].features.filter(dedans).map(function (f) { return f.properties.nom; });
          var parCategorie = {};
          equipements.forEach(function (f) { parCategorie[f.properties.categorie] = (parCategorie[f.properties.categorie] || 0) + 1; });
          lignesCsv = [['categorie', 'nom', 'longitude', 'latitude', 'distance_m']].concat(equipements.map(function (f) {
            var p = f.geometry.coordinates;
            return [f.properties.categorie, f.properties.nom || '', p[0], p[1], Math.round(metres(c, p))];
          }));
          var zone = $id('tam-resultat');
          zone.textContent = '';
          [batiments + ' bâtiments', equipements.length + ' équipements']
            .concat(Object.keys(parCategorie).map(function (k) { return '– ' + k + ' : ' + parCategorie[k]; }))
            .concat(villages.length ? ['Villages et hameaux : ' + villages.join(', ')] : [])
            .forEach(function (texte) { zone.appendChild(document.createElement('div')).textContent = texte; });
          $id('tam-csv').disabled = false;
        }).catch(erreur);
      });
    };
    $id('tam-csv').onclick = function () {
      telecharger('tampon-equipements.csv', '\ufeff' + lignesCsv.map(function (l) {
        return l.map(function (v) {
          var t = String(v);
          // évite qu'un nom venu d'OpenStreetMap soit lu comme une formule par le tableur
          if (typeof v === 'string' && /^[=+\-@]/.test(t)) t = '\'' + t;
          return '"' + t.replace(/"/g, '""') + '"';
        }).join(';');
      }).join('\r\n'), 'text/csv;charset=utf-8');
    };
    // ---------- Profil en long (MNT Copernicus GLO-30) ----------
    var mnt = null, profil = null;
    function media(chemin) {
      var p = new URLSearchParams({ repository: lizUrls.params.repository, project: lizUrls.params.project, path: chemin });
      return fetch(lizUrls.media + '?' + p).then(function (r) {
        if (!r.ok) throw new Error('Relief indisponible (' + r.status + ')');
        return r;
      });
    }
    function relief() {
      if (!mnt) {
        mnt = Promise.all([
          media('media/relief/altitude.json').then(function (r) { return r.json(); }),
          media('media/relief/altitude.bin').then(function (r) { return r.arrayBuffer(); })
        ]).then(function (r) { r[0].z = new Uint16Array(r[1]); return r[0]; })
          .catch(function (e) { mnt = null; throw e; });
      }
      return mnt;
    }
    function altitude(m, c) {
      var i = Math.round((c[0] - m.x0) / m.dx), k = Math.round((c[1] - m.y0) / m.dy);
      return i < 0 || k < 0 || i >= m.largeur || k >= m.hauteur ? null : m.z[k * m.largeur + i] / 10;
    }
    function tracerProfil(a, b) {
      relief().then(function (m) {
        var longueur = metres(a, b), n = Math.min(300, Math.max(2, Math.round(longueur / 30)));
        var points = [];
        for (var i = 0; i <= n; i++) {
          var c = [a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n], z = altitude(m, c);
          if (z === null) throw new Error('Le profil sort de la zone couverte par le relief.');
          points.push({ d: longueur * i / n, z: z, c: c });
        }
        profil = points;
        dessiner(new ol.geom.LineString([versCarte(a), versCarte(b)]), trait('#5f3dc4', 4), 'pro');
        var zs = points.map(function (p) { return p.z; });
        var mini = Math.min.apply(null, zs), maxi = Math.max.apply(null, zs), ecart = Math.max(10, maxi - mini);
        var montee = zs.reduce(function (s, z, i) { return s + (i ? Math.max(0, z - zs[i - 1]) : 0); }, 0);
        var trace = points.map(function (p) {
          return (p.d / longueur * 300).toFixed(1) + ',' + (100 - (p.z - mini) / ecart * 90).toFixed(1);
        }).join(' ');
        $id('pro-resultat').innerHTML =
          '<svg viewBox="0 0 300 105" style="width:100%;max-width:420px" role="img" aria-label="Profil altimétrique">' +
          '<polygon points="0,105 ' + trace + ' 300,105" fill="#d0bfff"/>' +
          '<polyline points="' + trace + '" fill="none" stroke="#5f3dc4" stroke-width="1.5"/></svg>' +
          '<div>Distance : ' + (longueur / 1000).toFixed(2) + ' km</div>' +
          '<div>Altitude : ' + Math.round(mini) + ' à ' + Math.round(maxi) + ' m</div>' +
          '<div>Montée cumulée : ' + Math.round(montee) + ' m</div>';
        $id('pro-csv').disabled = false;
      }).catch(erreur);
    }
    $id('pro-pick').onclick = function () {
      effacer('pro');
      choisirPoint('Cliquez sur le départ du profil.', function (a) {
        marqueur(a, 'A', 'pro');
        choisirPoint('Cliquez sur l’arrivée du profil.', function (b) {
          marqueur(b, 'B', 'pro');
          tracerProfil(a, b);
        });
      });
    };
    $id('pro-csv').onclick = function () {
      telecharger('profil-timbi-madina.csv', '\ufeffdistance_m;altitude_m;longitude;latitude\r\n' + profil.map(function (p) {
        return [Math.round(p.d), p.z, p.c[0].toFixed(6), p.c[1].toFixed(6)].join(';');
      }).join('\r\n'), 'text/csv;charset=utf-8');
    };
    $id('ana-effacer').onclick = function () {
      effacer('iso'); effacer('tam'); effacer('pro');
      $id('pro-resultat').textContent = ''; $id('pro-csv').disabled = true;
      $id('iso-resultat').textContent = ''; $id('tam-resultat').textContent = '';
      $id('tam-csv').disabled = true;
    };
  }
})();
