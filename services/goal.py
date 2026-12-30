"""Chemin B, « je pars de mon objectif » : l'état de l'assistant (ss["w"]), ses textes FR / EN, et les pistes classées.
Tout est déterministe (kb/goal.py et le moteur de règles)."""
import copy
from functools import lru_cache
from types import SimpleNamespace

from agents import schema
from delivery import DeliveryError
from delivery import note as dnote
from kb import eligibility as elig
from kb import financement as fin
from kb import goal as G

from . import ServiceError

KB = elig.load_kb()
MAD = schema.MAD
STAGES = ["goal", "status", "numbers", "priority", "ask", "result"]
MAX_QUESTIONS = 8


@lru_cache(maxsize=2)
def texts(lang):
    """Les textes de l'assistant dans une langue : .GOAL_HELP, .STATUS, .Q ..."""
    def L(fr, en):
        return fr if lang == "fr" else en

    STAGE_NAME = {"goal": L("Votre objectif", "Your goal"), "status": L("Votre situation", "Your situation"), "numbers": L("Les chiffres", "The figures"),
                  "priority": L("Ce qui compte", "What matters"), "ask": L("Quelques précisions", "A few details"), "result": L("Vos pistes", "Your routes")}

    GOAL_HELP = {
        "creation": L("Vous avez une idée et pas encore d'entreprise, ou vous démarrez", "You have an idea and no company yet, or you are just starting"),
        "equipment": L("Machines, outils, locaux, véhicules", "Machines, tools, premises, vehicles"),
        "expansion": L("Un deuxième site, plus de capacité, de nouveaux marchés", "A second site, more capacity, new markets"),
        "working_capital": L("Trésorerie, stock, charges courantes", "Cash, stock, running costs"),
        "innovation": L("Une technologie ou un produit innovant", "A technology or innovative product"),
        "hiring": L("Des salariés en CDI", "Permanent employees"),
        "consulting": L("Diagnostic, qualité, organisation, gestion", "Diagnosis, quality, organisation, management"),
        "green": L("Solaire, éolien, autres énergies renouvelables", "Solar, wind, other renewable energy")}
    STATUS = {"none_yet": L("Pas encore créée", "Not created yet"), "auto_entrepreneur": "Auto-entrepreneur",
              "personne_physique": L("Personne physique (entreprise individuelle)", "Sole proprietor"), "sarl": L("Société (SARL)", "Company (SARL)"),
              "sa": L("Société (SA)", "Company (SA)"), "cooperative": L("Coopérative", "Cooperative"), "association": "Association"}
    CRIT_HELP = {"amount": L("Apporter le plus d'argent pour mon objectif", "Bring the most money toward my goal"),
                 "cost": L("Me coûter le moins : subventions d'abord, puis prêts sans intérêt", "Cost me the least: grants first, then free loans"),
                 "paperwork": L("Demander le moins de documents", "Need the fewest documents"),
                 "speed": L("Être le plus rapide (seulement là où un délai est publié)", "Be the quickest (only where a time is published)")}
    SECTOR = {"real_estate": L("Immobilier", "Real estate"), "fishing_deep_sea": L("Pêche hauturière", "Deep-sea fishing"),
              "agri_food": L("Agriculture et agroalimentaire", "Agriculture and food"), "textile_leather": L("Textile et cuir", "Textile and leather"),
              "tourism": L("Tourisme", "Tourism"), "ict_digital": L("Numérique et informatique", "Digital and IT"),
              "energy_green": L("Énergie et environnement", "Energy and environment"), "health": L("Santé", "Health"),
              "education": L("Éducation", "Education"), "crafts": L("Artisanat", "Crafts"), "industry": L("Industrie", "Industry"),
              "transport_logistics": L("Transport et logistique", "Transport and logistics"), "other": L("Un autre secteur", "Another sector")}
    OPT = {"sex": {"F": L("Une femme", "A woman"), "M": L("Un homme", "A man")}, "sector": SECTOR, "legal_status": STATUS,
           "employment_status": {"employed": L("Salarié(e)", "Employed"), "student": L("Étudiant(e)", "A student"), "unemployed": L("Sans emploi", "Without work"),
                                 "self_employed": L("Indépendant(e)", "Self-employed")},
           "stage": {"idea": L("Juste une idée", "Just an idea"), "poc_validated": L("Concept validé", "Concept validated"),
                     "prototype_mvp": L("Prototype ou première version", "Prototype or first version"), "launched": L("Déjà lancé", "Already launched"),
                     "growing": L("En croissance", "Growing")},
           "priority_groups": {"rural": L("Zone rurale", "Rural area"), "young_woman": L("Jeune femme", "Young woman"), "no_diploma": L("Sans diplôme", "No diploma"),
                               "disability": L("Un handicap", "A disability"), "neet": L("Ni en emploi ni en études", "Neither working nor studying")}}
    Q = {"sector": L("Dans quel secteur l'entreprise travaille-t-elle ?", "Which sector is the business in?"), "age": L("Quel âge avez-vous ?", "How old are you?"),
         "sex": L("Êtes-vous une femme ou un homme ?", "Are you a woman or a man?"),
         "employment_status": L("Quelle est votre situation aujourd'hui ?", "What is your situation today?"),
         "has_public_shareholder": L("Un organisme public ou une entreprise publique est-il actionnaire ?", "Is a public body or a public enterprise a shareholder?"),
         "has_received_public_support": L("Avez-vous déjà reçu une aide publique pour un projet ?", "Have you already received public support for a project?"),
         "large_company_capital_pct": L("Quelle part du capital (%) est détenue par une entreprise dont le chiffre d'affaires dépasse 200 MDH ?",
                                        "What share of the capital (%) is held by a company with a turnover above 200 MDH?"),
         "planned_stable_jobs": L("Combien d'emplois stables le projet va-t-il créer ?", "How many permanent jobs will the project create?"),
         "residence_abroad": L("Vivez-vous à l'étranger (Marocain résidant à l'étranger) ?", "Do you live abroad (a Moroccan resident abroad)?"),
         "returned_resident": L("Êtes-vous revenu(e) vivre définitivement au Maroc ?", "Did you return to live in Morocco for good?"),
         "province": L("Dans quelle province ou préfecture le projet se déroulera-t-il ?", "In which province or prefecture will the project take place?"),
         "debt_ratio": L("Quel est votre ratio d'endettement avant ce crédit (dettes divisées par fonds propres) ?",
                         "What is your debt ratio before this credit (debts divided by equity)?"),
         "is_innovative_startup": L("S'agit-il d'une startup technologique innovante ?", "Is it an innovative technology startup?"),
         "stage": L("Où en est le projet aujourd'hui ?", "Where is the project today?"), "has_patent": L("Détenez-vous un brevet ?", "Do you hold a patent?"),
         "cnss_registered": L("L'entreprise est-elle déclarée à la CNSS ?", "Is the business registered with the CNSS?"),
         "women_majority_capital": L("Les femmes détiennent-elles la majorité du capital ?", "Do women hold the majority of the capital?"),
         "woman_manager": L("L'entreprise est-elle dirigée par une femme ?", "Is the company run by a woman?"),
         "priority_groups": L("L'une de ces situations vous concerne-t-elle ? (cochez toutes celles qui s'appliquent)", "Do any of these apply to you? (pick all that do)"),
         "employees": L("Combien de salariés l'entreprise compte-t-elle aujourd'hui ?", "How many employees does the business have today?"),
         "company_creation_year": L("En quelle année l'entreprise a-t-elle été créée ?", "In which year was the company created?")}
    BAND = {"lt_1": L("Moins de 1 MDH", "Below 1 MDH"), "1_10": L("De 1 à 10 MDH", "1 to 10 MDH"), "10_200": L("De 10 à 200 MDH", "10 to 200 MDH"),
            "200_500": L("De 200 à 500 MDH", "200 to 500 MDH"), "gt_500": L("Plus de 500 MDH", "Above 500 MDH")}
    COST_TIER = [L("Non remboursé", "Not repaid"), L("Sans intérêt", "Interest-free"), L("Garantie gratuite", "Free guarantee"),
                 L("Crédit à taux", "Priced credit"), L("Frais ou taux non précisés", "Fee or rate unclear")]

    return SimpleNamespace(L=L, GOALS=G.GOALS_FR if lang == "fr" else G.GOALS, CRITS=G.CRITERIA_FR if lang == "fr" else G.CRITERIA,
                           STAGE_NAME=STAGE_NAME, GOAL_HELP=GOAL_HELP, STATUS=STATUS, CRIT_HELP=CRIT_HELP, SECTOR=SECTOR, OPT=OPT, Q=Q, COST_TIER=COST_TIER, BAND=BAND)


