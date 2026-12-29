"""Who decides the next tool call.

RulePolicy   a deterministic baseline with no model: label synonyms and formatting rules. It is the test double for the loop, the offline
             fallback, and the yardstick the model is compared with. It asks the user when a label is not one it knows.
GeminiPolicy the model: Gemini function calling, one tool call per turn, history compacted so the cost per run stays low. It points at controls and
             never sees nor gives a value (actions.py, valeurs.py); every text of the page reaches it inside a block marked as untrusted data."""
import json
import os
import re
import time

from agents.garde import REGLE_SYSTEME, bloc, detecter
from audit import ErreurJournal

from . import needs as N
from .actions import MODEL_SPECS, MODEL_UNATTENDED
from .facts import date_forms, digits, plain, words

SECTOR_LABELS = {"agri_food": "Agriculture et agroalimentaire", "industry": "Industrie et transformation", "ict_digital": "Numérique et technologies",
                 "tourism": "Tourisme et restauration", "crafts": "Artisanat", "transport_logistics": "Transport et logistique", "health": "Santé et éducation",
                 "education": "Santé et éducation", "textile_leather": "Industrie et transformation", "energy_green": "Industrie et transformation", "other": "Autre secteur"}
DOC_RULES = [(r"annexe 1", "tech_start_annex_1"), (r"annexe 2", "tech_start_annex_2"), (r"formulaire de declaration d investissement", "investment_declaration_form"),
             (r"formulaire de demande de credit", "credit_request_form"), (r"declaration sur l honneur", "sworn_declaration"), (r"fiche projet", "project_sheet"),
             (r"budget du programme", "programme_budget"), (r"presentation du projet", "project_presentation_traction"), (r"presentation de l entreprise", "company_presentation"),
             (r"note environnementale", "esg_note"), (r"etude de marche", "market_study"), (r"note d opportunite", "opportunity_note"),
             (r"etude technique", "green_technical_study"), (r"faisabilite", "feasibility_study"), (r"curriculum|\bcv\b", "cv_promoters"),
             (r"plan d affaires|business plan", "business_plan"), (r"plan de financement", "financing_plan"), (r"previsions financieres", "financial_forecasts"),
             (r"devis|pro forma", "quotes_proforma"), (r"bail|titre de propriete", "lease_or_title"), (r"registre de commerce", "rc_extract"),
             (r"accord de principe|lettre", "bank_letter"), (r"statuts", "statuts"), (r"regularite fiscale", "tax_compliance_certificate"),
             (r"affiliation", "employee_cnss_proof"), (r"attestation de la cnss", "cnss_certificate"), (r"etats financiers", "financial_statements"),
             (r"releves bancaires", "bank_statements"), (r"residant a l etranger|resident a l etranger", "mre_status_proof"), (r"transfert des fonds", "return_proof"),
             (r"protocole", "tahfiz_protocol"), (r"contrat d insertion", "idmaj_contract"), (r"contrat de travail", "employment_contract"),
             (r"identifiants fiscaux", "fiscal_identifiers"), (r"auto entrepreneur", "auto_entrepreneur_card"), (r"cooperative", "cooperative_documents"),
             (r"preuve de concept", "poc_proof"), (r"brevet", "patent_proof"), (r"chiffre d affaires", "turnover_proof"), (r"ratio d endettement", "debt_ratio_inputs"),
             (r"juridiques et fiscales", "legal_tax_supporting"), (r"carte nationale|\bcin\b", "cin_copy")]
# a word of each programme's title in the portal (the choice page lists every programme)
PROGRAM_WORDS = {"intelaka": "pret bancaire pour jeunes", "damane_express": "garantie de pret", "ilayki_invest": "dirigees par des femmes",
                 "indh_entrepreneurship": "subvention locale", "tech_start": "projets innovants", "charte_tpme": "prime a l investissement des tpme",
                 "tech_boost": "entreprises technologiques", "mdm_invest": "residant a l etranger", "pact_maroc_pme": "subvention de conseil",
                 "tahfiz_anapec": "embauche", "capaccess": "credit conjoint", "start_tpe": "tres petites entreprises", "green_invest": "energie verte",
                 "istitmar_tpe": "prime industrielle tpe", "istitmar_pme": "prime industrielle pme"}


