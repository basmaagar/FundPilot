# Migration de l'interface : Streamlit vers React

Objectif : remplacer l'interface, et rien d'autre. Le moteur (`kb`, `agents`, `dossier`, `submitter`, `delivery`, `identity`, `rag`, `storage`) ne change pas.
L'application Streamlit reste utilisable, telle quelle, comme solution de repli.

```
navigateur ── React (web/dist) ── /api/* (FastAPI, 127.0.0.1:8000) ── services/ (Python pur) ── moteur existant
                                                                         ▲
                                                 pages Streamlit ────────┘ (là où le déplacement est direct)
```

## 1. Inventaire des écrans Streamlit

### Commun (`ui/theme.py`, `ui/persist.py`, `ui/services.py`)
| Élément | Rôle | Dans React |
|---|---|---|
| Barre supérieure : Accueil, Programme, Objectif, Identité, Dossier et envoi | navigation | `TopBar`, présente sur tous les écrans |
| Stepper : Choix, Piste, Identité, Dossier, Envoi | position 0 à 4 | `Stepper` |
| `?sid=` dans l'adresse | retrouver sa session après F5 (12 h, en mémoire) | cookie opaque `fp_sid` (HttpOnly, SameSite=Strict) |
| `get_delivery()` | e-mails n8n / SMTP, et serveur de rappel | `services.runtime.get_delivery()` |

### Accueil (`app.py`)
| Widget / clé | Action |
|---|---|
| carte `card_resume`, bouton `resume` (si `goal_route`) | reprendre : dossier si l'identité est vérifiée, sinon identité |
| `go_programme`, `go_goal` | les deux chemins |

### Programme (`pages/1_Programme.py`) : étape I
| Widget / clé | Action |
|---|---|
| liste `prog_pick` (tous les programmes) | choisir ; par défaut celui de `goal_route` |
| fiche `card_prog` | résumé, conditions, pièces généralement demandées |
| formulaire `pfprog_<champ>` (int, float, enum, bool, multi) | seulement les champs que les règles exigent ; un champ posé reste affiché (`prog_asked`) |
| progression | réponses / questions |
| verdict et fiche détaillée | `elig.evaluate` |
| `prog_home`, `prog_to_goal` (non éligible), `prog_continue` | `prog_continue` écrit `goal_route` et `goal_profile` |