# ---------------------------------------------------------------- état de l'assistant
def fresh():
    return {"stage": "goal", "goal": None, "legal": None, "cost": None, "own": None, "age_co": None, "turn": None, "band": None, "jobs": None,
            "crit": "amount", "besoin": None, "duree": None, "autres": False, "answers": {}, "skipped": [], "asked": 0, "hist": [], "pick": 0}


def forward(w, stage, **upd):
    """Avancer en retenant où l'on était : Retour y revient exactement."""
    w["hist"].append(copy.deepcopy({k: v for k, v in w.items() if k != "hist"}))
    w.update(upd)
    w["stage"] = stage


def back(w):
    if w["hist"]:
        w.update(w["hist"].pop())
        return True
    return False


def goal_dict(w):
    cost = (w["cost"] or 0) / MAD
    need = max(0.0, ((w["cost"] or 0) - (w["own"] or 0)) / MAD)
    return {"goal": w["goal"], "cost_mdh": cost, "need_mdh": need, "jobs": w["jobs"]}


def base_profile(w):
    p = {"legal_status": w["legal"]}
    if w["legal"] == "none_yet":
        p["company_age_years"] = 0
    elif w["age_co"] is not None:
        p["company_age_years"] = w["age_co"]
    if w["turn"] is not None:
        p["annual_turnover_mdh"] = schema.to_mdh(w["turn"])
    elif w.get("band") and w["legal"] != "none_yet":
        p["turnover_band"] = w["band"]
    p.update(w["answers"])
    return {k: v for k, v in p.items() if v is not None}