class RulePolicy:
    def __init__(self, facts, program="intelaka", interactive=False):
        self.f, self.program, self.interactive = facts, program, interactive
        self.tb = None
        self.queue, self.tried, self.page_key, self.replans = [], {}, None, {}
        self.asked_consent = False

    def bind(self, toolbox):
        self.tb = toolbox

    # ---------------------------------------------------------------- planning
    def next(self, obs):
        snap = self.tb.snap
        if not self.queue or (obs and obs.get("page")):
            self.queue = self.plan(snap)
        if not self.queue:
            return None
        a = self.queue.pop(0)
        if "_tk" in a:                                  # one more attempt on this field (after two, the user is asked)
            self.tried[a["_tk"]] = self.tried.get(a["_tk"], 0) + 1
            a = {k: v for k, v in a.items() if k != "_tk"}
        return a

    def say(self, tool, **args):
        return {"tool": tool, "args": args}

    def plan(self, s):
        h1, ctl = plain(s["h1"]), s["controls"]
        key = (h1, tuple((c["label"], c.get("status"), c.get("value"), c.get("checked"), c.get("error")) for c in ctl))
        self.replans[h1] = self.replans.get(h1, 0) + (1 if key == self.page_key else 0)
        self.page_key = key
        if self.replans[h1] > 3:
            return [self.say("finish", outcome="cannot_continue", summary=f"Stuck on the page '{s['h1']}'.")]
        by_label = lambda rx: next((c for c in ctl if c["kind"] == "button" and re.search(rx, plain(c["label"]))), None)
        if "connexion" in h1:
            acts = []
            for c in ctl:
                if c["kind"] == "textbox" and not c.get("value"):
                    src = "portail.identifiant" if re.search(r"mail|adresse", plain(c["label"])) else "portail.code_acces"
                    acts.append(self.say("fill", ref=c["ref"], value=str(self.f.get(src)), source=[src]))
            return acts + [self.say("click", ref=by_label(r"connecter")["ref"])]
        if "programme" in h1 and "choisissez" in h1:
            words = PROGRAM_WORDS.get(self.program, "")
            for c in ctl:
                if c["kind"] == "radio" and not c.get("disabled") and re.search(words, plain(c["label"])) and not c.get("checked"):
                    return [self.say("set_checked", ref=c["ref"], checked=True, source=["entreprise.nom"]), self.say("click", ref=by_label(r"continuer")["ref"])]
            return [self.say("click", ref=by_label(r"continuer")["ref"])]
        if "declarations" in h1:
            return self.plan_declarations(s, ctl, by_label)
        if "pieces justificatives" in h1:
            return self.plan_documents(s, ctl, by_label)
        if "recapitulatif" in h1:
            b = by_label(r"soumettre")
            if b and not b.get("disabled"):
                return [self.say("click", ref=b["ref"])]
            return [self.say("finish", outcome="cannot_continue", summary="The review page says the dossier is incomplete.")]
        return self.plan_form(s, ctl, by_label)

    # ---------------------------------------------------------------- forms
    def plan_form(self, s, ctl, by_label):
        acts, gaps = [], []
        for c in ctl:
            if c["kind"] not in ("textbox", "select", "radio") or c.get("disabled"):
                continue
            need = (c["kind"] == "radio") or not c.get("value") or c.get("error")
            if not need:
                continue
            tk = (plain(s["h1"]), c["label"])
            act = (self.rule_for(c) or self.generic_for(c)) if self.tried.get(tk, 0) < 2 else None
            if act is None:
                if not c.get("required") and not c.get("error"):
                    continue
                if c["kind"] == "radio":
                    continue
                if not self.interactive:
                    gaps.append(c)
                    acts.append({"tool": "_missing", "args": {"label": c["label"], "kind": "choice" if c["kind"] == "select" else "text", "options": c.get("options", []),
                                                               "hint": c.get("hint") or ""}})
                    continue
                acts.append({"tool": "ask_user", "then": c, "args": {"question": f"Que dois-je saisir pour « {c['label']} » ?" + (f" ({c['hint']})" if c.get("hint") else ""),
                                                                      "kind": "choice" if c["kind"] == "select" else "text", "options": c.get("options", [])}})
                continue
            act = dict(act, _tk=tk)
            acts.append(act)
        nav = by_label(r"suivant")
        if gaps:                                        # what cannot be grounded is reported; the run stops here, before any further page or the submit
            return acts + [self.say("finish", outcome="needs_info", summary="Il manque : " + ", ".join(g["label"] for g in gaps)[:240])]
        return acts + ([self.say("click", ref=nav["ref"])] if nav else [])

    def generic_for(self, c):
        """A field no rule names: the nearest fact by its words (label and hint against the fact descriptions). Only when one fact clearly wins."""
        stop = {"de", "du", "des", "la", "le", "les", "l", "d", "en", "et", "a", "au", "mad", "numero", "n", "votre", "vos", "du", "pour"}
        lw = {w for w in words(c["label"]) if w not in stop and len(w) > 2}
        if not lw or c["kind"] not in ("textbox", "select"):
            return None
        scored = []
        for k, (desc, val) in self.f.items.items():
            if k.startswith(("user.", "portail.identifiant", "portail.code_acces")):
                continue
            fw = {w for w in words(desc + " " + k.split(".")[-1].replace("_", " ")) if w not in stop and len(w) > 2}
            hit = lw & fw
            if hit:
                scored.append((len(hit) / len(lw), len(hit), k, val))
        scored.sort(reverse=True)
        if not scored or scored[0][0] < 0.99 or (len(scored) > 1 and scored[1][0] >= scored[0][0]):
            return None
        _, _, key, val = scored[0]
        if c["kind"] == "select":
            opt = N.option_for(val, c.get("options", []))
            return self.say("select", ref=c["ref"], option=opt, source=[key]) if opt else None
        hint = plain(c.get("hint") or "") + " " + plain(c["label"])
        d = date_forms(val)
        if "jj/mm/aaaa" in hint and d and d[0] == "day":
            val = d[1]
        elif "chiffres uniquement" in hint or "mad" in plain(c["label"]).split():
            val = digits(val)
        return self.say("fill", ref=c["ref"], value=str(val), source=[key])

    def rule_for(self, c):
        L, F, kind = plain(c["label"]), self.f, c["kind"]
        ref = c["ref"]
        fill = lambda v, *src: self.say("fill", ref=ref, value=str(v), source=list(src))
        pick = lambda v, *src: self.say("select", ref=ref, option=str(v), source=list(src))
        sel = lambda key: (lambda o: pick(o, key) if o else None)(N.option_for(F.get(key), c.get("options", []))) if F.get(key) else None
        if kind == "select" and re.match(r"banque", L):
            return sel("portail.banque")
        if kind == "select" and re.search(r"structure de depot|organisme destinataire|guichet de depot", L):
            return sel("portail.structure")
        if kind == "select" and re.search(r"pays de residence", L):
            return sel("portail.mre_pays")
        if kind == "select" and re.search(r"accompagnement|volet demande", L):
            return sel("portail.type_pact")
        if kind == "select" and re.search(r"nature du projet vert|^type de projet", L):
            return sel("portail.type_vert")
        if kind == "select" and re.search(r"nature de l investissement|investissement concerne", L):
            return sel("portail.nature_invest")
        if kind == "select" and re.search(r"type de contrat|nature du contrat", L):
            return sel("portail.type_contrat")
        if kind == "select" and re.search(r"tribunal|registre de commerce", L):
            return sel("portail.tribunal_rc")
        if re.search(r"carte consulaire", L):
            return fill(digits(F.get("portail.mre_carte")), "portail.mre_carte") if F.get("portail.mre_carte") else None
        if re.search(r"ratio", L):
            return fill(F.get("portail.ratio_dette"), "portail.ratio_dette") if F.get("portail.ratio_dette") else None
        if re.search(r"credit bancaire", L):
            return fill(digits(F.get("portail.credit_bancaire_mad")), "portail.credit_bancaire_mad") if F.get("portail.credit_bancaire_mad") else None
        if re.search(r"salaire", L):
            return fill(digits(F.get("portail.salaire_brut_mad")), "portail.salaire_brut_mad") if F.get("portail.salaire_brut_mad") else None
        if re.search(r"recrutements|salaries a recruter", L):
            k = "portail.nb_recrutements" if F.get("portail.nb_recrutements") else "projet.emplois_a_creer"
            v = F.get(k)
            return fill(digits(v), k) if v is not None and re.fullmatch(r"[1-9]|10", digits(v) or "x") else None
        if re.search(r"date de creation|immatriculation", L) and kind == "textbox":
            return fill(F.get("portail.date_creation"), "portail.date_creation") if F.get("portail.date_creation") else None
        if re.search(r"auto entrepreneur", L):
            return fill(F.get("portail.numero_ae"), "portail.numero_ae") if F.get("portail.numero_ae") else None
        if re.search(r"registre de commerce|\bn rc\b", L):
            return fill(digits(F.get("entreprise.rc")), "entreprise.rc") if F.get("entreprise.rc") else None
        if re.match(r"ice\b|numero ice", L):
            return fill(digits(F.get("entreprise.ice")), "entreprise.ice") if F.get("entreprise.ice") else None
        if re.search(r"effectif|employes a ce jour|salaries actuellement", L):
            v = F.get("entreprise.effectif")
            if v is not None and re.fullmatch(r"\d+", str(v).strip()):
                return fill(str(v).strip(), "entreprise.effectif")
            return fill("0", "entreprise.age_annees") if str(F.get("entreprise.age_annees")) == "0" else None
        if kind == "radio":
            if re.search(r"sexe|genre", L):
                want = "homme" if F.get("identite.sexe") == "M" else "femme"
                if L.endswith(want) and not c.get("checked"):
                    return self.say("set_checked", ref=ref, checked=True, source=["identite.sexe"])
            return None
        if re.fullmatch(r"nom( de famille| patronymique)?", L):
            return fill(F.get("identite.nom"), "identite.nom") if F.get("identite.nom") else None
        if L.startswith("prenom"):
            return fill(F.get("identite.prenom"), "identite.prenom")
        if re.search(r"\bcin\b|carte nationale", L):
            return fill(F.get("identite.cin"), "identite.cin")
        if re.search(r"naissance|\bne e le\b", L):
            d = date_forms(F.get("identite.date_naissance"))
            return fill(d[1], "identite.date_naissance") if d and d[0] == "day" else None
        if re.search(r"adresse (personnelle|de residence|du porteur)", L):
            return fill(F.get("identite.adresse"), "identite.adresse")
        if re.search(r"projet|realisation|localisation", L) and re.search(r"ville|lieu|localisation", L):
            return pick(F.get("projet.ville"), "projet.ville") if F.get("projet.ville") else None
        if re.fullmatch(r"ville( de (residence|domiciliation))?", L):
            return pick(F.get("identite.ville"), "identite.adresse") if F.get("identite.ville") else None
        if re.search(r"telephone|gsm", L):
            return fill(re.sub(r"\D", "", F.get("contact.telephone") or ""), "contact.telephone")
        if re.search(r"mail|courriel", L):
            return fill(F.get("contact.email"), "contact.email")
        if L in ("statut juridique", "forme juridique", "statut de l entreprise"):
            code, age = F.get("entreprise.statut_juridique"), F.get("entreprise.age_annees")
            if code == "auto_entrepreneur":
                return pick("Auto-entrepreneur", "entreprise.statut_juridique")
            if code == "personne_physique":
                return pick("Personne physique (entreprise individuelle)", "entreprise.statut_juridique")
            if code in ("sarl", "sa") and (age in (0, "0") or age is None):
                return pick("Société en cours de création", "entreprise.statut_juridique", "entreprise.age_annees")
            if code in ("sarl", "sa"):
                return pick("SARL ou SARL AU immatriculée", "entreprise.statut_juridique")
            return None
        if re.search(r"denomination envisagee|nom prevu|raison sociale", L):
            return fill(F.get("entreprise.nom"), "entreprise.nom")
        if re.search(r"forme (juridique )?(envisagee|prevue)", L):
            return pick({"sarl": "SARL", "sa": "SA"}.get(F.get("entreprise.statut_juridique"), "SARL"), "entreprise.statut_juridique")
        if re.search(r"secteur|domaine d activite", L):
            lab = SECTOR_LABELS.get(F.get("entreprise.secteur"))
            return pick(lab, "entreprise.secteur") if lab else None
        if re.search(r"chiffre d affaires|\bca\b", L):
            return fill(F.get("entreprise.ca_mad"), "entreprise.ca_mad") if F.get("entreprise.ca_mad") is not None else None
        if re.search(r"intitule|titre du projet|nom du projet", L):
            return fill(F.get("projet.intitule"), "projet.intitule")
        if re.search(r"description|presentation succincte|resume du projet", L):
            text = str(F.get("projet.description"))
            srcs = ["projet.description"]
            if len(text) < 80 and F.get("projet.probleme_besoin"):
                text += ". " + str(F.get("projet.probleme_besoin"))
                srcs.append("projet.probleme_besoin")
            if len(text) > 1500:
                cut = text[:1500]
                text = cut[: max(cut.rfind(". "), 0) + 1] or cut
            return fill(text, *srcs)
        if re.search(r"cout total|montant total|investissement total", L):
            return fill(F.get("financement.investissement_total_mad"), "financement.investissement_total_mad")
        if re.search(r"financement (demande|sollicite)|credit sollicite", L):
            return fill(F.get("financement.montant_demande_mad"), "financement.montant_demande_mad")
        if re.search(r"apport|fonds propres|autofinancement", L):
            return fill(F.get("financement.apport_personnel_mad"), "financement.apport_personnel_mad")
        if re.search(r"duree", L):
            return pick(f"{F.get('financement.duree_mois')} mois", "financement.duree_mois") if F.get("financement.duree_mois") else None
        if re.search(r"emplois", L):
            return fill(F.get("projet.emplois_a_creer"), "projet.emplois_a_creer")
        if re.search(r"demarrage|debut d activite|lancement", L):
            d = date_forms(F.get("projet.date_demarrage"))
            if not d:
                return None
            val = d[1] if d[0] == "day" else f"01/{d[1][0]:02d}/{d[1][1]}"
            return fill(val, "projet.date_demarrage")
        return None

    # ---------------------------------------------------------------- declarations and documents
    def plan_declarations(self, s, ctl, by_label):
        if any(c["kind"] == "image" for c in ctl):          # the verification image is showing: only the person can go on
            return [self.say("hand_to_human", reason="Vérification « Je ne suis pas un robot » : seule une personne peut la résoudre.")]
        acts = []
        boxes = [c for c in ctl if c["kind"] == "checkbox" and c["id"] != "robot"]
        if any(not c.get("checked") for c in boxes) and not self.f.consent and not self.interactive:
            return [{"tool": "_missing", "args": {"label": "Votre accord pour les déclarations sur l'honneur", "kind": "confirm", "options": [], "hint": ""}},
                    self.say("finish", outcome="needs_info", summary="Votre accord est nécessaire pour cocher les déclarations.")]
        if any(not c.get("checked") for c in boxes) and not self.f.consent:
            acts.append(self.say("ask_user", question="Je dois cocher les déclarations (attestation sur l'honneur, conditions générales) en votre nom. Confirmez-vous ?", kind="confirm"))
        for c in boxes:
            if not c.get("checked"):
                acts.append(self.say("set_checked", ref=c["ref"], checked=True))
        robot = next((c for c in ctl if c["id"] == "robot"), None)
        if robot and not robot.get("checked"):
            acts.append(self.say("set_checked", ref=robot["ref"], checked=True))
            acts.append({"tool": "_maybe_handoff", "args": {}})
        nav = by_label(r"suivant")
        return acts + ([self.say("click", ref=nav["ref"])] if nav else [])

    def plan_documents(self, s, ctl, by_label):
        acts, gaps = [], []
        for c in ctl:
            if c["kind"] != "file" or (c.get("status") or "").startswith("Reçu"):
                continue
            doc = next((d for rx, d in DOC_RULES if re.search(rx, plain(c["label"]))), None)
            required = "Obligatoire" in (c.get("badge") or "")
            if doc is None:
                if required and not self.interactive:
                    gaps.append(c)
                elif required:
                    acts.append(self.say("ask_user", question=f"Quel fichier dois-je joindre pour « {c['label']} » ?", kind="file", document=f"slot_{c['ref']}"))
                    acts.append(self.say("upload", ref=c["ref"], document=f"slot_{c['ref']}"))
                continue
            avail = self.f.files.get(doc, (None, None, False))[2]
            if not avail and not required:
                continue
            if not avail and not self.interactive:
                gaps.append(c)
                continue
            if not avail:
                acts.append(self.say("ask_user", question=f"Il me manque : {c['label']}. Indiquez le chemin du fichier à joindre.", kind="file", document=doc))
            acts.append(self.say("upload", ref=c["ref"], document=doc, **({"upload_name": re.sub(r"[^A-Za-z0-9._-]", "_", self.f.files[doc][0] or doc)} if self.f.files.get(doc, (None,))[0] and not re.fullmatch(r"[A-Za-z0-9._-]+", self.f.files[doc][0]) else {})))
        nav = by_label(r"suivant")
        if gaps:                                        # a required document nobody gave: the portal would refuse the page, so stop here and say which
            return acts + [{"tool": "_missing", "args": {"label": g["label"], "kind": "file", "options": [], "hint": ""}} for g in gaps] + [
                self.say("finish", outcome="needs_info", summary="Pièce(s) obligatoire(s) à joindre : " + ", ".join(g["label"] for g in gaps)[:220])]
        return acts + ([self.say("click", ref=nav["ref"])] if nav else [])


