"""Documents that only some programs ask for (project sheet, sworn declaration, programme budget, Tech Start annexes, ...).

Where the operator has its own official form, FundPilot does NOT reproduce it: it prepares the content to copy into it and
says so in the status box."""
from . import fields as F
from . import prose
from .finance import fmt
from .templates import (LEGAL, birth_fr, date_fr, fv, head, mad, money_table, status_box, val)

OFFICIAL_FORM_NOTE = "Contenu préparé pour être reporté dans le formulaire officiel remis par l'opérateur ou la structure d'accompagnement. FundPilot ne reproduit pas le formulaire officiel."


def _items(ctx):
    return ctx["record"].get("investment_items") or []


def _id_rows(ctx):
    idt = ctx["identity"]
    return [("Nom et prénom", ctx["promoter_name"]), ("Date de naissance", birth_fr(idt.get("birth_date"))), ("CIN n°", idt.get("cin_number") or prose.todo("numéro de CIN")),
            ("Adresse", idt.get("address") or prose.todo("adresse"))]


def project_sheet(ctx):
    rec, fc, sup = ctx["record"], ctx["forecast"], ctx["support"]
    d = head(ctx, "Fiche projet", val(rec, "project_title", "intitulé du projet"))
    status_box(d, ctx, "project_sheet")
    d.h("1. Porteur de projet")
    d.kv_table(_id_rows(ctx) + [("Téléphone", val(rec, "phone")), ("E-mail", val(rec, "email"))])
    d.h("2. Entreprise")
    d.kv_table([("Dénomination", val(rec, "company_name")), ("Forme juridique", LEGAL.get(ctx["profile"].get("legal_status"), "") or prose.todo("forme juridique")),
                ("Secteur", str(ctx["profile"].get("sector") or prose.todo("secteur")).replace("_", " ")), ("Lieu d'implantation", val(rec, "city"))])
    d.h("3. Projet")
    d.p(fv(ctx, "project_summary"))
    d.kv_table([("Date de démarrage prévue", val(rec, "start_date")), ("Emplois à créer", str(rec.get("jobs_to_create", prose.todo("emplois"))))])
    d.h("4. Coût et financement")
    d.kv_table([("Coût total du projet", mad(fc["uses_total"])), ("Apport personnel", mad(fc["own"])), ("Crédit bancaire sollicité", mad(fc["loan"])),
                ("Durée du crédit", f"{fc['months']} mois")] + ([("Soutien du programme (estimé)", mad(sup["amount"]))] if sup.get("amount") else []))
    return d


def sworn_declaration(ctx):
    rec, idt = ctx["record"], ctx["identity"]
    d = head(ctx, "Déclaration sur l'honneur")
    status_box(d, ctx, "sworn_declaration", ["Modèle à adapter : si l'opérateur fournit son propre modèle de déclaration, utilisez-le. Relisez chaque engagement avant de signer : vous ne devez signer que ce qui est exact."])
    company = rec.get("company_name") or "l'entreprise en cours de création"
    d.p(f"Je soussigné(e) **{ctx['promoter_name']}**, né(e) le {birth_fr(idt.get('birth_date'))}, titulaire de la carte nationale d'identité n° **{idt.get('cin_number') or prose.todo('numéro de CIN')}**, "
        f"demeurant à {idt.get('address') or prose.todo('adresse')}, agissant en qualité de porteur du projet « {val(rec, 'project_title', 'intitulé du projet')} » pour {company}, déclare sur l'honneur :", after=160)
    other = rec.get("other_funding_mad") or 0
    d.numbered([
        "que les informations et documents fournis à l'appui de ma demande sont sincères, complets et exacts ;",
        "n'avoir pas bénéficié, pour le même projet, d'un autre financement public ou d'une autre subvention" + (f", à l'exception de {mad(other)} déclarés dans le plan de financement" if other else "") + " ;",
        "être à jour de mes obligations fiscales et sociales, ou m'engager à le justifier avant tout versement (à vérifier avant signature) ;",
        "m'engager à informer sans délai l'organisme concerné de tout changement affectant ma situation ou celle du projet ;",
        "avoir pris connaissance que toute déclaration inexacte peut entraîner le rejet de la demande, le remboursement des sommes perçues et les sanctions prévues par la loi.",
    ], num_id=3)
    d.spacer(240)
    d.kv_table([("Fait à", prose.todo("ville")), ("Le", prose.todo("date")), ("Signature (précédée de la mention « lu et approuvé »)", "")], widths=(0.4, 0.6))
    return d


