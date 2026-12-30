# FundPilot

Assistant de financement pour les entreprises au Maroc : il **trouve le programme adapté**, **vérifie l'éligibilité** avec des règles sourcées, **vérifie l'identité** (CIN et visage, en local), **rédige le dossier en français** (documents Word) et le **dépose** sur un portail de démonstration, avec suivi par e-mail.

> Les indications d'éligibilité viennent d'un vérificateur de règles et d'une base de programmes aux sources datées. Elles ne constituent pas une décision officielle.

## Le parcours

| | Étape | Page |
|---|---|---|
| I | **Choix** : un programme connu, ou un objectif à financer | `app.py` (accueil), `pages/1_Programme.py`, `pages/3_Goal.py` |
| II | **Piste** : éligibilité, raisons et sources, ou classement des pistes | idem |
| III | **Identité** : CIN, comparaison du visage, test de présence | `pages/4_Identite.py` |
| IV | **Dossier** : questions manquantes et documents Word | `pages/2_Assistant.py` |
| V | **Envoi** : dépôt sur le portail et suivi | `pages/2_Assistant.py` |

## Principes

- **Le modèle de langage ne décide jamais** de l'éligibilité, ne calcule aucun chiffre et ne voit jamais les images d'identité : la carte est lue par un OCR local, et un champ non lu se reprend en photo ou se saisit à la main, avec confirmation.
- **Chaque appel à un modèle a un repli déterministe** : sans clé d'API, tout fonctionne.
- **Un texte du modèle est contrôlé avant d'entrer dans un dossier** (`dossier/controles.py`) : ni CIN, ni téléphone, ni e-mail étranger au dossier, aucun nombre qui ne soit calculé ou écrit par vous, aucune promesse d'obtention. Refusé, il est remplacé par le texte standard et le refus est noté dans `audit/`, sans la valeur.
- **Vous relisez exactement ce qui part** : avant l'envoi, l'écran liste chaque champ et chaque pièce relevés dans le portail lui-même (`submitter/releve.py`), valeurs masquées tant que vous ne les affichez pas. Votre accord ne vaut que pour cette liste : si elle change, il est redemandé.
- **Les photos d'identité ne durent que le temps de la vérification** : supprimées dès qu'elle réussit, au rechargement de la page, à la fermeture, et au plus tard après `FUNDPILOT_RETENTION_MIN` (30 min) si elle échoue. L'application ne les écrit jamais sur le disque. Les outils en ligne de commande, eux, écrivent dans `data/` (`raw`, `warped`, `live`, `selfies`, `debug`, `ocr_debug`, `layout_debug`...) : videz ces dossiers vous-même.
- **« Arrêter » reste affiché pendant tout le dépôt**, sur tous les écrans : l'agent et son navigateur sont fermés aussitôt, l'arrêt est noté dans `audit/`, vos réponses et vos pièces sont gardées pour relancer.
- **Ce qui reste sur votre machine, et ce qui en sort.** Les images d'identité, les pièces justificatives et les réponses au portail restent dans la mémoire du serveur, jamais sur disque ni dans le navigateur ; recharger la page les efface. Pour que les photos de CIN ne quittent jamais votre machine, ne mettez pas `FUNDPILOT_STORE=s3` dans `.env` : ce réglage facultatif les envoie chez AWS. Les traces masquent les valeurs des champs. Sortent de la machine : les textes que vous écrivez (projet, parcours, questions, business plan importé), envoyés à Google Gemini **si une clé est configurée** ; le formulaire et les pièces, envoyés au portail après votre accord ; les e-mails que vous demandez, par n8n ou SMTP. Sans clé, sans dépôt et sans e-mail, rien ne sort.
- **« Enregistrer », à l'étape Identité, écrit un fichier** dans `data/applications/` : le résultat et les données que vous avez confirmées (nom, numéro de CIN...), en clair, sans photo. Rien n'y est écrit sans ce bouton ; effacez ces fichiers vous-même.
- **Deux petits fichiers restent d'une session à l'autre**, dans `data/` : `suivi.json` (où en est chaque demande : statut, dates, numéro de récépissé, note ; toute donnée d'identité reconnue est refusée) et `textes.json` (les textes que vous choisissez d'enregistrer pour les réutiliser). Les deux s'exportent et s'effacent depuis l'interface React.
- **Outils gratuits uniquement.** Docker sert uniquement à n8n.

