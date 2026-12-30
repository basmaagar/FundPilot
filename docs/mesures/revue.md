# Mesures de la revue du dossier

Une section par mode, réécrite à chaque lancement de `python -m revue.evaluate`. Les dossiers et les identités sont fictifs.
La note compte dix critères objectifs par document (`revue/criteres.py`) ; elle dit si une information est présente et cohérente, pas si le projet est bon.

À lire avec prudence : le Rédacteur automatique complète justement ce que la grille vérifie (part de l'apport, mensualité, pièces, lecture des tableaux). Le gain mesure donc
des informations ajoutées, tirées des calculs et des réponses, pas une qualité d'écriture. Les écarts ne viennent que des textes d'un modèle : sans modèle, zéro est attendu.

<!-- automatique -->
## Sans modèle (automatique)

Lancé le 30 décembre 2026, 12 dossiers fictifs, 12 programmes, 6 profils.
Aucun appel au modèle, aucun accès au réseau : le résultat est reproductible.

| Mesure | Valeur |
|---|---|
| Revues terminées | 12 sur 12 |
| Score moyen avant (sur 10) | 5,59 |
| Score moyen après (sur 10) | 8,09 |
| Business plan (12) | 5,17 → 8,58 |
| Prévisions financières (12) | 5,33 → 9,00 |
| CV du porteur de projet (10) | 6,40 → 6,40 |
| Tours par revue, en moyenne | 2,0 |
| Appels au modèle par revue, en moyenne | 0,0 |
| Textes révisés par revue, en moyenne | 4,8 |
| Écarts attrapés par le vérificateur, au total | 0 |
| Points bloquants laissés à la personne, au total | 10 |
| Taux de repli (modèle abandonné en cours de revue) | sans objet |
| Durée par revue, moyenne et maximum | 0,3 s, 0,3 s |

| n° | Programme | Profil | Notes avant → après (business plan ; prévisions ; CV s'il est demandé) | Tours | Appels | Écarts | Repli | Durée |
|---|---|---|---|---|---|---|---|---|
| 1 | Damane Intelak (et variante rurale Intelak Al Moustatmir Al Qarawi) | complet | 8 → 10 ; 6 → 10 ; 10 → 10 | 1 | 0 | 0 | non | 0,3 s |
| 2 | Damane Express | apport faible | 5 → 10 ; 6 → 10 ; 3 → 3 | 1 | 0 | 0 | non | 0,2 s |
| 3 | Ilayki Invest | textes courts | 3 → 5 ; 5 → 9 ; 5 → 5 | 3 | 0 | 0 | non | 0,3 s |
| 4 | INDH - appui à l'entrepreneuriat | sans apport | 4 → 8 ; 6 → 9 ; 10 → 10 | 1 | 0 | 0 | non | 0,2 s |
| 5 | Tech Start | montant trop élevé | 5 → 10 ; 4 → 8 ; 3 → 3 | 1 | 0 | 0 | non | 0,3 s |
| 6 | Charte de l'investissement - dispositif de soutien aux TPME (décret 2-25-342) | plan déséquilibré | 4 → 8 ; 5 → 8 | 3 | 0 | 0 | non | 0,3 s |
| 7 | Tech Boost | complet | 5 → 10 ; 6 → 10 ; 10 → 10 | 1 | 0 | 0 | non | 0,3 s |
| 8 | MDM Invest | apport faible | 7 → 9 ; 6 → 10 | 3 | 0 | 0 | non | 0,2 s |
| 9 | Programmes PACT' de Maroc PME | textes courts | 4 → 6 ; 5 → 9 ; 5 → 5 | 1 | 0 | 0 | non | 0,2 s |
| 10 | CapAccess (crédit conjoint senior / junior) | sans apport | 4 → 8 ; 6 → 9 ; 10 → 10 | 3 | 0 | 0 | non | 0,2 s |
| 11 | Start-TPE (prêt d'honneur fonds de roulement) | montant trop élevé | 8 → 10 ; 4 → 8 ; 3 → 3 | 3 | 0 | 0 | non | 0,2 s |
| 12 | Green Invest (énergies renouvelables) | plan déséquilibré | 5 → 9 ; 5 → 8 ; 5 → 5 | 3 | 0 | 0 | non | 0,3 s |
<!-- fin -->

<!-- modele -->
## Avec modèle

Lancé le 30 décembre 2026, 5 dossiers fictifs, 5 programmes, 5 profils.
Modèle : gemini-3.5-flash-lite, 15 s par appel, 60 s par dossier au plus, une relance.

| Mesure | Valeur |
|---|---|
| Revues terminées | 5 sur 5 |
| Score moyen avant (sur 10) | 5,53 |
| Score moyen après (sur 10) | 8,00 |
| Business plan (5) | 5,00 → 8,60 |
| Prévisions financières (5) | 5,40 → 9,20 |
| CV du porteur de projet (5) | 6,20 → 6,20 |
| Tours par revue, en moyenne | 2,4 |
| Appels au modèle par revue, en moyenne | 4,6 |
| Textes révisés par revue, en moyenne | 5,0 |
| Écarts attrapés par le vérificateur, au total | 1 |
| Points bloquants laissés à la personne, au total | 3 |
| Taux de repli (modèle abandonné en cours de revue) | 60 % |
| Durée par revue, moyenne et maximum | 12,8 s, 19,8 s |

| n° | Programme | Profil | Notes avant → après (business plan ; prévisions ; CV s'il est demandé) | Tours | Appels | Écarts | Repli | Durée |
|---|---|---|---|---|---|---|---|---|
| 1 | Damane Intelak (et variante rurale Intelak Al Moustatmir Al Qarawi) | complet | 8 → 10 ; 6 → 10 ; 10 → 10 | 2 | 4 | 0 | non | 11,3 s |
| 2 | Damane Express | apport faible | 5 → 10 ; 6 → 10 ; 3 → 3 | 2 | 3 | 0 | réponse illisible | 9,7 s |
| 3 | Ilayki Invest | textes courts | 3 → 5 ; 5 → 9 ; 5 → 5 | 3 | 7 | 0 | non | 19,8 s |
| 4 | INDH - appui à l'entrepreneuriat | sans apport | 4 → 8 ; 6 → 9 ; 10 → 10 | 2 | 4 | 0 | réponse illisible | 11,1 s |
| 5 | Tech Start | montant trop élevé | 5 → 10 ; 4 → 8 ; 3 → 3 | 3 | 5 | 1 | modèle indisponible | 11,9 s |
<!-- fin -->