def money(x, lang="fr"):
    return f"{x:,.0f} MAD".replace(",", " ") if lang == "fr" else f"{x:,.0f} MAD"


def numbers_errors(w, cost, own, age_co, turn, jobs, L):
    errs = []
    if not cost:
        errs.append(L("Indiquez le coût du projet.", "Enter the cost of the project."))
    if own is None:
        errs.append(L("Indiquez votre apport personnel (0 s'il n'y en a pas).", "Enter your own contribution (0 if none)."))
    if cost and own is not None and own >= cost:
        errs.append(L("Votre apport couvre tout le projet : il n'y a rien à financer. Il doit être inférieur au coût.",
                      "Your own contribution covers the whole project, so there is nothing to finance. It must be below the cost."))
    if w["legal"] != "none_yet" and age_co is None:                    # le chiffre d'affaires est facultatif : sans lui, « à confirmer »
        errs.append(L("Indiquez l'âge de l'entreprise.", "Enter the company age."))
    if w["goal"] == "hiring" and not jobs:
        errs.append(L("Indiquez le nombre d'emplois.", "Enter the number of jobs."))
    return errs


def set_numbers(w, cost, own, age_co, turn, jobs, band=None):
    forward(w, "priority", band=band if turn is None else None, cost=int(cost), own=int(own), age_co=age_co, turn=None if turn is None else int(turn), jobs=None if jobs is None else int(jobs))


def next_question(w):
    """(champ, nombre de programmes qui en dépendent), ou None : place au résultat."""
    if w["asked"] >= MAX_QUESTIONS:
        return None
    return G.next_question(goal_dict(w), base_profile(w), set(w["skipped"]), set(schema.BY_KEY), KB)


