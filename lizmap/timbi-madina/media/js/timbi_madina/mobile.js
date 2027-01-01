// Sur téléphone, le panneau « Localisation » n'occupe pas l'écran à l'ouverture : il reste dans le menu.
(() => {
  if (!window.matchMedia('(max-width: 767px)').matches) return;
  // le panneau s'ouvre après le chargement de la carte : on l'attend (20 s au plus), puis on le ferme une fois
  let essais = 0;
  const attente = setInterval(() => {
    const actif = document.querySelector('#mapmenu li.locate.active a');
    if (actif) actif.click();
    if (actif || ++essais > 40) clearInterval(attente);
  }, 500);
})();
