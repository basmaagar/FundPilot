"""La note et la liste de contrôle, en code. La même réponse pour le même dossier, avec ou sans modèle.

GRILLE : dix critères par document, vrais ou faux, lus dans le document Word lui-même ou dans les calculs. La note est leur nombre. Un critère sans
objet (pas de crédit, pas de plafond dans la fiche) compte comme rempli. Les remarques qualitatives du Banquier n'entrent pas dans la note.
controle() : la liste du « Banquier automatique », tirée des champs de la fiche (pièces, plafonds, conditions) et des critères non remplis."""
import re

from dossier import cv as cvmod
from dossier import fields as F
from dossier.finance import fmt

from .matiere import DOC_DE, DOCS, mad

BLOQUANT, A_REVOIR, CONSEIL = "bloquant", "a_revoir", "conseil"
SEVERITES = (BLOQUANT, A_REVOIR, CONSEIL)
MOTS = {"marche": 60, "strategie": 35, "risques": 25, "commentaire": 40, "profil": 25}


def compte(texte):
    return len(re.findall(r"[^\W_]+(?:['’-][^\W_]+)*", texte or ""))


def _uni(t):
    return re.sub(r"[ \u00a0\u2009\u202f]+", " ", str(t).replace("’", "'"))


def _ecrit(rendu, mot, *valeurs):
    """Une ligne du document contient ce mot et toutes ces valeurs mises en forme."""
    return any(re.search(mot, ligne, re.I) and all(re.search(r"(?<![\d.,])(?<!\d )" + re.escape(_uni(v)) + r"(?!\d|[.,]\d| \d{3})", ligne) for v in valeurs) for ligne in _uni(rendu).split("\n"))


def _complet(rendu):
    """Les hypothèses et le statut en tête du document ne comptent pas : seulement les trous du texte."""
    return "[À compléter" not in rendu


def _decrit(textes, section):
    return "[À compléter" not in textes[section] and compte(textes[section]) >= MOTS[section]


def _plafond(m):
    c, p = m.fc, m.programme
    lo, hi, cap = p.get("project_size_min_mdh"), p.get("project_size_max_mdh"), m.plafond_credit()
    return not (cap and c["loan"] > cap or lo and c["uses_total"] < lo * 1e6 or hi and c["uses_total"] > hi * 1e6)


def _cv(m):
    return cvmod.get(m.ctx)


