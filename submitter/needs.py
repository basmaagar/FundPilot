"""What the portal asks that the dossier cannot know, asked ONCE before the run (never in the middle of it).

A few portal fields have no home in the dossier: the partner bank, the filing office, the type of support, the country of residence,
a salary... The agent used to stop and ask for each one while the browser waited. Now `missing()` lists them before the launch,
the person answers them all in one form, and `apply()` turns the answers into facts the agent cites like any other.

`CATALOGUE` is the demo portal's own list (portal/fields.js; a test keeps the two in step). A portal the catalogue does not know is
handled by the run itself: a required field it cannot ground is reported (Toolbox.missing) and the run stops before the final
submit button, so the person can complete it and start again."""
import re

from .facts import date_forms, digits, plain
from .secrets_interdits import REFUS, libelle_secret

BANKS = ["Banque Atlas Démo", "Banque du Souss Démo", "Caisse du Rif Démo", "Crédit Maghreb Démo"]
CITIES = ["Casablanca", "Rabat", "Salé", "Kénitra", "Marrakech", "Fès", "Meknès", "Tanger", "Tétouan", "Agadir", "Oujda"]
STRUCTURES = {
    "indh_entrepreneurship": ["Commune de Salé Démo", "Province de Kénitra Démo", "Préfecture de Rabat Démo", "Province d'Agadir Démo"],
    "tech_start": ["Incubateur Atlas Démo", "Pôle Innovation du Souss Démo", "Technopark Rif Démo"],
    "charte_tpme": ["Centre régional d'investissement Rabat Démo", "Centre régional d'investissement Casablanca Démo", "Centre régional d'investissement Souss Démo"],
    "tech_boost": ["Opérateur Innov Démo", "Fonds Tech Atlas Démo"],
    "tahfiz_anapec": ["Agence locale de l'emploi Rabat Démo", "Agence locale de l'emploi Salé Démo", "Agence locale de l'emploi Casablanca Démo"],
}


def _int_in(lo, hi):
    return lambda s: bool(re.fullmatch(r"\d+", s.strip())) and lo <= int(s) <= hi


def _min_int(lo):
    return lambda s: bool(re.fullmatch(r"\d+", s.strip())) and int(s) >= lo


def _max_int(hi):
    return lambda s: bool(re.fullmatch(r"\d+", s.strip())) and 0 < int(s) <= hi