## Où intervient l'IA

Aucune de ces briques ne décide de l'éligibilité (`kb/eligibility.py`), ne calcule un montant (`dossier/finance.py`) ni n'envoie quoi que ce soit : c'est du code, ou votre clic. Gemini ne sert que si une clé est configurée.

| Brique | Modèle | Tâche | Mesure | Repli |
|---|---|---|---|---|
| Lecture de la CIN (`identity/ocr_extract.py`) | OCR local (Tesseract par défaut) | lire chaque champ de la carte | `python -m tools.bench_ocr`, sur vos propres cartes | reprendre la photo, ou saisir à la main et confirmer |
| Visage et poses (`identity/face_match.py`, `pose_challenge.py`) | YuNet et SFace, en local (OpenCV) | comparer le selfie au portrait, vérifier la pose | `python -m identity.face_match`, sur vos propres photos | nouvelle photo ; sans identité vérifiée, pas de dossier |
| Recherche dans les fiches (`rag/search.py`) | embeddings Gemini, ou multilingual-e5-small en local | trouver le passage de la fiche qui répond | `python -m rag.eval` ; mots-clés seuls, 59 questions : rappel à 5 de 0,88, MRR de 0,68 | mots-clés seuls (BM25) |
| Réponses de l'aide (`rag/answer.py`) | Gemini | répondre avec les seuls passages trouvés, chacun cité | contrôle des sources et des nombres à chaque réponse | les passages eux-mêmes |
| Assistant (`agents/graph.py`) | Gemini | comprendre une réponse libre, présenter un classement déjà calculé | tests ; pas de mesure chiffrée | règles de lecture et phrases du code |
| Rédaction du dossier (`dossier/agent.py`, `formal.py`, `cv.py`) | Gemini | reprendre un business plan, reformuler vos réponses | contrôles de `dossier/controles.py`, refus notés dans `audit/` | textes types, tirés de vos réponses |
| Revue du dossier (`revue/`) | Gemini | Rédacteur : réviser ; Banquier : critiquer d'après la fiche. Le Vérificateur et la note sur 10 sont du code | [docs/mesures/revue.md](docs/mesures/revue.md) | « Banquier automatique » et phrases du code |
| Agent de dépôt (`submitter/policy.py`) | Gemini | choisir la prochaine action du formulaire ; il ne voit ni ne donne aucune valeur | `python -m submitter.evaluate` | règles par libellé |

### La revue du dossier

À l'étape IV, sous les documents construits, trois agents relisent le business plan, les prévisions financières et le CV, en trois tours au plus : le Rédacteur propose, le Banquier critique d'après la fiche, le Vérificateur compare chaque nombre, nom et date aux calculs et à vos réponses, et rejette ce qu'il ne retrouve pas. Rien n'est remplacé sans votre clic, et « Arrêter » laisse les documents intacts. Si vous reconstruisez le dossier ensuite, il repart de vos réponses.

Les lectures (profil réduit, calculs, fiche, pièces) sont faites par le code, dans un ordre fixe, puis données au modèle ; le modèle ne peut demander que deux actions, `signaler` et `ecrire_section`. Il ne reçoit ni nom, ni CIN, ni date de naissance, ni adresse, ni téléphone, ni e-mail : ils sont remplacés par des étiquettes, et une demande où l'un d'eux resterait lisible ne part pas. Si un passage du dossier ressemble à une consigne, la revue se fait sans modèle.

`FUNDPILOT_REVUE_MODE` choisit le mode de départ : `modele` ou `automatique` (sans aucun appel). Sans ce réglage : `modele` avec une clé, `automatique` sans clé. L'écran a aussi un bouton de bascule. Plafonds : 15 s par appel, une relance, 60 s de modèle par revue ; au-delà, la revue continue sans modèle et le dit.

```powershell
python -m revue.evaluate --dossiers 12 --mode automatique            # aucun appel, reproductible
python -m revue.evaluate --mode modele --limite 5 --reel             # appelle vraiment Gemini, sur des dossiers fictifs
```

