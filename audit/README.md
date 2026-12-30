# Journal d'audit

Une base SQLite locale qui dit ce que l'agent de dépôt et la revue du dossier ont fait, refusé, bloqué ou demandé. Elle ne contient ni valeur de champ, ni CIN, ni nom, ni e-mail, ni téléphone, ni contenu de document.

- **Chemin** : `data/audit/journal.sqlite` (jamais versionné), ou `FUNDPILOT_AUDIT_DB`. En mode WAL, évitez un dossier synchronisé (OneDrive, Dropbox) : la synchronisation peut verrouiller ou abîmer la base, et l'enverrait dans le nuage.
- **Écriture** : `Journal.ajouter`, et rien d'autre. Un évènement est durable avant que l'agent n'agisse ; si l'écriture échoue, l'agent s'arrête.
- **Schéma** : `migrations/0001_journal.sql`, `0002_controles_et_arret.sql`, puis la suivante ; la version appliquée est dans `PRAGMA user_version`.

## Ce qui est noté

| `type` | `cible` | `resultat` |
|---|---|---|
| `action_agent` | libellé du champ | `engage` (avant d'agir), puis `ok` ou `echec` |
| `action_refusee` | libellé du champ | `refusee` |
| `domaine_bloque` | hôte demandé | `bloque` |
| `injection_suspectee` | endroit (étiquette, texte caché, nom de fichier, réponse du modèle) | `ignoree` |
| `plafond_atteint` | plafond | `arret`, ou `regles_seules` pour un plafond du modèle |
| `appel_modele` | modèle | `engage`, puis `ok` ou `echec` (durée, jetons) |
| `consentement` | `lancement`, `declarations`, `envoi_final`, `reprise` | `accorde` ou `refuse` |
| `envoi` | hôte du portail | `engage`, `demande`, `recu` |
| `erreur` | `agent` | `arret` |
| `texte_refuse` | section ou champ du dossier | `texte_deterministe` (motifs : `nombre_non_calcule`, `promesse`, `cin_hors_dossier`...) |
| `arret_utilisateur` | `agent` | `arret`, ou `envoi_incertain` si l'envoi était déjà approuvé, ou `envoi_recu` si le portail l'avait enregistré |

`id_depot` et `id_session` sont des pseudonymes tirés au hasard. Les échanges avec l'assistant sont sous un pseudonyme `assistant_...`, un par lancement de l'application ; leurs jetons sont estimés. Les textes refusés pendant la construction d'un dossier sont sous un pseudonyme `dossier_...`.

La revue du dossier (`revue/`) est sous un pseudonyme `revue_...`, un par revue. Pour elle, `cible` est le rôle (`redacteur`, `banquier`, `verificateur`) et le détail porte l'outil, la durée et le mode ; la dernière ligne (`revue`, `terminee` ou `arretee`) porte le nombre de tours et d'appels. Jamais un texte, une remarque ni un nombre du dossier.

## La chaîne d'empreintes

Chaque ligne porte le SHA-256 de son contenu et de l'empreinte de la ligne précédente **du même dépôt**. Une chaîne par dépôt permet d'effacer un dépôt entier sans casser les autres. `verifier_chaine()` recalcule tout et donne la première ligne altérée ; les identifiants manquants qui ne sont pas dans `suppressions` sont signalés aussi.

Limite : l'empreinte n'a pas de clé secrète. Elle révèle une modification, mais quelqu'un qui peut écrire dans le fichier et connaît ce code peut recalculer toute une chaîne. Pour une preuve opposable, il faudrait déposer régulièrement la dernière empreinte ailleurs.

## Masquage

`masque.py` filtre tout avant l'écriture : clés de détail inconnues retirées, motifs personnels (CIN, e-mail, téléphone, dates, numéros) et valeurs du dossier en cours remplacés par `[masqué]`. Un nom propre qui ne vient pas du dossier en cours (écrit par la page elle-même, par exemple) ne peut pas être reconnu.

## Conservation et effacement

- **Purge** : au départ de chaque dépôt, les dépôts dont le dernier évènement a plus de `FUNDPILOT_AUDIT_JOURS` jours (30 par défaut) sont effacés en entier. À la main : `python -m audit purger`.
- **À votre demande** : `python -m audit supprimer <id_depot>`, avec confirmation.

La base refuse `UPDATE` et `DELETE`. Un effacement recopie donc les dépôts gardés, à l'identique, dans une table neuve qui remplace l'ancienne. Il laisse une ligne dans la table `suppressions` : pseudonyme, motif, nombre de lignes.

## Lecture

```powershell
python -m audit verifier
python -m audit exporter --format csv --type domaine_bloque --depuis 2026-12-01
```

En Python : `audit.lecture.evenements(id_depot=, type=, depuis=, jusqu_a=)`, `exporter`, `verifier_chaine`.