# identifiant -> (ce que la grille vérifie, fonction (matière, textes, texte du document) -> bool, le Rédacteur peut-il y remédier)
GRILLE = {
    "business_plan": {
        "apport": ("L'apport personnel est chiffré", lambda m, t, r: m.fc["own"] > 0 and _ecrit(r, "apport", fmt(m.fc["own"])), False),
        "part_apport": ("La part de l'apport dans le besoin est écrite", lambda m, t, r: bool(m.fc["own_share_pct"]) and _ecrit(r, "apport", fmt(m.fc["own_share_pct"], 1) + " %"), True),
        "plafond": ("Le montant respecte les limites de la fiche", lambda m, t, r: _plafond(m), False),
        "mensualite": ("La mensualité du crédit est indiquée", lambda m, t, r: not m.fc["loan"] or _ecrit(r, "mensualité", fmt(m.fc["monthly_payment"])), True),
        "marche": (f"Le marché est décrit en {MOTS['marche']} mots au moins", lambda m, t, r: _decrit(t, "marche"), True),
        "strategie": (f"La stratégie commerciale est décrite en {MOTS['strategie']} mots au moins", lambda m, t, r: _decrit(t, "strategie"), True),
        "risques": (f"Les risques sont décrits en {MOTS['risques']} mots au moins", lambda m, t, r: _decrit(t, "risques"), True),
        "calendrier": ("Le démarrage et les emplois sont datés et comptés",
                       lambda m, t, r: F.has(m.rec, "start_date") and F.has(m.rec, "jobs_to_create") and _ecrit(r, "démarrage", m.rec["start_date"]), False),
        "pieces": ("Les pièces de la fiche sont listées", lambda m, t, r: all(_uni(p["label"]) in _uni(r) for p in m.pieces), True),
        "complet": ("Aucune mention « À compléter »", lambda m, t, r: _complet(r), False)},
    "financial_forecasts": {
        "saisie": ("Toutes les données chiffrées sont saisies", lambda m, t, r: not m.fc["missing"], False),
        "equilibre": ("Les besoins et les ressources s'équilibrent", lambda m, t, r: abs(m.fc["gap"]) <= 1 and m.fc["uses_total"] > 0, False),
        "ressources": ("L'apport et le crédit sont rappelés", lambda m, t, r: m.fc["own"] > 0 and _ecrit(r, "apport", fmt(m.fc["own"])) and (not m.fc["loan"] or _ecrit(r, "crédit", fmt(m.fc["loan"]))), True),
        "conditions": ("La durée et le taux du crédit sont écrits", lambda m, t, r: not m.fc["loan"] or _ecrit(r, "crédit", f"{m.fc['months']} mois", fmt(m.fc["rate_pct"], 2) + " %"), True),
        "mensualite": ("La mensualité du crédit est indiquée", lambda m, t, r: not m.fc["loan"] or _ecrit(r, "mensualité", fmt(m.fc["monthly_payment"])), True),
        "tresorerie": ("La trésorerie reste positive", lambda m, t, r: all(x["cash_end"] >= 0 for x in m.fc["rows"]), False),
        "dette": ("L'activité couvre la dette dès la première année (repère : 1,2)", lambda m, t, r: m.fc["rows"][0]["dscr"] is None or m.fc["rows"][0]["dscr"] >= 1.2, False),
        "seuil": ("Le seuil de rentabilité est comparé au chiffre d'affaires",
                  lambda m, t, r: bool(m.fc["breakeven_revenue_year1"]) and _ecrit(r, "seuil", fmt(m.fc["breakeven_revenue_year1"]), fmt(m.fc["rows"][0]["revenue"])), True),
        "hypotheses": ("Le taux et la croissance viennent de vous, pas d'une valeur par défaut", lambda m, t, r: not {"interest_rate_pct", "revenue_growth_pct"} & set(m.fc["assumed_defaults"]), False),
        "lecture": (f"Les tableaux sont commentés en {MOTS['commentaire']} mots au moins", lambda m, t, r: compte(t["commentaire"]) >= MOTS["commentaire"], True)},
    "cv_promoters": {
        "profil": (f"Le profil compte {MOTS['profil']} mots au moins", lambda m, t, r: compte(t["profil"]) >= MOTS["profil"], True),
        "projet": ("Le profil nomme le projet", lambda m, t, r: F.has(m.rec, "project_title") and _uni(m.rec["project_title"]).lower() in _uni(t["profil"]).lower(), True),
        "experience": ("Une expérience au moins", lambda m, t, r: bool(_cv(m)["experiences"]), False),
        "periodes": ("Chaque expérience a sa période", lambda m, t, r: bool(_cv(m)["experiences"]) and all(e.get("period") for e in _cv(m)["experiences"]), False),
        "missions": ("Les missions sont décrites", lambda m, t, r: any(e.get("missions") for e in _cv(m)["experiences"]), False),
        "formation": ("Une formation au moins", lambda m, t, r: bool(_cv(m)["education"]), False),
        "competences": ("Trois compétences au moins", lambda m, t, r: len(_cv(m)["skills"]) >= 3, False),
        "langues": ("Les langues parlées", lambda m, t, r: bool(_cv(m)["languages"]), False),
        "realisations": ("Une réalisation concrète", lambda m, t, r: bool(_cv(m)["achievements"]), False),
        "contact": ("Un téléphone et un e-mail", lambda m, t, r: F.has(m.rec, "phone") and F.has(m.rec, "email"), False)}}
assert all(len(g) == 10 for g in GRILLE.values())
# où le Rédacteur écrit pour remplir un critère
SECTION = {("business_plan", "part_apport"): "financement", ("business_plan", "mensualite"): "financement", ("business_plan", "marche"): "marche", ("business_plan", "strategie"): "strategie",
           ("business_plan", "risques"): "risques", ("business_plan", "pieces"): "pieces", ("financial_forecasts", "ressources"): "commentaire", ("financial_forecasts", "conditions"): "commentaire",
           ("financial_forecasts", "mensualite"): "commentaire", ("financial_forecasts", "seuil"): "commentaire", ("financial_forecasts", "lecture"): "commentaire", ("cv_promoters", "profil"): "profil",
           ("cv_promoters", "projet"): "profil"}


def noter(m, textes):
    """{document: {critère: rempli}} ; la note d'un document est le nombre de critères remplis, sur 10."""
    return {d: {c: bool(f(m, textes, m.rendu(d, textes))) for c, (_, f, _) in GRILLE[d].items()} for d in m.docs}


def notes(m, textes):
    return {d: sum(g.values()) for d, g in noter(m, textes).items()}


# ------------------------------------------------------------------------------------------------------ remarques
def remarque(document, severite, texte, source=None, critere=None, section=None, origine="code"):
    """Sans source de la base de connaissances, une remarque est un avis : « conseil », jamais plus."""
    assert severite in SEVERITES
    return {"document": document, "severite": severite if source else CONSEIL, "texte": texte, "source": source, "critere": critere, "section": section, "origine": origine}