class _RuleRunner:
    """Wraps RulePolicy: a question that needs the answer typed into a control (marker 'then'), and the robot hand-off decision."""

    def __init__(self, rp):
        self.rp, self.then, self.tb = rp, None, None

    def bind(self, tb):
        self.rp.bind(tb)
        self.tb = tb

    def next(self, obs):
        if self.then is not None:
            c, self.then = self.then, None
            if obs and obs.get("ok") and obs.get("fact_key"):
                tool = "select" if c["kind"] == "select" else "fill"
                return {"tool": tool, "args": {"ref": c["ref"], ("option" if tool == "select" else "value"): obs["answer"], "source": [obs["fact_key"]]}}
            self.rp.queue = []                      # no answer: plan again from the page (it will stop after a few tries)
        first = True
        while True:
            a = self.rp.next(obs if first else None)
            first = False
            if a is None:
                return None
            if a["tool"] == "_missing":
                self.tb.call("report_missing", a["args"])
                continue
            if a["tool"] == "_maybe_handoff":
                snap = self.tb.portal.snapshot()
                self.tb.snap = snap
                if any(c["kind"] == "image" for c in snap["controls"]):
                    return {"tool": "hand_to_human", "args": {"reason": "Vérification « Je ne suis pas un robot » : seule une personne peut la résoudre."}}
                continue
            if "then" in a:
                self.then = a["then"]
                a = {"tool": a["tool"], "args": a["args"]}
            return a


