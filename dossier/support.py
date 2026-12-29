"""Indicative support a program could give to THIS project, computed from the program terms in kb/programs.json.

Everything here is arithmetic on published (or reported) terms: ceilings, percentages, minimums. The output is labelled
'indicatif' in every document. `KB_CHECK` lists the figures used, and test_dossier.py fails if the KB text no longer contains
them, so a changed KB cannot silently contradict the documents."""
from . import programs
from .finance import fmt

MDH = 1_000_000
KB_CHECK = {
    "ilayki_invest": ["40%", "2%", "1 and 5 MDH"], "tech_start": ["80%", "200,000", "400,000"], "indh_entrepreneurship": ["100,000", "90%", "200,000"],
    "tech_boost": ["80%", "500,000", "750,000"], "mdm_invest": ["10%", "5 MDH", "1 MDH", "20%"], "capaccess": ["3 MDH", "one third", "30 MDH"],
    "start_tpe": ["50,000", "300,000", "20%"], "green_invest": ["40%", "10 MDH"], "tahfiz_anapec": ["10,000", "five employees", "24 months"],
    "charte_tpme": ["5%", "7%", "10%", "15%", "30%"], "pact_maroc_pme": ["Scale Up", "Qualite", "Gestion", "Transmission"],
    "istitmar_tpe": ["30%", "2 MDH", "1.5 MDH", "10%"], "istitmar_pme": ["20%", "10 MDH", "10%", "5%"],
}


def _m(x):
    return fmt(x) + " MAD"