def programme_budget(ctx):
    rec, fc, sup = ctx["record"], ctx["forecast"], ctx["support"]
    d = head(ctx, "Budget du programme d'investissement", f"{ctx['company']} - {ctx['program']['name']}")
    status_box(d, ctx, "programme_budget")
    items, total = _items(ctx), fc["uses_total"]
    amt = sup.get("amount")
    d.h("1. Budget détaillé")
    if items:
        share = (amt / total) if (amt and total) else None
        rows = [["Poste", "Montant (MAD)", "Part programme (estimée)", "Part porteur"]]
        for i in items:
            prog_part = i["amount_mad"] * share if share else None
            rows.append([i["label"], fmt(i["amount_mad"]), fmt(prog_part) if prog_part is not None else "-", fmt(i["amount_mad"] - prog_part) if prog_part is not None else fmt(i["amount_mad"])])
        if fc["working_capital"]:
            wc = fc["working_capital"]
            rows.append(["Besoin en fonds de roulement", fmt(wc), fmt(wc * share) if share else "-", fmt(wc - wc * share) if share else fmt(wc)])
        rows.append(["Total", fmt(total), fmt(amt) if amt else "-", fmt(total - amt) if amt else fmt(total)])
        d.table(rows, widths=[0.4, 0.2, 0.22, 0.18], align=["left", "right", "right", "right"], bold_last=True)
    else:
        d.p(prose.todo("postes d'investissement"))
    d.p("La répartition est proportionnelle au soutien estimé du programme (voir le plan de financement) ; elle sera arrêtée par l'opérateur d'après les dépenses éligibles.", italic=True, size=18)
    d.h("2. Justificatifs")
    d.bullets([f"Devis ou facture pro forma : {i['label']} ({mad(i['amount_mad'])})" for i in items] or [prose.todo("devis des investissements")])
    d.h("3. Calendrier")
    d.p(f"Démarrage prévu : {val(rec, 'start_date')}.")
    return d


def project_presentation_traction(ctx):
    rec = ctx["record"]
    d = head(ctx, "Présentation du projet et preuves de traction", val(rec, "project_title", "intitulé du projet"))
    status_box(d, ctx, "project_presentation_traction")
    for title, key in (("1. Problème", "need_problem"), ("2. Solution et offre", "offer"), ("3. Innovation et avantage concurrentiel", "competitive_advantage"),
                       ("4. Clientèle visée", "target_customers"), ("5. Preuves de traction", "traction")):
        d.h(title)
        d.p(fv(ctx, key))
    d.h("6. Impact")
    d.p(f"Création de {rec['jobs_to_create']} emploi(s)." if F.has(rec, "jobs_to_create") else prose.todo("emplois créés"))
    d.callout("Ajoutez les preuves elles-mêmes : captures du prototype, lettres d'intention, contrats ou commandes, statistiques d'usage. Une affirmation sans preuve pèse peu devant un comité.", title="À joindre")
    return d


def esg_note(ctx):
    rec = ctx["record"]
    d = head(ctx, "Note sur les pratiques ESG", ctx["company"])
    status_box(d, ctx, "esg_note", ["Cette note reprend uniquement les pratiques que vous avez déclarées. Elle ne contient aucun engagement chiffré que vous n'avez pas donné."])
    d.h("Pratiques environnementales, sociales et de gouvernance")
    d.p(fv(ctx, "esg_practices"))
    d.h("Dimension sociale")
    d.p(f"Le projet prévoit la création de {rec['jobs_to_create']} emploi(s)." if F.has(rec, "jobs_to_create") else prose.todo("emplois créés"))
    d.callout("Les banques attendent des éléments concrets : consommation d'énergie, gestion des déchets, politique de sécurité et de recrutement, procédures de contrôle. Complétez cette note avec ces éléments.", title="Pour la renforcer")
    return d


def credit_request_form(ctx):
    rec, fc, sup = ctx["record"], ctx["forecast"], ctx["support"]
    d = head(ctx, "Demande de crédit", ctx["company"])
    status_box(d, ctx, "credit_request_form", ["Si votre banque a son propre formulaire, utilisez-le et reportez-y ces informations."])
    d.h("1. Demandeur")
    d.kv_table(_id_rows(ctx) + [("Téléphone", val(rec, "phone")), ("E-mail", val(rec, "email"))])
    d.h("2. Entreprise")
    d.kv_table([("Dénomination", val(rec, "company_name")), ("Forme juridique", LEGAL.get(ctx["profile"].get("legal_status"), "") or prose.todo("forme juridique"))])
    d.h("3. Crédit sollicité")
    d.kv_table([("Montant du crédit d'investissement", mad(fc["loan"])), ("Durée", f"{fc['months']} mois"), ("Besoin en fonds de roulement de démarrage", mad(fc["working_capital"]))] +
               ([("Prêt d'honneur Start-TPE estimé", mad(sup["amount"]))] if ctx["program"]["id"] == "start_tpe" and sup.get("amount") else []))
    d.h("4. Objet")
    d.p(fv(ctx, "project_summary") if F.has(rec, "project_summary") else prose.todo("objet du crédit"))
    d.spacer(200)
    d.kv_table([("Fait à", prose.todo("ville")), ("Le", prose.todo("date")), ("Signature", "")], widths=(0.4, 0.6))
    return d