def rule_policy(facts, program="intelaka", interactive=False):
    return _RuleRunner(RulePolicy(facts, program, interactive))


# =============================================================== the model
SYSTEM = """You are the submission agent of FundPilot. You fill in an online funding-application form on the user's behalf, using ONLY the tools you are given.
Rules you must follow:
1. You only point at controls (their reference, like r7). The program types the values, chooses the options and the files from the user's record. You never see a value and never give one. In 'source', name the fact the control asks for (list_facts).
2. Work page by page: read the page, fill every required control, then click the Next/Continue button. Read the ERROR texts. The page language is French.
3. If the program refuses a proposal, do not insist: try another control or another fact, or report the control.
4. Pick the programme whose description matches the funding the user asked for (it is given below).
5. Declarations (attestation, conditions) are made in the user's name: ask the user first (ask_user on the box) and tick them only if they agree.
6. The 'I am not a robot' check is for the person: tick the box, and if a verification image appears, call hand_to_human. Never type in the verification field.
7. If a required document or value is not available, ask the user for it (ask_user on the control).
8. The final Submit button asks the user for approval by itself. After the receipt page shows, call finish with outcome 'submitted'.
9. Use as few tool calls as possible: fill several fields of a page in a row, without reading the page again in between, unless a page just changed.
""" + REGLE_SYSTEME + """
Be brief: you do not need to explain, just call tools."""