def record_answer(w, field, value=None, skip=False):
    if skip or value is None:
        forward(w, "ask", skipped=w["skipped"] + [field], asked=w["asked"] + 1)
    else:
        forward(w, "ask", answers={**w["answers"], field: value}, asked=w["asked"] + 1)


def keep(ss, result, route):
    """Continuer : les réponses deviennent le profil, et la piste les programmes du dossier."""
    ok, _ = schema.coerce_many({k: v for k, v in result["profile"].items() if k in schema.BY_KEY})
    ss["goal_profile"] = ok
    ss["goal_route"] = {"name": route["name"], "ids": route["ids"]}


# ---------------------------------------------------------------- actions de l'API
def _w(ss):
    return ss.setdefault("w", fresh())


def _num(v, lo=0, hi=1e12):
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
        raise ServiceError("Valeur numérique non valide.")
    return v


def _result(ss):
    w, lang = _w(ss), ss.get("lang", "fr")
    res = G.rank_routes(goal_dict(w), base_profile(w), w["crit"], KB, lang=lang)
    by_length = lambda rs: sorted(rs, key=lambda r: fin.duration_rank(r["duration"], w.get("duree")))      # tri stable : à égalité, l'ordre choisi reste
    routes, others = fin.split(by_length(res["eligible"]) + by_length(res["to_confirm"]), w.get("besoin"))      # d'abord les pistes du besoin choisi, « admissible » avant « à vérifier »
    res["matched"] = not w.get("besoin") or any(fin.answers(r, w["besoin"]) for r in routes)
    res["others"] = len(others)
    if w.get("autres"):
        routes = routes + others
    w["pick"] = min(w["pick"], max(len(routes) - 1, 0))
    return res, routes


def _prefer(w, data, T):
    """Préférences d'affichage : elles changent l'ordre des pistes et ce qui est montré d'abord, jamais un verdict."""
    if "besoin" in data:
        v = data["besoin"] or None
        if v is not None and v not in {b["value"] for b in fin.besoins(KB["programs"])}:
            raise ServiceError(T.L("Choix non valide.", "Invalid choice."))
        w.update(besoin=v, autres=False, pick=0)
    if "duree" in data:
        v = data["duree"] or None
        if v is not None and v not in fin.DUREES:
            raise ServiceError(T.L("Choix non valide.", "Invalid choice."))
        w.update(duree=v, pick=0)
    if "autres" in data:
        w["autres"] = data["autres"] is True