### Objectif (`pages/3_Goal.py`) : étapes I et II, FR / EN
| Écran (`w.stage`) | Widgets | Action |
|---|---|---|
| `goal` | 8 cartes `goal_<k>` | objectif |
| `status` | `st_<k>` | statut juridique |
| `numbers` | coût, apport, âge et CA (si l'entreprise existe), emplois (objectif embauche) | montants exacts, 5 contrôles |
| `priority` | `crit_<k>` | critère de tri |
| `ask` | question suivante selon le type, « Je ne sais pas », `skip_all` | au plus 8 questions ; compteurs possibles / écartés |
| `result` | tri `res_crit`, piste `res_pick`, onglets Pourquoi / Documents / E-mail / Étape suivante | classement, brouillon, téléchargement .txt, envoi n8n (`mail_to`, `mail_ok`, `mail_send`, `mail_refresh`), `to_assistant` |
| tous | Retour (`hist`), Recommencer, langue | |

### Identité (`pages/4_Identite.py`) : étape III
| Bloc | Widgets | Action |
|---|---|---|
| Réglages avancés | moteur OCR, moteur facial, photos déjà recadrées | options de lecture |
| Consentement | `consent_box`, « Supprimer mes données maintenant » | `Vault.record_consent`, `withdraw`, nouvelle session d'images |
| Caméra en direct | indice, capturer recto / verso, effacer | caméra de l'ordinateur avec cadre (`SideCapturer`), 90 s |
| Téléverser | recto, verso (jpg, png, webp) | |
| Téléphone | adresse (si plusieurs réseaux), QR code, photos reçues, sans selfie, code de test `/ping`, commande pare-feu | `Handoff`, relevé toutes les 2 s |
| Lire la carte | | détection, OCR, contrôle croisé MRZ |
| Correction | 12 champs avec source, confiance, alerte sous 80 % ; un champ non lu : reprendre la photo ou le saisir, avec confirmation | `confirmed` |
| Visage | selfie : caméra, fichier ou téléphone | `face` |
| Présence | 2 poses au hasard, « Nouvelles poses au hasard » | `liveness` |
| Résultat | verdict, JSON, Enregistrer, Continuer | `data/applications/*.json` sur demande |

### Dossier (`pages/2_Assistant.py`, `stage_asst = dossier`) : étape IV
| Bloc | Widgets | Action |
|---|---|---|
| En-tête | alerte et `to_identity` si non vérifié | verrou d'identité |
| `sel_programs` | programmes retenus | la piste, les confirmations de l'aide et les choix s'additionnent ; un retrait est respecté |
| Compléter mon profil | `pf<ver>_<champ>` | `Assistant.set_profile` |
| Par programme | documents `docs_<pid>`, mode `mode_<pid>` | |
| Business plan | `up_<pid>`, `read_<pid>` (docx, pdf, txt, md) | `Dossier.load_upload` |
| Fiche | `fi_<pid>_<champ>`, `sugg_<pid>` | toutes les informations manquantes en une fois ; propositions du modèle, jamais enregistrées seules |
| CV | profil, expériences, formation, compétences, langues, outils, réalisations, `cvprof_<pid>` | `cvmod` |
| Équilibre | `bal_<pid>_<clé>` | deux corrections exactes |
| Pièces | `pup_<pid>_<pièce>`, `prm_…`, progression ; spécimens si `FUNDPILOT_DEMO=1` | jamais bloquantes |
| Construction | `build_<pid>`, `build_gaps_<pid>` | `dag.build_all` avec progression, puis rapport et téléchargements |
| `back_to_id`, `to_send` | | |

### Envoi (`stage_asst = send`) : étape V
| Bloc | Widgets | Action |
|---|---|---|
| Préparation | `purl_`, `pto_`, `pa_<pid>_<clé>`, `pc_<pid>` | tout est demandé **avant** le départ (`submitter.needs`) |
| Exécution | étapes (outil, libellé, source ; jamais la valeur), contrôle « robot », `ok_` / `no_` | `submitter.job`, relevé toutes les 1,5 s |
| Manque | `miss_<pid>` | compléter et relancer ; rien n'a été envoyé |
| Résultat | récépissé, e-mail de confirmation, journal d'erreur, `close_` | `submitter.history`, `delivery.receipt` |
| Historique, e-mails | | |

### Panneaux d'aide (dossier et envoi)
Poser une question (réponses sourcées), Comparer tous les programmes, et le bouton « Recommencer à zéro » (avec confirmation). L'état du modèle et de la recherche n'est affiché que dans Streamlit.

### Clés de session
| Clés | Durée dans l'API |
|---|---|
| `confirmed`, `face`, `liveness`, `dossiers`, `dossier_out`, `goal_route`, `goal_profile`, `sel_programs`, `stage_asst`, `_goal_sig`, `_route_sig`, `_seen_chat`, `prog_pick`, `prog_answers`, `prog_asked` (= `ui.persist.KEYS`) | 12 h, mémoire |
| `w`, `lang`, `mail_rid`, `pieces`, `dossier_chosen`, `dossier_sugg`, `cv_prop`, `portal_ans`, `portal_consent`, `sub_ctx`, `sub_job`, `sub_notify`, `sub_mail` | 12 h, mémoire |
| `uploads`, `live`, `phone`, `cards`, `reports`, `ocr` (images et lecture brute) | au plus la durée du coffre (30 min), effacées aussi quand on passe au dossier |

## 2. API

Même origine, `127.0.0.1` uniquement. Cookie `fp_sid` opaque. Toute écriture exige l'en-tête `X-FundPilot: 1`.
Corps de requête : 25 Mo au plus (comme `maxUploadSize`) ; une pièce : 10 Mo. Une erreur prévue renvoie `4xx {"error": "texte français"}`.
Chaque écriture renvoie la vue à jour de l'écran : React n'a aucune règle métier.

| Méthode et chemin | Rôle |
|---|---|
| `GET /api/session` · `POST /api/session/open` · `POST /api/session/reset` | état général · page (re)chargée : oublier ce qui est sensible · recommencer à zéro |
| `GET, POST /api/programme` · `POST /api/programme/continue` | choix et réponses (`pick`, `values`), verdict |
| `GET, POST /api/goal` | vue de l'écran courant · une `action` (`choose`, `status`, `numbers`, `criterion`, `answer`, `results`, `back`, `restart`, `lang`, `sort`, `pick`, `mail`, `refresh`, `continue`) |
| `GET /api/identity` · `POST /api/identity/{action}` | vue · `consent`, `forget`, `settings`, `live`, `clear`, `phone`, `phone-take`, `read`, `confirm`, `poses`, `save`, `continue` |
| `DELETE /api/identity/live` · `GET /api/identity/live/frame` | arrêter la caméra de l'ordinateur · dernier aperçu (204 s'il n'y en a pas) |
| `POST /api/identity/photo/{front ou back}` · `GET /api/identity/image/{card ou live}/{face}` | photos de la carte |
| `POST /api/identity/face/check` · `POST /api/identity/pose/{i}` | selfie (sans fichier : celui du téléphone) · poses |
| `GET /api/dossier` · `POST /api/dossier/programmes`, `/profile` | vue, programmes, profil |
| `POST /api/dossier/{pid}/` + `documents`, `plan`, `fiche`, `suggest`, `cv`, `cv-profile`, `balance`, `specimens`, `build` | contenu et construction (tâche de fond, progression dans la vue) |
| `POST, DELETE /api/dossier/{pid}/pieces/{id}` | pièces |
| `GET /api/dossier/{pid}/files/{nom}` | téléchargement |
| `POST /api/revue/demarrer` · `GET /api/revue/{id}/evenements?apres=n` | revue du dossier : départ (`programme`, `mode`) · messages après le n-ième, relevés toutes les 700 ms |
| `POST /api/revue/{id}/arreter` · `POST /api/revue/{id}/accepter` | arrêt, sans attendre l'action en cours · décision (`choix` : `accepter`, `garder`, `modifier` avec `textes`) |
| `GET /api/portal` · `GET /api/portal/{pid}` | envoi ; React relève le second toutes les 1,5 s pendant une exécution, comme Streamlit |
| `POST /api/portal/{pid}/` + `launch`, `approve`, `complete`, `close` | départ, accord, compléter et relancer, fermer |
| `GET /api/tracker` · `GET /api/tracker/export` | suivi des demandes · export JSON |
| `POST /api/tracker/{pid}/` + `sent`, `receipt`, `answer`, `note` | envoi fait hors de l'application, récépissé, réponse de l'organisme, note |
| `DELETE /api/tracker/{pid}` · `DELETE /api/tracker` | supprimer une demande · tout supprimer |
| `GET /api/snippets` · `GET /api/snippets/export` · `POST /api/snippets/{sorte}` | textes réutilisables · export · enregistrer (`text`, `confirm` après un avertissement) |
| `DELETE /api/snippets/{sorte}` · `DELETE /api/snippets` | supprimer un texte · tout supprimer |
| `GET /api/help` · `POST /api/help/ask` · `GET /api/help/compare` | panneaux d'aide |

Les QR codes du téléphone sont dans la vue (`data:`), sans adresse à part.

## 3. Écarts assumés
- Le fragment Streamlit relevait l'agent toutes les 1,5 s : l'API garde ce relevé court plutôt que des Server-Sent Events (plus simple, même rythme).
- Les réponses de l'assistant « Objectif » survivent maintenant à F5. Les pièces, les photos, les réponses au portail et l'accord donné à l'agent n'y survivent pas : `POST /api/session/open`, appelé à chaque chargement de la page avant tout affichage, les efface. Un agent qui attend votre approbation est arrêté ; un envoi déjà approuvé se termine.
- Rien de sensible n'est écrit sur disque : l'agent reçoit son travail et rend compte par les tuyaux de son processus, les photos du téléphone et le pack d'e-mail restent en mémoire, la carte est lue sans fichier temporaire. Exception choisie : `FUNDPILOT_STORE=s3` envoie les photos chez AWS.
- « Recommencer à zéro » efface toute la session (images, pièces et exécutions comprises).
- L'indice de caméra n'accepte que des chiffres (Streamlit acceptait aussi une adresse de flux).
- L'étape Choix (`/programme`, `/objectif`) a deux onglets sur le même catalogue. Le besoin et la durée ne font que trier : les tables d'affichage de `web/src/choix.ts` recopient celles de `kb/financement.py`, et `web/tests/test_choix.py` échoue si elles s'écartent. La piste d'un programme choisi est à `/programme/piste`.
- Le test de présence montre une pose à la fois (`web/src/Anneau.tsx`, géométrie dans `web/src/visage.ts`). La pose suivante vient quand le serveur accepte la photo ; le dessin ne mesure rien. La page du téléphone, qui n'envoie que recto, verso et selfie, montre le même anneau de face.

## 4. Défauts antérieurs non corrigés
- **Formulaire « il manque » de `pages/2_Assistant.py`** : deux lignes à corriger (`SPF` au lieu de `SF`, et `dpieces.check` lu avec deux valeurs au lieu de trois) ; il échoue si une pièce manque. La version React fonctionne.