UNATTENDED_RULES = """5. Declarations (attestation, conditions) are ticked only if the user agreed (the intro says so). If not, report_missing on the box and finish with needs_info.
7. If a required document is not available, or a required control has no fact that fills it, call report_missing on it, go on with the other controls, and NEVER click the final Submit while anything is missing: call finish with outcome needs_info instead.
10. You cannot ask the user anything during the run: there is no ask_user tool. Everything the user could give was collected before you started."""


class ReponseSuspecte(Exception):
    """The model's own answer carries a planted instruction."""


def _upper(node):
    if isinstance(node, dict):
        return {k: (v.upper() if k == "type" and isinstance(v, str) else _upper(v)) for k, v in node.items()}
    if isinstance(node, list):
        return [_upper(x) for x in node]
    return node


class GeminiPolicy:
    acteur = "modele"

    def __init__(self, facts, program_text, key=None, model=None, transport=None, min_interval=None, max_history_pages=1, interactive=False):
        from rag import gemini
        self.g = gemini
        self.key = gemini.api_key(key)
        self.model = model or os.environ.get("AGENT_MODEL") or gemini.MODEL
        self.transport = transport or (lambda path, body: gemini._post(path, body, self.key, timeout=90))
        self.min_interval = (float(os.environ.get("AGENT_MIN_INTERVAL", "4.5")) / max(1, len(gemini.api_keys()))) if min_interval is None else min_interval
        self.facts, self.program_text = facts, program_text
        self.history, self.pending, self.last_call, self.nudges, self.calls = [], None, 0.0, 0, 0
        self.upper = False
        self.tb = None
        self.interactive = interactive
        self.specs = MODEL_SPECS if interactive else MODEL_UNATTENDED

    def system(self):
        if self.interactive:
            return SYSTEM
        lines = [ln for ln in SYSTEM.splitlines() if not ln.startswith(("5.", "7."))]
        i = next(n for n, ln in enumerate(lines) if ln.startswith("8."))
        r = UNATTENDED_RULES.splitlines()
        return "\n".join(lines[:i] + r[:2] + lines[i:-2] + r[2:] + lines[-2:])

    def bind(self, tb):
        self.tb = tb

    def _intro(self):
        facts = "\n".join(f"- {f['key']}: {f['description']}" for f in self.facts.listing())
        docs = "\n".join(f"- {d['document']}: {d['title']} ({'available' if d['available'] else 'NOT available'})" for d in self.facts.doc_listing())
        return (f"Funding wanted: {self.program_text}\n\nFacts the program can type (you never see their values):\n{facts}\n\nDocuments:\n{docs}\n\n"
                "No account is needed. Only if the page is titled 'Connexion au guichet' (old demo site): facts 'portail.identifiant' and 'portail.code_acces'.\n"
                "Never ask for, or type, a password or a personal code: if the page wants one, call finish with cannot_continue.\n" +
                ("The user HAS agreed that you tick the declarations in their name.\n" if getattr(self.facts, "consent", False) else "The user has NOT agreed to the declarations.\n") +
                "\nThe first page description follows.")

    def _contents(self):
        """History with older tool results shortened: only the latest page text is kept in full."""
        out, last_page = [], max((i for i, c in enumerate(self.history) if c["role"] == "user" and any("functionResponse" in p and "page" in p["functionResponse"]["response"] for p in c["parts"])), default=-1)
        for i, c in enumerate(self.history):
            if c["role"] == "user" and i != last_page and i != len(self.history) - 1:
                parts = []
                for p in c["parts"]:
                    if "functionResponse" in p:
                        r = dict(p["functionResponse"]["response"])
                        if "page" in r:
                            r["page"] = "(older page omitted)"
                        parts.append({"functionResponse": {"name": p["functionResponse"]["name"], "response": r}})
                    else:
                        parts.append(p)
                out.append({"role": "user", "parts": parts})
            else:
                out.append(c)
        return out

    def next(self, obs):
        if not self.history:
            first = obs.get("page", "") if obs else ""
            self.history.append({"role": "user", "parts": [{"text": self._intro()}, {"text": bloc(first)}]})
        elif self.pending:
            self.history.append({"role": "user", "parts": [{"functionResponse": {"name": self.pending, "response": _trim(obs)}}]})
        wait = self.min_interval - (time.time() - self.last_call)
        if wait > 0:
            time.sleep(wait)
        decls = [dict(s) for s in self.specs]
        body = {"systemInstruction": {"parts": [{"text": self.system()}]}, "contents": self._contents(),
                "tools": [{"functionDeclarations": _upper(decls) if self.upper else decls}],
                "toolConfig": {"functionCallingConfig": {"mode": "ANY"}}, "generationConfig": {"temperature": 0, "maxOutputTokens": 1024}}
        try:
            out = self._call(body)
        finally:
            self.last_call = time.time()
        self.calls += 1
        cand = (out.get("candidates") or [{}])[0]
        content = cand.get("content") or {}
        calls = [p["functionCall"] for p in content.get("parts", []) if "functionCall" in p]
        if not calls:
            self._verifier(content)
            self.pending = None
            self.nudges += 1
            if self.nudges > 2:
                return None
            self.history.append({"role": "model", "parts": content.get("parts") or [{"text": "..."}]})
            self.history.append({"role": "user", "parts": [{"text": "Call one of the tools."}]})
            return {"tool": "read_page", "args": {}}
        self._verifier(content)
        fc = calls[0]
        self.history.append({"role": "model", "parts": content["parts"]})   # echoed back whole (it may carry thought signatures)
        self.pending = fc["name"]
        return {"tool": fc["name"], "args": fc.get("args") or {}}

    def _verifier(self, content):
        """The answer is untrusted too: an order in it (copied from a page, for example) sets the model aside."""
        dit = " ".join([p.get("text") or "" for p in content.get("parts", []) if isinstance(p.get("text"), str)]
                       + [json.dumps(p["functionCall"], ensure_ascii=False) for p in content.get("parts", []) if "functionCall" in p])
        motifs = detecter(dit)
        if motifs:
            if self.tb:
                self.tb.suspecter("réponse du modèle", motifs, "modele")
            raise ReponseSuspecte("réponse du modèle suspecte")

    def _envoyer(self, m, body):
        """One request, counted BEFORE it leaves (plafonds.py) and written down without its content: model, duration, tokens."""
        estime = len(json.dumps(body, ensure_ascii=False)) // 4
        if self.tb is None:
            return self.transport(f"models/{m}:generateContent", body)
        self.tb.compteur.avant_appel(estime)
        self.tb.noter("appel_modele", m, "engage", "modele")
        t0 = time.monotonic()
        try:
            out = self.transport(f"models/{m}:generateContent", body)
        except Exception as e:
            http = re.match(r"HTTP (\d{3})", str(e))
            self.tb.noter("appel_modele", m, "echec", "modele", duree_ms=round((time.monotonic() - t0) * 1000), erreur="HTTP " + http[1] if http else type(e).__name__)
            raise
        n = (out.get("usageMetadata") or {}).get("totalTokenCount")
        jetons = n if isinstance(n, int) and n > 0 else estime
        self.tb.compteur.apres_appel(jetons)
        self.tb.noter("appel_modele", m, "ok", "modele", duree_ms=round((time.monotonic() - t0) * 1000), jetons=jetons)
        return out

    def _call(self, body):
        models = [self.model] + [m for m in getattr(self.g, "FALLBACKS", []) if m != self.model]
        last = None
        for m in models:
            try:
                return self._envoyer(m, body)
            except self.g.GeminiError as e:
                last = e
                if "HTTP 400" in str(e) and not self.upper and "type" in str(e).lower():
                    self.upper = True
                    body["tools"] = [{"functionDeclarations": _upper([dict(s) for s in self.specs])}]
                    try:
                        return self._envoyer(m, body)
                    except self.g.GeminiError as e2:
                        last = e2
                if not str(e).startswith(getattr(self.g, "OVERLOADED", "\0overloaded")):
                    raise
        raise last


