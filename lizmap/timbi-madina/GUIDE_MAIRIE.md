# WebSIG de la sous-préfecture de Timbi Madina — guide de la mairie

## Deux accès

| Accès | Pour qui | Contenu |
|---|---|---|
| Carte publique (répertoire « Timbi Madina ») | tout le monde, sans compte | carte, relief, itinéraire, analyses, impression |
| Espace agents (répertoire « Timbi Madina - Espace agents ») | agents avec un compte | la carte publique, plus la saisie et le suivi |

## Qui fait quoi

| Groupe | Saisit et modifie | Voit en plus des couches communes |
|---|---|---|
| Agents | signalements | — |
| Adressage | signalements, voies, adresses | — |
| Foncier | signalements, parcelles | parcelles |
| Déchets | signalements, points de déchets | — |
| Environnement | signalements, zones protégées, atteintes | atteintes à l'environnement |
| Réseaux | signalements, lampadaires, points d'eau | — |
| Marchés | signalements, marchés et gares, places | places de marché |
| Superviseurs | tout, et le statut des signalements | tout |

Les parcelles, les atteintes à l'environnement et les places de marché contiennent des noms de personnes :
elles ne sont visibles que par leur service, les superviseurs et l'administrateur.

## Créer un compte (administrateur)

1. Se connecter, puis ouvrir **Administration**.
2. **Utilisateurs** : créer le compte (identifiant et courriel). La personne choisit son mot de passe.
3. **Groupes** : ajouter la personne au groupe de son service (plusieurs groupes possibles).

Ne jamais partager un compte : chaque fiche garde le nom de la personne qui l'a créée et modifiée.

## Saisir une fiche

1. Ouvrir l'espace agents et se connecter.
2. Icône **Édition**, choisir la couche, **Ajouter**.
3. Dessiner sur la carte, remplir le formulaire, joindre une photo si besoin, **Enregistrer**.

Le numéro (par exemple `DS-00012`), la date et l'auteur sont remplis automatiquement.
Une fiche ne se supprime pas depuis l'application : on change son statut ou son état.

## Suivre un signalement

`À valider` → `Validé` → `Affecté` → `En cours` → `Traité`, ou `Rejeté` (avec le motif).

Seul un superviseur change le statut. Après validation, lui seul peut encore modifier la fiche.
La liste se filtre par statut (icône **Filtre**) et s'exporte depuis les tableaux (icône **Tables**).

## Consulter et croiser les données

| Besoin | Comment |
|---|---|
| Bâtiments à moins de 500 m d'un équipement ou d'un point d'eau | cliquer l'objet, choisir l'action dans sa fiche |
| Équipements d'un district | cliquer le district, choisir l'action |
| Imprimer une fiche de district ou de parcelle (foncier) | icône **Imprimer** dans la fiche de l'objet, format PDF |
| Filtrer par district, priorité, service, date, statut | icône **Filtre** |
| Voir l'image satellite | **Fond de carte**, « Image satellite » |

À la saisie des parcelles, voies, zones et adresses, activer l'**accrochage** pour coller les tracés entre eux.

## Limites à connaître

- Une connexion internet est nécessaire ; il n'y a pas de saisie hors connexion.
- Les villages et équipements issus d'OpenStreetMap sont incomplets : à vérifier sur le terrain.
- La limite du district de Madina centre reste à tracer.
- L'image satellite vient du service en ligne d'Esri : vérifier ses conditions d'utilisation avant la mise en ligne.

## Reconstruire les projets (administrateur technique)

Ordre : `preparer_donnees.py`, `relief.py`, `creer_projet.py`, `creer_agents.py`, puis `enrichir.py`.
Une seule fois par base, avec un administrateur PostgreSQL : `actions.sql`.

## Analyses par district

- **Desserte** : cliquer un district, puis « Bâtiments loin d'un point d'eau » (plus de 500 m) ou
  « Bâtiments loin d'une école » (plus de 2 km). Distances à vol d'oiseau. Les graphiques « Statistiques »
  comparent les districts. Le calcul pour l'eau se met à jour à chaque saisie d'un point d'eau ; un point
  « En panne » ou « Fermée » n'est pas compté. Après l'ajout d'écoles, relancer `enrichir.py`.
- **Signalements en retard** (espace agents) : ni traités ni rejetés, créés depuis plus de 15 jours.
  Couche « Signalements en retard », tableau dans « Données » et graphique par service.
- **Rapport** : imprimer la « Fiche district » en PDF.

Les résultats sur l'eau n'ont de sens qu'une fois les points d'eau recensés sur le terrain.