## Installation (Windows)

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m playwright install chromium      # seulement pour l'agent de dépôt
copy .env.example .env                     # puis remplissez ce dont vous avez besoin (tout est facultatif)
streamlit run app.py
```

Lecture de la CIN : `rapidocr_onnxruntime` fonctionne sans autre installation ; Tesseract est un moteur de plus (installateur Windows).

## Interface React

La même application, avec une interface React servie par une petite API locale (FastAPI, `127.0.0.1` seulement). Une seule fois, avec Node 20.19 ou plus récent :

```powershell
npm --prefix web install
```

Utilisation (construit l'interface, puis sert tout sur http://127.0.0.1:8000) :

```powershell
npm --prefix web run build; .venv\Scripts\python.exe -m api
```

Développement (l'API dans une seconde fenêtre, l'interface avec rechargement à chaud sur http://127.0.0.1:5173) :

```powershell
$env:FUNDPILOT_UI_ORIGIN="http://127.0.0.1:5173"; Start-Process .venv\Scripts\python.exe "-m","api"; npm --prefix web run dev
```

Le port de l'API se change avec `FUNDPILOT_API_PORT` (en développement, le relais de Vite attend 8000). Les clés restent dans `.env`, côté serveur. Les sessions vivent en mémoire : arrêter l'API efface tout.

L'API n'écoute que 127.0.0.1. Elle refuse tout autre en-tête `Host`, toute autre origine que l'interface (`FUNDPILOT_UI_ORIGIN` n'autorise que Vite, en développement), n'accorde aucun partage CORS, et exige un jeton aléatoire par session pour écrire et pour suivre l'agent ou la caméra. Seule la page du téléphone écoute le réseau local (0.0.0.0, port 8765), et seulement tant qu'un lien est valable : 10 minutes, un seul téléphone, essais limités ; elle cesse d'écouter deux minutes après le dernier lien.
L'interface Streamlit reste disponible en secours : `streamlit run app.py`. Écrans, API, écarts et défauts connus : [docs/REACT_MIGRATION.md](docs/REACT_MIGRATION.md). Captures à 1280 et 390 px, données fictives : [docs/captures/](docs/captures/) (état précédent dans `avant/`).

## Structure du dépôt

```
FundPilot/
├── app.py                 accueil : deux chemins (programme connu, ou objectif)
├── pages/                 pages Streamlit (1_Programme, 2_Assistant, 3_Goal, 4_Identite)
├── identity/              CIN : détection, OCR, visage, poses, capture en direct
├── kb/                    base de connaissances (programmes, sources), éligibilité, assistant à objectif
├── rag/                   recherche hybride (mots-clés + embeddings) avec citations
├── agents/                chat LangGraph, classement, schéma du profil
├── dossier/               génération des documents Word en français
├── revue/                 relecture du dossier par trois agents, note et mesures
├── delivery/              e-mails via n8n (+ repli SMTP), accusés de réception
├── submitter/             agent de dépôt (navigateur, politique de sécurité)
├── audit/                 journal d'audit local (SQLite, ajout seul, sans donnée personnelle)
├── storage/               coffre d'identité (local ou S3), consentement, passage au téléphone
├── services/              actions des écrans en Python pur, communes à Streamlit et à l'API
├── api/                   API locale (FastAPI) et sessions en mémoire
├── web/                   interface React (TypeScript, Vite)
├── ui/                    thème, libellés, vues, services partagés
├── portal/                portail de démonstration (fictif, statique)
├── n8n/                   workflows n8n (voir n8n/README.md)
├── tools/                 outils manuels : bench OCR, calibration, diagnostic
├── static/fonts/          polices servies en local (aucun appel à Google)
├── .streamlit/config.toml thème et options
├── docker-compose.yml     n8n seulement
├── .env.example           variables d'environnement (copier en .env)
└── requirements.txt
```

## Tests

Chaque module a ses tests à côté de son code. Depuis la racine :

```powershell
cd kb; python -m unittest test_eligibility; cd ..      # ce module s'importe depuis son dossier
python -m unittest kb.test_documents kb.test_goal kb.test_goal_page kb.test_profil kb.test_istitmar kb.test_types kb.test_delais
python -m unittest agents.test_agents agents.test_french
python -m unittest dossier.test_dossier dossier.test_drafting dossier.test_pieces dossier.test_cv dossier.test_controles rag.test_rag rag.test_keys
python -m unittest delivery.test_delivery delivery.test_note delivery.test_receipt
python -m unittest storage.test_storage storage.test_lien storage.test_images submitter.test_submitter
python -m unittest submitter.test_secrets submitter.test_injection submitter.test_domaine submitter.test_plafonds audit.test_audit submitter.test_journal submitter.test_controle
python -m unittest tools.test_securite
python -m unittest ui.test_ui ui.test_journey ui.test_flow identity.test_ocr_engines identity.test_sans_reseau
python -m unittest services.test_services services.test_tracker services.test_snippets services.test_preferences services.test_unites api.test_api api.test_barrieres api.test_envois api.test_controle api.test_duree
python -m unittest revue.test_revue revue.test_evaluate api.test_revue      # le modèle y est toujours faux
npm --prefix web run build; npm --prefix web run build:e2e
python -m web.tests.parcours      # parcours complets dans un navigateur sans fenêtre, sans la page d'entrée « Le concept »
python -m unittest web.tests.test_concept web.tests.test_telephone      # page d'entrée et page du téléphone
```

`storage.test_storage` demande `moto[s3]` pour ses tests S3 ; les autres tests n'ont besoin ni de réseau ni de clé.

## Secrets et dépendances

```powershell
winget install Gitleaks.Gitleaks ; pipx install pip-audit                # une fois
powershell -ExecutionPolicy Bypass -File tools\securite.ps1              # ou : sh tools/securite.sh
git config core.hooksPath tools/hooks                                    # facultatif : refuse un commit qui contient un secret
```

Le script cherche des secrets dans tout l'historique (gitleaks), des paquets Python vulnérables (pip-audit) et des paquets npm vulnérables (`npm audit`, jamais `--force`), puis affiche un résumé. **Il liste, il ne corrige rien** : une mise à jour se décide et se teste à la main. Un secret trouvé n'est jamais affiché. Les noms et versions des paquets sont envoyés à PyPI et à npm ; rien d'autre ne sort.

> **À faire à la main : le secret n8n.** Considérez tout secret n8n déjà écrit dans un workflow, un commit ou un message comme connu.
> 1. Changez-le : une nouvelle longue valeur aléatoire dans `FUNDPILOT_N8N_SECRET` (`.env`) et dans les nœuds des deux workflows de n8n ; l'ancien ne doit plus être accepté.
> 2. Nettoyez l'historique de chaque dépôt où il a été écrit, après une copie de sauvegarde : `git filter-repo --replace-text remplacements.txt` (une ligne `ancien-secret==>SUPPRIME`), puis `git push --force` et un nouveau clone partout. Ne commitez pas `remplacements.txt`.
>
> Nettoyer l'historique ne suffit pas : une copie a pu être faite avant. C'est le changement de l'étape 1 qui protège.

## Envoi d'e-mails avec n8n

n8n tourne dans Docker (`docker compose up -d`) et envoie les e-mails après votre accord explicite. Le message envoyé à n8n contient votre adresse e-mail et le texte de l'e-mail ; pour un pack de documents, un lien de téléchargement temporaire vers le fichier, qui contient des données personnelles ; pour un récépissé, le numéro de CIN masqué. Les workflows sont dans `n8n/` : **remplacez `REMPLACEZ_PAR_LE_SECRET_FUNDPILOT` par votre propre secret** (le même que `FUNDPILOT_N8N_SECRET`) avant de les importer. Détails dans `n8n/README.md`.

## Portail de démonstration

`portal/` est un faux guichet statique, publié aussi sur https://basmaagar.github.io/guichet-demo/. Rien n'y est envoyé ni stocké ; il n'imite aucun opérateur réel. La démo hébergée n'utilise que des identités synthétiques.

## Outils manuels (`tools/`)

```powershell
python -m tools.bench_ocr --in data/warped --gt data/ground_truth.json    # comparer les moteurs OCR
python -m tools.calibrate_layout                                          # dessiner les zones de la CIN
python -m tools.doctor                                                    # vérifier S3 et n8n
```

Les modules d'identité se lancent aussi à la main, par exemple `python -m identity.face_match` ou `python -m identity.live_capture --ocr`.

## Limites

- Les programmes sont rédigés à la main : l'information vieillit, chaque fiche porte sa date de vérification.
- Le dépôt automatique ne vise que le portail de démonstration.
- La reconnaissance de la CIN dépend de la qualité de la photo.

## Licences

Polices Cormorant Garamond et Hanken Grotesk (SIL Open Font License), dans `static/fonts/` avec leurs licences.