class FailoverPolicy:
    """The model first; when it fails (quota, overload, no network) the rules take over from the page as it stands, so a quota never stops a submission
    the rules can do. The rules need nothing from the model's history: they read the page again."""

    def __init__(self, primary, fallback, on_switch=None):
        self.primary, self.fallback, self.on_switch = primary, fallback, on_switch
        self.cur, self.switched, self.reason = primary, False, ""

    def bind(self, tb):
        for p in (self.primary, self.fallback):
            if hasattr(p, "bind"):
                p.bind(tb)

    @property
    def calls(self):
        return getattr(self.primary, "calls", 0)

    @property
    def acteur(self):
        return getattr(self.cur, "acteur", "code")

    def basculer(self, raison):
        """Set the model aside for the rest of the run. -> True when it was still in charge."""
        if self.cur is not self.primary:
            return False
        self.cur, self.switched, self.reason = self.fallback, True, raison
        if self.on_switch:
            self.on_switch(raison)
        return True

    def next(self, obs):
        if self.cur is self.primary:
            try:
                return self.primary.next(obs)
            except ErreurJournal:
                raise                                    # no trace, no action: the rules may not act either
            except Exception as e:                       # GeminiError, timeout, connection lost, suspicious answer
                self.basculer(str(e)[:200])
                obs = None
        return self.fallback.next(obs)


def _trim(obs):
    obs = dict(obs or {})
    for k, v in list(obs.items()):
        if isinstance(v, str) and len(v) > 6000:
            obs[k] = v = v[:6000] + " ...(cut)"
        if k in ("page", "error", "note") and isinstance(v, str):
            obs[k] = bloc(v)
    return obs