def act(ss, action, data, delivery=None):
    """Une action de l'écran courant. `data` vient du navigateur : tout est vérifié."""
    w, T = _w(ss), texts(ss.get("lang", "fr"))
    stage, v = w["stage"], data.get("value")
    need = {"choose": "goal", "status": "status", "numbers": "numbers", "criterion": "priority", "answer": "ask", "results": "ask",
            "sort": "result", "pick": "result", "mail": "result", "continue": "result"}.get(action)
    if action == "prefer" and stage not in ("priority", "result"):
        need = "result"
    if need and need != stage:
        raise ServiceError(T.L("Cet écran a changé : la page a été actualisée.", "This screen has changed: the page was refreshed."))
    if action == "lang" and v in G.LANGS:
        ss["lang"] = v
    elif action == "restart":
        ss["w"] = fresh()
    elif action == "refresh":
        pass                                            # relire l'état de l'e-mail : la vue suffit
    elif action == "back":
        back(w)
    elif action == "choose" and v in G.GOALS:
        forward(w, "status", goal=v, answers={}, skipped=[], asked=0)
    elif action == "status" and v in T.STATUS:
        forward(w, "numbers", legal=v)
    elif action == "numbers":
        exists = w["legal"] != "none_yet"
        nums = (_num(data.get("cost")), _num(data.get("own")), _num(data.get("age_co"), hi=200) if exists else None,
                _num(data.get("turn")) if exists else None, _num(data.get("jobs"), 1, 1000) if w["goal"] == "hiring" else None)
        band = data.get("band") or None
        if band is not None and band not in elig.TURNOVER_BANDS:
            raise ServiceError(T.L("Choix non valide.", "Invalid choice."))
        errs = numbers_errors(w, *nums, T.L)
        if errs:
            raise ServiceError(" ".join(errs))
        set_numbers(w, *nums, band=band if exists else None)
    elif action == "criterion" and v in G.CRITERIA:
        forward(w, "ask", crit=v)
    elif action == "answer":
        q = next_question(w)
        if q is None or q[0] != data.get("field"):
            return
        if data.get("skip"):
            return record_answer(w, q[0], skip=True)
        val, err = schema.coerce(q[0], schema.to_mdh(v) if schema.is_money(q[0]) and isinstance(v, (int, float)) else v)
        if err:
            raise ServiceError(T.L("Cette valeur n'est pas valide : ", "That value is not valid: ") + err)
        record_answer(w, q[0], val)
    elif action == "prefer":
        _prefer(w, data, T)
    elif action == "results":
        forward(w, "result")
    elif action == "sort" and v in G.CRITERIA:
        w["crit"] = v
    elif action == "pick" and isinstance(v, int) and not isinstance(v, bool) and v >= 0:
        w["pick"] = v
    elif action in ("mail", "continue"):
        res, routes = _result(ss)
        if not routes:
            raise ServiceError(T.L("Aucune piste à retenir.", "No route to keep."))
        route = routes[w["pick"]]
        if action == "continue":
            return keep(ss, res, route)
        if data.get("agree") is not True:
            raise ServiceError(T.L("Cochez d'abord la case d'accord.", "Tick the box first."))
        try:
            rec = dnote.send_note(delivery, str(data.get("to") or ""), G.email_draft(goal_dict(w), res, route, ss.get("lang", "fr"))[0],
                                  str(data.get("body") or ""), kind="note", program_ids=route["ids"])
        except DeliveryError as e:
            raise ServiceError(str(e)) from None
        ss["mail_rid"] = rec["request_id"]
    else:
        raise ServiceError(T.L("Choix non valide.", "Invalid choice."))


# ---------------------------------------------------------------- vue
def _question_view(w, T, lang):
    q = next_question(w)
    if q is None:                                     # plus rien à demander : pas d'historique, Retour revient à la dernière question
        w["stage"] = "result"
        return None
    field, n = q
    keep_, out = G.candidates(goal_dict(w), base_profile(w), KB, lang=lang)
    spec, labels = schema.BY_KEY[field], T.OPT.get(field, {})
    unit = "money" if field.endswith("_mdh") else "percent" if field in schema.PERCENT else "number"
    opts = schema.PROVINCES if field == "province" else spec["options"] or []
    s, verb = ("s", ("dépendent", "depend")) if n > 1 else ("", ("dépend", "depends"))
    return {"field": field, "kind": "province" if field == "province" else spec["kind"], "unit": unit, "text": T.Q.get(field) or schema.question(field),
            "why": T.L(f"Question posée car {n} programme{s} encore en lice en {verb[0]}.", f"Asked because {n} programme{s} still in play {verb[1]} on it."),
            "options": [{"value": o, "label": labels.get(o, o)} for o in opts], "possible": len(keep_), "number": w["asked"],
            "excluded": [{"name": e["name"], "reason": e["reason"]} for e in out]}