def controle(m, textes, sources):
    """Le « Banquier automatique ». sources : Sources (outils.py), qui donne la citation de la fiche."""
    out, c, p = [], m.fc, m.programme
    premier, grille = m.docs[0], noter(m, textes)
    manque = lambda d, k: d in grille and not grille[d][k]
    bp = "business_plan"
    # plafonds
    cap, lo, hi = m.plafond_credit(), p.get("project_size_min_mdh"), p.get("project_size_max_mdh")
    if cap and c["loan"] > cap:
        out.append(remarque(premier, BLOQUANT, f"Le crédit demandé ({mad(c['loan'])}) dépasse le maximum indiqué par la fiche ({mad(cap)}).", sources.section("terms"), "plafond"))
    if c["uses_total"] and (lo and c["uses_total"] < lo * 1e6 or hi and c["uses_total"] > hi * 1e6):
        borne = f"au moins {mad(lo * 1e6)}" if lo and c["uses_total"] < lo * 1e6 else f"au plus {mad(hi * 1e6)}"
        out.append(remarque(premier, BLOQUANT, f"Le projet coûte {mad(c['uses_total'])} ; la fiche demande {borne}.", sources.section("eligibility"), "plafond"))
    # conditions : on compare le dossier à la règle publiée ; le verdict d'éligibilité reste celui de l'étape Piste
    incertaines, dites = [], {r["critere"] for r in out}
    for r, texte, etat in m.regles():
        if etat is False:
            champs = {x["field"] for x in _feuilles(r)}
            if "plafond" in dites and champs <= {"project_cost_mdh", "amount_needed_mdh"}:
                continue
            chiffre = f" Le dossier en indique {fmt(c['own_share_pct'], 1)} %." if "own_contribution_pct" in champs and c["own_share_pct"] is not None else ""
            out.append(remarque(premier, BLOQUANT if r["hard"] else A_REVOIR, f"La fiche demande : {texte.rstrip('.')}.{chiffre} À vérifier avec l'organisme.", sources.reference(r["source"]), "condition"))
        elif etat is None:
            incertaines.append((r, texte))
    if incertaines:
        out.append(remarque(premier, A_REVOIR, "Conditions de la fiche que le dossier ne permet pas de confirmer : " + " ; ".join(t.rstrip(".") for _, t in incertaines[:4]) + ".",
                            sources.section("eligibility"), "condition"))
    # apport : bloquant quand la fiche en exige un
    exige = m.apport_exige()
    source = sources.reference(exige["source"]) if exige else None
    if manque(bp, "apport"):
        out.append(remarque(bp, BLOQUANT, "Aucun apport personnel chiffré dans le plan de financement.", source, "apport"))
    elif manque(bp, "part_apport"):
        out.append(remarque(bp, BLOQUANT, "La part de l'apport personnel dans le besoin n'est pas écrite" + (", alors que la fiche fixe un minimum." if exige else "."), source, "part_apport", "financement"))
    # pièces
    if manque(bp, "pieces"):
        out.append(remarque(bp, A_REVOIR, "Le business plan ne dit pas quelles pièces l'accompagnent.", sources.section("documents"), "pieces", "pieces"))
    absentes = [x["label"] for x in m.pieces if x["required"] and not x["provided"]]
    autres = [x["label"] for x in m.pieces if not x["required"] and not x["provided"]]
    if absentes:
        out.append(remarque(premier, A_REVOIR, "Pièces obligatoires à joindre : " + " ; ".join(absentes) + ".", sources.section("documents"), "jointes"))
    if autres:
        out.append(remarque(premier, CONSEIL, f"{len(autres)} pièce(s) habituellement demandée(s) ne sont pas encore jointes : {' ; '.join(autres[:3])}{'...' if len(autres) > 3 else '.'}", sources.section("documents"), "jointes"))
    # le reste de la grille : des avis, sans source
    dits = {"apport", "part_apport", "plafond", "pieces"}
    for d in m.docs:
        for k, rempli in grille[d].items():
            if not rempli and not (d == bp and k in dits):
                out.append(remarque(d, CONSEIL, f"Critère non rempli : {GRILLE[d][k][0][0].lower() + GRILLE[d][k][0][1:]}.", None, k, SECTION.get((d, k))))
    return out


def _feuilles(r):
    from kb.eligibility import leaves
    return leaves(r)


# ------------------------------------------------------------------------------------------------------ le Rédacteur sans modèle
def _phrase_financement(m):
    c = m.fc
    if not c["own"] or not c["uses_total"] or abs(c["gap"]) > 1:
        return ""
    parts = [f"un apport personnel de {mad(c['own'])} ({fmt(c['own_share_pct'], 1)} %)"]
    if c["loan"]:
        parts.append(f"un crédit de {mad(c['loan'])} ({fmt(c['loan_share_pct'], 1)} %)")
    if c["other"]:
        parts.append(f"d'autres financements de {mad(c['other'])}")
    return f"Le besoin total de {mad(c['uses_total'])} est couvert par " + (", ".join(parts[:-1]) + " et " if len(parts) > 1 else "") + parts[-1] + "."