def estimate(prog, ctx):
    """-> {'title', 'rows': [(label, text)], 'checks': [(level, text)], 'notes': [text]} for any program of the knowledge base."""
    pid, fc, rec, prof = prog["id"], ctx["forecast"], ctx["record"], ctx["profile"]
    cost, loan, own_share = fc["uses_total"], fc["loan"], fc["own_share_pct"]
    rows, checks, notes, amount = [], [], [], None
    title = f"Soutien {prog['name']} (indicatif)"
    legal = prof.get("legal_status")

    lo, hi = prog.get("project_size_min_mdh"), prog.get("project_size_max_mdh")
    if cost and lo and cost < lo * MDH:
        checks.append(("warning", f"Le coût du projet ({_m(cost)}) est inférieur au minimum de {fmt(lo * MDH)} MAD indiqué pour {prog['name']}."))
    if cost and hi and cost > hi * MDH:
        checks.append(("warning", f"Le coût du projet ({_m(cost)}) dépasse le maximum de {fmt(hi * MDH)} MAD indiqué pour {prog['name']}."))

    if pid in ("intelaka", "damane_express"):
        t = programs.guarantee(pid, loan, fc["months"], women_led=ctx["identity"].get("sex") == "F")
        amount = t["guaranteed_mad"]
        rows += [("Quotité garantie", f"{t['pct']} %"), ("Montant garanti estimé", _m(t["guaranteed_mad"])), ("Commission", t["commission_text"]), ("Plafond", t["ceiling_text"])]
        if t["commission_mad"]:
            rows.append(("Commission estimée", _m(t["commission_mad"]) + " hors taxe"))
        if t["over_ceiling"]:
            checks.append(("warning", f"Le crédit demandé ({_m(loan)}) dépasse le plafond indiqué pour {t['program']} ({t['ceiling_text']})."))
        notes += programs.TERMS[pid].get("notes", [])

    elif pid == "ilayki_invest":
        share = min(0.40 * cost, loan) if loan else 0.40 * cost
        amount = share
        rows += [("Part maximale de Tamwilcom", "40 % du coût du projet, sans dépasser la part de la banque, entre 1 et 5 MDH"),
                 ("Part de Tamwilcom estimée", _m(share)), ("Intérêt sur la part Tamwilcom", f"2 % par an hors taxe, soit environ {_m(share * 0.02)} la première année"),
                 ("Durée", "jusqu'à 7 ans, dont 2 ans de différé sur le capital au maximum"), ("Taux de la banque", "négocié librement")]
        if share < 1 * MDH:
            checks.append(("warning", f"La part de Tamwilcom estimée ({_m(share)}) est inférieure au minimum de 1 MDH."))
        if share > 5 * MDH:
            checks.append(("warning", "La part de Tamwilcom estimée dépasse le plafond de 5 MDH."))
        notes.append("Le statut actuel d'Ilayki Invest n'est pas confirmé (le programme n'apparaît pas sur la page de cofinancement de l'opérateur) : à vérifier avec Tamwilcom avant tout dépôt.")

    elif pid == "tech_start":
        grant = min(0.80 * cost, 200_000)
        amount = grant
        rows += [("Subvention estimée", _m(grant) + " (80 % du programme, plafond 200 000 MAD)"), ("Autofinancement", _m(cost - grant)),
                 ("Avec brevet", "plafond porté à 400 000 MAD")]
        notes.append("Dépôt exclusivement par une structure d'accompagnement labellisée par Tamwilcom ; dépenses éligibles : prestations techniques, propriété intellectuelle, personnel, hébergement et marketing.")

    elif pid == "indh_entrepreneurship":
        cap = 200_000 if legal in ("cooperative", "association") else 100_000
        grant = min(0.90 * cost, cap)
        amount = grant
        rows += [("Appui estimé", _m(grant) + f" (90 % du coût, plafond {fmt(cap)} MAD)"), ("Contribution du porteur", _m(cost - grant))]
        notes.append("Le kit 2022 indique un autre barème (environ 300 000 DH, 60 % au maximum) : confirmer le barème de l'appel à projets local.")
        if cost and grant < 0.90 * cost:
            checks.append(("info", "Le plafond limite l'appui : le reste du projet doit être financé autrement (apport, crédit)."))

    elif pid == "tech_boost":
        loan_h = min(0.80 * cost, 500_000)
        amount = loan_h
        rows += [("Prêt d'honneur estimé", _m(loan_h) + " (80 % des coûts éligibles, plafond 500 000 DH)"), ("Innovations de rupture", "plafond porté à 750 000 DH"),
                 ("Conditions", "sans intérêt et sans garantie")]

    elif pid == "mdm_invest":
        grant = min(0.10 * cost, 5 * MDH)
        amount = grant
        rows += [("Prime estimée", _m(grant) + " (10 % du montant du projet, plafond 5 MDH)"), ("Versement", "après réalisation du projet")]
        if own_share is not None and own_share < 20:
            checks.append(("warning", f"L'apport en fonds propres ({fmt(own_share, 1)} %) est inférieur au minimum de 20 %."))
        notes.append("Le projet ne doit pas avoir été réalisé avant le dépôt de la demande, qui passe exclusivement par la banque.")

    elif pid in ("istitmar_tpe", "istitmar_pme"):
        pct, cap, equity = (30, 2, 10) if pid == "istitmar_tpe" else (20, 10, 20)
        amount = min(pct / 100 * cost, cap * MDH)
        rows += [("Prime estimée", _m(amount) + f" ({pct} % de l'investissement total, plafond {cap} MDH)"), ("Objet", "investissement matériel et immatériel")]
        if own_share is not None and own_share < equity:
            checks.append(("warning", f"L'apport en fonds propres ({fmt(own_share, 1)} %) est inférieur aux {equity} % du plan de financement indiqués par Maroc PME."))
        notes.append("Pour un projet à caractère technologique prioritaire, la même page indique un plafond de 1,5 MDH : à confirmer auprès de Maroc PME." if pid == "istitmar_tpe" else
                     "Des appuis de 10 % (projet technologique) et 5 % (hors axe atlantique Tanger-Casablanca) existent ; leur cumul n'est pas précisé, ils ne sont donc pas comptés.")
        notes.append("Dépôt par appels à projets de Maroc PME : aucune date ouverte ni liste de pièces n'est publiée sur la page.")

    elif pid == "capaccess":
        rows += [("Crédit conjoint demandé", _m(loan)), ("Tranche junior (au plus 1/3)", _m(loan / 3)), ("Tranche senior (au moins 2/3)", _m(loan * 2 / 3)),
                 ("Plafond de la tranche junior", "30 MDH (50 MDH à titre exceptionnel)")]
        if loan and loan < 3 * MDH:
            checks.append(("warning", f"Le crédit conjoint ({_m(loan)}) est inférieur au minimum de 3 MDH."))

    elif pid == "start_tpe":
        h = min(0.20 * loan, 50_000)
        amount = h
        rows += [("Prêt d'honneur Start-TPE estimé", _m(h) + " (20 % du crédit éligible, plafond 50 000 DH)"), ("Usage", "fonds de roulement de démarrage")]
        if loan and loan > 300_000:
            checks.append(("warning", f"Le crédit Intelaka demandé ({_m(loan)}) dépasse 300 000 DH, condition de Start-TPE."))
        notes.append("Les conditions propres de Start-TPE (intérêt, garanties) ne sont pas publiées dans les sources lues : à confirmer auprès de la banque.")

    elif pid == "green_invest":
        fin = min(0.40 * cost, 10 * MDH)
        amount = fin
        rows += [("Financement estimé", _m(fin) + " (40 % du projet, plafond 10 MDH, ancienne brochure)")]
        notes.append("Ce programme n'apparaît pas sur la page de l'opérateur lue le 25 novembre 2026 : il a pu être renommé ou arrêté. À confirmer avant tout travail de dossier.")

    elif pid == "tahfiz_anapec":
        jobs = rec.get("jobs_to_create")
        n = min(int(jobs), 5) if jobs is not None else None
        rows += [("Exonération d'IR", "sur le salaire brut mensuel jusqu'à 10 000 DH"), ("Salariés concernés", f"{n} (maximum 5)" if n is not None else "jusqu'à 5"),
                 ("Durée", "24 mois"), ("Charges prises en charge par l'État", "part patronale CNSS et taxe de formation professionnelle")]
        if jobs and rec.get("salaries_monthly_mad") and rec["salaries_monthly_mad"] / max(int(jobs), 1) > 10_000:
            checks.append(("info", "Le salaire mensuel moyen prévu dépasse 10 000 DH : l'exonération ne couvre que la part jusqu'à ce plafond."))
        notes.append("Embauches en CDI dans les deux premières années ; la fenêtre d'éligibilité (entreprise créée avant le 31 décembre 2026) est à confirmer auprès de l'ANAPEC.")

    elif pid == "charte_tpme":
        rows += [("Prime emploi stable", "5 %, 7 % ou 10 % de l'investissement primable selon le nombre d'emplois"),
                 ("Prime territoriale", "10 % (catégorie A) ou 15 % (catégorie B)"), ("Prime activités prioritaires", "10 %"),
                 ("Cumul", "jusqu'à 30 % de l'investissement primable")]
        notes.append("Les primes dépendent de la province, de l'activité et du nombre d'emplois : le montant exact n'est pas calculé ici. Le CRI de la région fixe l'investissement primable (véhicules exclus, études plafonnées).")

    elif pid == "pact_maroc_pme":
        rows += [("Scale Up", "80 % du coût, plafond 2 MDH"), ("Qualité", "80 %, plafond 400 000 DH"), ("Performance", "80 %, plafond 1 MDH"),
                 ("Organisation", "90 %, plafond 20 000 DH"), ("Gestion", "50 %, plafond 300 000 DH"), ("Transmission", "90 %, plafond 1 MDH"),
                 ("Restructuration", "90 %, plafond 2,4 MDH"), ("Décarbonation / Eau", "80 %, plafond 1 MDH")]
        notes.append("Le soutien couvre le coût d'une prestation (diagnostic, plan, accompagnement) et non un investissement : choisir d'abord le programme PACT adapté sur le portail Maroc PME.")
    return {"title": title, "rows": rows, "checks": checks, "notes": notes, "amount": amount}