# fact key -> question. `use`: a dossier fact that already answers it (when it is valid, nothing is asked).
CATALOGUE = {
    "entreprise.statut_juridique": {"label": "Statut juridique", "question": "Quel est le statut juridique de l'entreprise ?", "kind": "choice", "blank": True,
                                    "options": ["Auto-entrepreneur", "Personne physique (entreprise individuelle)", "SARL ou SARL AU immatriculée", "Société en cours de création"],
                                    "hint": "Choisissez le statut de l'entreprise."},
    "portail.banque": {"label": "Banque partenaire", "question": "Quelle banque partenaire choisissez-vous ?", "kind": "choice", "options": BANKS},
    "portail.structure": {"label": "Structure de dépôt", "question": "Auprès de quelle structure déposez-vous le dossier ?", "kind": "choice"},
    "portail.mre_pays": {"label": "Pays de résidence", "question": "Dans quel pays résidez-vous à l'étranger ?", "kind": "choice",
                         "options": ["France", "Espagne", "Italie", "Belgique", "Pays-Bas", "Allemagne"]},
    "portail.mre_carte": {"label": "Carte consulaire", "question": "Numéro de votre carte consulaire (8 à 12 chiffres)", "kind": "text",
                          "check": lambda s: bool(re.fullmatch(r"\d{8,12}", s.strip())), "hint": "Chiffres uniquement, 8 à 12 chiffres.", "sensitive": True},
    "portail.type_pact": {"label": "Type d'accompagnement", "question": "Quel volet d'accompagnement demandez-vous ?", "kind": "choice",
                          "options": ["Scale Up", "Qualité", "Performance", "Transformation digitale"]},
    "portail.ratio_dette": {"label": "Ratio d'endettement", "question": "Ratio d'endettement (dette nette / résultat d'exploitation)", "kind": "text",
                            "check": lambda s: bool(re.fullmatch(r"\d(\.\d{1,2})?", s.strip())) and float(s) <= 5, "hint": "Nombre avec un point décimal, au plus 5 (par exemple 2.8)."},
    "portail.credit_bancaire_mad": {"label": "Crédit bancaire associé", "question": "Montant du crédit bancaire associé, en MAD", "kind": "text",
                                    "check": _max_int(300000), "hint": "Chiffres uniquement, 300000 au plus."},
    "portail.type_vert": {"label": "Nature du projet vert", "question": "Quelle est la nature du projet vert ?", "kind": "choice",
                          "options": ["Énergie solaire", "Efficacité énergétique", "Traitement des déchets", "Gestion de l'eau"]},
    "portail.nature_invest": {"label": "Nature de l'investissement", "question": "Sur quoi porte l'investissement ?", "kind": "choice",
                              "options": ["Investissement matériel", "Investissement immatériel", "Investissement matériel et immatériel"]},
    "portail.nb_recrutements": {"label": "Recrutements prévus", "question": "Combien de personnes allez-vous recruter ? (1 à 10)", "kind": "text",
                                "check": _int_in(1, 10), "use": "projet.emplois_a_creer", "hint": "Nombre entier de 1 à 10."},
    "portail.salaire_brut_mad": {"label": "Salaire brut mensuel", "question": "Salaire mensuel brut proposé, en MAD (3000 au moins)", "kind": "text",
                                 "check": _min_int(3000), "hint": "Chiffres uniquement, au moins 3000."},
    "portail.type_contrat": {"label": "Type de contrat", "question": "Quel type de contrat ?", "kind": "choice", "options": ["Contrat à durée indéterminée", "Contrat à durée déterminée"]},
    # according to the legal form
    "portail.tribunal_rc": {"label": "Tribunal du registre de commerce", "question": "Ville du tribunal d'immatriculation de la société", "kind": "choice", "options": CITIES},
    "portail.date_creation": {"label": "Date de création de la société", "question": "Date d'immatriculation de la société (JJ/MM/AAAA)", "kind": "text",
                              "check": lambda s: bool(re.fullmatch(r"\d{2}/\d{2}/\d{4}", s.strip())) and date_forms(s.strip()) is not None, "hint": "Format JJ/MM/AAAA."},
    "portail.numero_ae": {"label": "Carte d'auto-entrepreneur", "question": "Numéro de votre carte d'auto-entrepreneur", "kind": "text", "check": lambda s: len(s.strip()) >= 4},
    "entreprise.effectif": {"label": "Effectif actuel", "question": "Nombre de salariés actuellement (0 si aucun)", "kind": "text", "check": _int_in(0, 250), "hint": "Nombre entier."},
    "entreprise.ice": {"label": "ICE", "question": "ICE de l'entreprise (15 chiffres)", "kind": "text", "check": lambda s: bool(re.fullmatch(r"\d{15}", s.strip())), "hint": "15 chiffres."},
    "entreprise.rc": {"label": "Registre de commerce", "question": "Numéro du registre de commerce (chiffres)", "kind": "text", "check": lambda s: bool(re.fullmatch(r"\d{3,12}", s.strip()))},
    "contact.telephone": {"label": "Téléphone", "question": "Votre téléphone mobile (10 chiffres)", "kind": "text", "check": lambda s: len(digits(s)) == 10},
    "contact.email": {"label": "E-mail", "question": "Votre adresse e-mail", "kind": "text", "check": lambda s: bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", s.strip()))},
}

# which of them each programme's portal form asks for (portal/fields.js: `extra` and `fields`)
PROGRAM_KEYS = {
    "intelaka": ["portail.banque"], "damane_express": ["portail.banque"], "ilayki_invest": ["portail.banque"],
    "indh_entrepreneurship": ["portail.structure"], "tech_start": ["portail.structure"], "charte_tpme": ["portail.structure"], "tech_boost": ["portail.structure"],
    "mdm_invest": ["portail.mre_pays", "portail.mre_carte"], "pact_maroc_pme": ["portail.type_pact"],
    "tahfiz_anapec": ["portail.structure", "portail.nb_recrutements", "portail.salaire_brut_mad", "portail.type_contrat"],
    "capaccess": ["portail.banque", "portail.ratio_dette"], "start_tpe": ["portail.banque", "portail.credit_bancaire_mad"],
    "green_invest": ["portail.banque", "portail.type_vert"],
    "istitmar_tpe": ["portail.nature_invest"], "istitmar_pme": ["portail.nature_invest"],
}
LEGAL_KEYS = {"sarl": ["entreprise.rc", "entreprise.ice", "portail.tribunal_rc", "portail.date_creation"], "ae": ["portail.numero_ae"], "pp": ["entreprise.ice"]}

STATUS = "entreprise.statut_juridique"
KNOWN_STATUS = ("auto_entrepreneur", "personne_physique", "sarl", "sa")          # the profile's codes the agent can match to a portal status by itself
STATUS_KEYS = dict(zip(CATALOGUE[STATUS]["options"], ("ae", "pp", "sarl", None)))


def keys_for(program, profile=None, answers=None):
    """`answers`: what the person already chose; the status decides which registration numbers the portal wants."""
    legal, age = (profile or {}).get("legal_status"), (profile or {}).get("company_age_years")
    ks = list(PROGRAM_KEYS.get(program, []))
    if legal not in KNOWN_STATUS:
        ks = [STATUS] + ks + LEGAL_KEYS.get(STATUS_KEYS.get((answers or {}).get(STATUS)), [])
    elif legal == "sarl" and (age not in (0, "0", None)):
        ks += LEGAL_KEYS["sarl"]
    elif legal == "auto_entrepreneur":
        ks += LEGAL_KEYS["ae"]
    elif legal == "personne_physique":
        ks += LEGAL_KEYS["pp"]
    ks += ["contact.telephone", "contact.email", "entreprise.effectif"]
    return list(dict.fromkeys(ks))


def _valid(spec, value):
    chk = spec.get("check")
    return value is not None and str(value).strip() != "" and (chk(str(value)) if chk else True)


def missing(program, facts, profile=None, answers=None):
    """-> [{key, label, question, kind, options, hint}] : what to ask before the run (nothing when the dossier already knows it).
    With `answers`, also what the chosen legal status adds."""
    out = []
    for k in keys_for(program, profile, answers):
        spec = CATALOGUE[k]
        have = None if k == STATUS else facts.get(k)        # asked only when the profile's own code says nothing to the portal
        if not _valid(spec, have) and spec.get("use") and _valid(spec, facts.get(spec["use"])):
            continue
        if _valid(spec, have):
            continue
        opts = spec.get("options") or (STRUCTURES.get(program) if k == "portail.structure" else None)
        out.append({"key": k, "label": spec["label"], "question": spec["question"], "kind": spec["kind"], "options": list(opts or []),
                    "hint": spec.get("hint", ""), "blank": bool(spec.get("blank")), "sensitive": bool(spec.get("sensitive"))})
    return out


def validate(key, value):
    """-> error text or ''."""
    if str(key).startswith("extra:") and libelle_secret(key[6:]):
        return REFUS
    spec = CATALOGUE.get(key)
    if spec is None:
        return ""
    if not _valid(spec, value):
        return spec.get("hint") or "Valeur invalide."
    if spec["kind"] == "choice" and spec.get("options") and str(value) not in spec["options"]:
        return "Choisissez une option de la liste."
    return ""


def apply(facts, answers, consent=False):
    """Put the answers in the facts (each is its own fact, so every fill can cite it). `consent`: the person agreed that the agent ticks the declarations."""
    n = 0
    for k, v in (answers or {}).items():
        if v is None or str(v).strip() == "":
            continue
        if k.startswith("extra:") and libelle_secret(k[6:]):
            continue                                     # a password never becomes a fact, wherever it comes from
        if k.startswith("extra:"):                       # a field of a portal the catalogue does not know: the fact carries the field's own words
            n += 1
            facts.add(f"portail.extra_{n}", f"Réponse de l'utilisateur à « {k[6:]} »", str(v).strip())
            continue
        spec = CATALOGUE.get(k)
        if spec is None:
            continue
        # the status answers a field that portals name in three ways: the agent finds it by these words
        facts.add(k, "Statut juridique, forme juridique, statut de l'entreprise" if k == STATUS else spec["question"], str(v).strip())
    facts.consent = bool(consent)
    return facts


def option_for(value, options):
    """The option whose text is the value, or contains it, or is contained in it (accents and case ignored). None when unsure."""
    v = plain(value)
    for o in options:
        if plain(o) == v:
            return o
    near = [o for o in options if v and (v in plain(o) or plain(o) in v)]
    return near[0] if len(near) == 1 else None


def key_for_label(label, program=None):
    """The catalogue key of a portal label reported as missing (so the answer is stored under it), or 'extra:<label>'."""
    L = plain(label)
    pairs = [(r"^statut juridique$|^forme juridique$|statut de l entreprise", STATUS), (r"^banque", "portail.banque"), (r"structure de depot|organisme destinataire|guichet", "portail.structure"), (r"pays de residence", "portail.mre_pays"),
             (r"carte consulaire", "portail.mre_carte"), (r"accompagnement|volet demande", "portail.type_pact"), (r"ratio", "portail.ratio_dette"),
             (r"credit bancaire", "portail.credit_bancaire_mad"), (r"nature du projet vert", "portail.type_vert"), (r"nature de l investissement|investissement concerne", "portail.nature_invest"), (r"recrutements|salaries a recruter", "portail.nb_recrutements"),
             (r"salaire", "portail.salaire_brut_mad"), (r"type de contrat|nature du contrat", "portail.type_contrat"), (r"tribunal", "portail.tribunal_rc"),
             (r"date de creation|immatriculation", "portail.date_creation"), (r"auto entrepreneur", "portail.numero_ae"), (r"effectif", "entreprise.effectif"),
             (r"^ice|numero ice", "entreprise.ice"), (r"registre de commerce|n rc", "entreprise.rc"), (r"telephone|gsm", "contact.telephone"), (r"mail|courriel", "contact.email")]
    return next((k for rx, k in pairs if re.search(rx, L)), "extra:" + label)