def _result_view(ss, w, T, lang, delivery):
    res, routes = _result(ss)
    g = goal_dict(w)
    out = {"sort": [{"value": k, "label": v} for k, v in T.CRITS.items()], "crit": w["crit"], "pick": w["pick"], "excluded":
           [{"name": e["name"], "reason": e["reason"], "types": fin.badges(e["types"], lang), "duree": fin.duration_text(e["duration"], lang) if set(e["types"]) & set(fin.CREDITS) else None} for e in res["excluded"]], "checked_on": fin.jour(G.RESEARCHED_ON, lang), "autres_voies": fin.autres_voies(KB, lang), "routes": [], "lead": None, "detail": None,
           "types": fin.facets([x["types"] for x in routes + res["excluded"]], lang)}
    for r in routes:
        out["routes"].append({"name": r["name"], "amount": money(r["amount"] * MAD, lang) if r["amount"] else "-", "cost": T.COST_TIER[r["cost_tier"]],
                              "docs": r["docs"], "delais": r["delais"], "eligible": r["verdict"] == "eligible", "types": fin.badges(r["types"], lang),
                              "duree": fin.duration_text(r["duration"], lang), "credit": bool(set(r["types"]) & set(fin.CREDITS))})
    out["duree"] = {"value": w.get("duree"), "options": fin.durees(lang)}
    out["besoin"] = {"value": w.get("besoin"), "options": fin.besoins(KB["programs"], lang), "matched": res["matched"], "others": res["others"], "open": bool(w.get("autres"))}
    if not routes:
        return out
    top, r = routes[0], routes[w["pick"]]
    share = min(100, round(top["amount"] / g["need_mdh"] * 100)) if top["amount"] and g["need_mdh"] else 0
    out["lead"] = {"name": top["name"], "eligible": top["verdict"] == "eligible", "amount": money(top["amount"] * MAD, lang) if top["amount"] else None,
                   "share": share, "need": money(g["need_mdh"] * MAD, lang), "how": top["amount_how"], "reasons": top["reasons"][:3]}
    subject, body = G.email_draft(g, res, r, lang)
    rid = ss.get("mail_rid")
    st = (delivery.status(rid) or {}) if delivery and rid else {}
    sources = {s["id"]: s for s in KB["sources"]}
    out["detail"] = {"name": r["name"], "ou_deposer": [{"name": G.pname(p, lang), "place": fin.ou_deposer(p, sources, lang)} for p in r["programs"]], "reasons": r["reasons"], "cost": r["cost"], "time": r["time"],
                     "documents": [{"label": G.doc_label(d, lang), "tag": G.doc_tag(d, lang)} for d in G.checklist(r)],
                     "mail": {"enabled": bool(delivery and delivery.enabled and delivery.webhook_url), "subject": subject, "body": body,
                              "status": (st.get("status") or "unknown") if rid else None, "detail": st.get("detail") or ""}}
    return out


def view(ss, delivery=None):
    w, lang = _w(ss), ss.setdefault("lang", "fr")
    T = texts(lang)
    out = {"lang": lang, "can_back": bool(w["hist"]), "goal_label": T.GOALS.get(w["goal"]),
           "to_finance": money(goal_dict(w)["need_mdh"] * MAD, lang) if w["cost"] else None}
    if w["stage"] == "ask":
        out["question"] = _question_view(w, T, lang)
    out["stage"], out["step"] = w["stage"], STAGES.index(w["stage"])
    if w["stage"] == "goal":
        out["options"] = [{"value": k, "label": T.GOALS[k], "help": T.GOAL_HELP[k]} for k in G.GOALS]
    elif w["stage"] == "status":
        out["options"] = [{"value": k, "label": v} for k, v in T.STATUS.items()]
        out["current"] = w["legal"]
    elif w["stage"] == "numbers":
        out["numbers"] = {"company": w["legal"] != "none_yet", "hiring": w["goal"] == "hiring", **{k: w[k] for k in ("cost", "own", "age_co", "turn", "jobs")},
                          "band": w.get("band"), "bands": [{"value": k, "label": v} for k, v in T.BAND.items()]}
    elif w["stage"] == "priority":
        out["options"] = [{"value": k, "label": v, "help": T.CRIT_HELP[k]} for k, v in T.CRITS.items()]
        out["besoin"] = {"value": w.get("besoin"), "options": fin.besoins(KB["programs"], lang)}
        out["duree"] = {"value": w.get("duree"), "options": fin.durees(lang)}
    elif w["stage"] == "result":
        out["result"] = _result_view(ss, w, T, lang, delivery)
    return out