def investment_declaration_form(ctx):
    rec, fc, sup = ctx["record"], ctx["forecast"], ctx["support"]
    d = head(ctx, "Déclaration d'investissement", ctx["company"])
    status_box(d, ctx, "investment_declaration_form", [OFFICIAL_FORM_NOTE])
    d.h("1. Entreprise")
    d.kv_table([("Dénomination", val(rec, "company_name")), ("Forme juridique", LEGAL.get(ctx["profile"].get("legal_status"), "") or prose.todo("forme juridique")),
                ("Lieu du projet", val(rec, "city")), ("Dirigeant", ctx["promoter_name"]), ("Contact", f"{val(rec, 'phone')} - {val(rec, 'email')}")])
    d.h("2. Projet d'investissement")
    d.p(fv(ctx, "project_summary"))
    money_table(d, [(i["label"], i["amount_mad"]) for i in _items(ctx)] + ([("Besoin en fonds de roulement", fc["working_capital"])] if fc["working_capital"] else []) + [("Montant total", fc["uses_total"])])
    d.h("3. Financement et emploi")
    d.kv_table([("Fonds propres", f"{mad(fc['own'])} ({fmt(fc['own_share_pct'], 1)} %)" if fc["own_share_pct"] is not None else mad(fc["own"])), ("Crédit bancaire", mad(fc["loan"])),
                ("Emplois à créer", str(rec.get("jobs_to_create", prose.todo("emplois")))), ("Démarrage prévu", val(rec, "start_date"))])
    if sup["rows"]:
        d.h("4. Avantage sollicité (indicatif)")
        d.kv_table(sup["rows"])
    return d


def tech_start_annex_1(ctx):
    rec = ctx["record"]
    d = head(ctx, "Annexe 1 - Informations générales sur la startup et l'équipe", ctx["company"])
    status_box(d, ctx, "tech_start_annex_1", [OFFICIAL_FORM_NOTE])
    d.h("1. Startup")
    d.kv_table([("Dénomination", val(rec, "company_name")), ("Forme juridique", LEGAL.get(ctx["profile"].get("legal_status"), "") or prose.todo("forme juridique")),
                ("Siège", val(rec, "city")), ("Contact", f"{val(rec, 'phone')} - {val(rec, 'email')}")])
    d.h("2. Historique")
    d.p(fv(ctx, "company_history", "historique de la startup"))
    d.h("3. Équipe")
    d.p(fv(ctx, "team_description", "composition de l'équipe"))
    d.h("4. Fondateur")
    d.kv_table(_id_rows(ctx))
    d.p(fv(ctx, "education_experience"))
    return d


def tech_start_annex_2(ctx):
    rec, fc = ctx["record"], ctx["forecast"]
    d = head(ctx, "Annexe 2 - Présentation du projet", val(rec, "project_title", "intitulé du projet"))
    status_box(d, ctx, "tech_start_annex_2", [OFFICIAL_FORM_NOTE, "Le formulaire officiel demande une présentation de 3 à 10 pages : développez chaque rubrique avec vos données."])
    for title, key in (("1. Problème adressé", "need_problem"), ("2. Solution", "project_summary"), ("3. Produits et services", "offer"), ("4. Innovation et avantage concurrentiel", "competitive_advantage"),
                       ("5. Marché et clientèle", "target_customers"), ("6. Données de marché", "market_notes"), ("7. Preuves de traction", "traction")):
        d.h(title)
        d.p(fv(ctx, key))
    d.h("8. Modèle économique")
    d.p(f"Chiffre d'affaires prévu la première année : {mad(rec['revenue_year1_mad'])}." if F.has(rec, "revenue_year1_mad") else prose.todo("chiffre d'affaires prévisionnel"))
    d.h("9. Budget du programme et calendrier")
    money_table(d, [(i["label"], i["amount_mad"]) for i in _items(ctx)] + [("Total", fc["uses_total"])])
    d.p(f"Démarrage prévu : {val(rec, 'start_date')}.")
    d.h("10. Impact")
    d.p(f"Création de {rec['jobs_to_create']} emploi(s)." if F.has(rec, "jobs_to_create") else prose.todo("emplois créés"))
    return d


BUILDERS = {"project_sheet": project_sheet, "sworn_declaration": sworn_declaration, "programme_budget": programme_budget,
            "project_presentation_traction": project_presentation_traction, "esg_note": esg_note, "credit_request_form": credit_request_form,
            "investment_declaration_form": investment_declaration_form, "tech_start_annex_1": tech_start_annex_1, "tech_start_annex_2": tech_start_annex_2}
FILENAMES = {"project_sheet": "Fiche_projet", "sworn_declaration": "Declaration_sur_l_honneur", "programme_budget": "Budget_du_programme",
             "project_presentation_traction": "Presentation_projet_et_traction", "esg_note": "Note_ESG", "credit_request_form": "Demande_de_credit",
             "investment_declaration_form": "Declaration_d_investissement", "tech_start_annex_1": "Tech_Start_Annexe_1", "tech_start_annex_2": "Tech_Start_Annexe_2"}