def _phrase_credit(m):
    c = m.fc
    return f"Le crédit de {mad(c['loan'])} est remboursé sur {c['months']} mois au taux annuel de {fmt(c['rate_pct'], 2)} %, soit une mensualité de {mad(c['monthly_payment'])} (simulation)." if c["loan"] and c["months"] else ""


def _phrase_seuil(m):
    c, ca = m.fc, m.fc["rows"][0]["revenue"]
    s = c["breakeven_revenue_year1"]
    if not s or not ca:
        return ""
    return f"Le chiffre d'affaires prévu pour l'année 1 ({mad(ca)}) est {'supérieur' if ca > s else 'inférieur' if ca < s else 'égal'} au seuil de rentabilité ({mad(s)})."


def _phrase_resultat(m):
    r = m.fc["rows"]
    return f"Le résultat net prévu est de {mad(r[0]['net_income'])} pour l'année 1 et de {mad(r[2]['net_income'])} pour l'année 3." if r[0]["revenue"] else ""


CHAMPS = {"marche": ("target_customers", "market_notes", "competitors", "competitive_advantage", "need_problem", "sales_channels"),
          "strategie": ("sales_channels", "marketing_plan", "offer", "target_customers"), "risques": ("risks", "competitors")}


def _completer(m, section, texte):
    """Ajoute au texte des phrases tirées des réponses de la personne qu'il ne contient pas encore, jusqu'au seuil de mots.
    Un « À compléter » reste visible : on ne comble pas un trou avec une autre information."""
    from dossier.formal import _words
    if "[À compléter" in texte:
        return texte
    formels, out = m.ctx.get("formal") or {}, texte
    for k in CHAMPS[section]:
        if compte(out) >= MOTS[section]:
            break
        phrase = (formels.get(k) or "").strip()
        if phrase and len(_words(phrase) - _words(out)) > len(_words(phrase)) * .4:
            out = f"{out} {phrase}".strip()
    return out


def _profil(m, texte, valides):
    out = (valides.get("cv_profile") or "") if compte(texte) < MOTS["profil"] else texte
    out = out if compte(out) > compte(texte) else texte
    for phrase in re.split(r"(?<=[.»])\s+(?=[A-ZÀ-Ý])", cvmod.plain_profile(m.rec, _cv(m))):
        if phrase and _uni(phrase).lower().strip(" .") not in _uni(out).lower():
            out = f"{out} {phrase}".strip()
    return out


def corriger(m, textes, valides=None, sauf=()):
    """Ce que le code sait réécrire tout seul, à partir des seuls calculs et des seules réponses. -> {section: texte}. Ce qui manque reste à la personne."""
    grille, out = noter(m, textes), {}
    faibles = {SECTION[d, k] for d in m.docs for k, ok in grille[d].items() if not ok and (d, k) in SECTION} - set(sauf)
    for s in (s for s in textes if s in faibles):
        if s == "financement":
            neuf = " ".join(x for x in (textes[s], _phrase_financement(m) if not grille["business_plan"]["part_apport"] else "",
                                        _phrase_credit(m) if not grille["business_plan"]["mensualite"] else "") if x)
        elif s == "pieces":
            neuf = "Pièces à joindre d'après la fiche du programme : " + " ; ".join(p["label"] for p in m.pieces) + "." if m.pieces else ""
        elif s == "commentaire":
            g = grille["financial_forecasts"]
            phrases = [_phrase_financement(m) if not g["ressources"] else "", _phrase_credit(m) if not (g["conditions"] and g["mensualite"]) else "",
                       _phrase_seuil(m) if not g["seuil"] else "", _phrase_resultat(m) if not g["lecture"] else ""]
            neuf = " ".join(x for x in (textes[s], *phrases) if x)
        elif s == "profil":
            neuf = _profil(m, textes[s], valides or {})
        else:
            neuf = _completer(m, s, textes[s])
        if neuf and neuf != textes[s]:
            out[s] = neuf
    return out


def reste_bloquant(remarques, m, textes, sources):
    """Les points bloquants d'une lecture qui tiennent encore après la révision. Ceux du code sont recalculés ; ceux du modèle ne tombent qu'à sa
    relecture suivante."""
    encore = {(r["critere"], r["texte"]) for r in controle(m, textes, sources) if r["severite"] == BLOQUANT}
    return [r for r in remarques if r["severite"] == BLOQUANT and (r["origine"] == "modele" or (r["critere"], r["texte"]) in encore)]


assert all(DOC_DE[s] == d and s in DOCS[d] for (d, _), s in SECTION.items())
