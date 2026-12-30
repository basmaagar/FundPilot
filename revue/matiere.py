"""Ce que la revue lit : les documents construits, leurs textes révisables, les calculs de finance.py et la fiche du programme.

Un « texte révisable » est un passage rédigé d'un document. Les tableaux et les montants n'en sont pas : personne ne les réécrit. Trois textes
n'existent pas dans les documents d'origine (vides) : le commentaire du plan de financement, la liste des pièces et la lecture des prévisions."""
from dossier import agent as dag
from dossier import cv as cvmod
from dossier import fields as F
from dossier import templates
from dossier.finance import fmt
from kb import eligibility as elig
from kb.goal import kbtext

DOCS = {"business_plan": ("resume", "projet", "marche", "strategie", "organisation", "risques", "financement", "pieces"),
        "financial_forecasts": ("commentaire",), "cv_promoters": ("profil",)}
NOMS = {"business_plan": "Business plan", "financial_forecasts": "Prévisions financières", "cv_promoters": "CV du porteur de projet"}
TITRES = {"resume": "Résumé exécutif", "projet": "Le projet et son offre", "marche": "Marché, clients et concurrence", "strategie": "Stratégie commerciale",
          "organisation": "Organisation et moyens humains", "risques": "Analyse des risques", "financement": "Commentaire du plan de financement",
          "pieces": "Pièces à joindre", "commentaire": "Lecture des prévisions", "profil": "Profil"}
DOC_DE = {s: d for d, ss in DOCS.items() for s in ss}
# les réponses de la fiche qui décrivent le projet : ni identité, ni coordonnées, ni nom d'entreprise, ni identifiant (liste blanche)
PROJET = ("project_title", "city", "sector", "legal_form", "project_summary", "need_problem", "offer", "target_customers", "competitors", "competitive_advantage", "sales_channels",
          "marketing_plan", "market_notes", "premises", "team_description", "company_history", "risks", "traction", "esg_practices", "jobs_to_create", "start_date", "employees_current")
PROFIL = ("legal_status", "company_age_years", "sector", "annual_turnover_mdh", "turnover_band", "purpose", "stage", "province")


def mad(x):
    return fmt(x) + " MAD"


class Matiere:
    def __init__(self, ctx, doc_ids, pieces=()):
        """ctx : le contexte des documents construits (dossier/templates.make_context, avec les textes rédigés dans ctx["narr"])."""
        self.ctx, self.fc, self.rec, self.programme, self.profil = ctx, ctx["forecast"], ctx["record"], ctx["program"], ctx["profile"]
        self.docs = [d for d in DOCS if d in doc_ids]
        self.pieces = [dict(p) for p in pieces]              # {id, label, required, provided}
        narr = ctx["narr"]
        tous = {**{s: templates.section(ctx, s) for s in DOCS["business_plan"][:6]}, **{s: narr.get(s, "") for s in ("financement", "pieces", "commentaire")},
                "profil": cvmod.get(ctx)["profile"]}
        self.origine = {s: tous[s] for d in self.docs for s in DOCS[d]}
        self._rendus = {}

    # ---------------------------------------------------------------- documents
    def rendu(self, doc, textes):
        """Le texte du document Word, tel qu'il sortirait avec ces textes : c'est lui qui est noté."""
        cle = (doc, *(textes[s] for s in DOCS[doc]))
        if cle not in self._rendus:
            ctx = dag.contexte_revise(self.ctx, {s: textes[s] for s in DOCS[doc]})
            self._rendus[cle] = dag._docx_text(templates.build(doc, ctx).to_bytes())
        return self._rendus[cle]

    # ---------------------------------------------------------------- outils de lecture du Rédacteur
    def lire_profil(self):
        """Le profil réduit et ce que la personne a écrit de son projet, une ligne par information."""
        formels = self.ctx.get("formal") or {}
        out = [f"{kbtext('fields', k, 'fr')} : {self._valeur(k, self.profil[k])}" for k in PROFIL if self.profil.get(k) not in (None, "", [])]
        for k in PROJET:
            if F.has(self.rec, k):
                out.append(f"{F.BY_KEY[k]['label']} : {formels.get(k) or self.rec[k]}")
                if formels.get(k) and str(self.rec[k]) != formels[k]:
                    out.append(f"{F.BY_KEY[k]['label']}, tel qu'écrit : {self.rec[k]}")
        cv = cvmod.get(self.ctx)
        out += [f"Expérience : {', '.join(x for x in (e['title'], e.get('org'), e.get('period'), *(e.get('missions') or [])) if x)}" for e in cv["experiences"]]
        out += [f"Formation : {', '.join(x for x in (e['degree'], e.get('school'), e.get('year')) if x)}" for e in cv["education"]]
        out += [f"{lab} : {', '.join(v)}" for lab, v in (("Compétences", cv["skills"]), ("Outils", cv["tools"]), ("Réalisations", cv["achievements"])) if v]
        return out

    @staticmethod
    def _valeur(k, v):
        if k == "legal_status":
            return templates.LEGAL.get(v, v)
        return mad(v * 1_000_000) if k.endswith("_mdh") else str(v).replace("_", " ")

    def lire_calculs(self):
        """Les chiffres de finance.py, déjà mis en forme : le modèle les recopie, il n'en calcule aucun."""
        c, r = self.fc, self.fc["rows"]
        out = [f"Besoin total : {mad(c['uses_total'])}", f"Investissements : {mad(c['investment_total'])}", f"Besoin en fonds de roulement : {mad(c['working_capital'])}",
               f"Apport personnel : {mad(c['own'])}", f"Crédit demandé : {mad(c['loan'])}", f"Autres financements : {mad(c['other'])}"]
        if c["own_share_pct"] is not None:
            out += [f"Part de l'apport dans le besoin : {fmt(c['own_share_pct'], 1)} %", f"Part du crédit dans le besoin : {fmt(c['loan_share_pct'], 1)} %"]
        if c["loan"]:
            out += [f"Durée du crédit : {c['months']} mois", f"Taux annuel du crédit : {fmt(c['rate_pct'], 2)} %", f"Mensualité du crédit (simulation) : {mad(c['monthly_payment'])}"]
        for a in (1, 2, 3):
            out.append(f"Année {a} : chiffre d'affaires {mad(r[a - 1]['revenue'])}, résultat net {mad(r[a - 1]['net_income'])}, trésorerie de fin d'année {mad(r[a - 1]['cash_end'])}")
        if c["breakeven_revenue_year1"]:
            out.append(f"Seuil de rentabilité de l'année 1 : {mad(c['breakeven_revenue_year1'])}")
        if r[0]["dscr"] is not None:
            out.append(f"Couverture de la dette, année 1 : {fmt(r[0]['dscr'], 2)}")
        out.append(f"Investissement récupéré : année {c['payback_year']}" if c["payback_year"] else "Investissement récupéré : au-delà de 5 ans")
        out += [f"Poste d'investissement : {i['label']}, {mad(i['amount_mad'])}" for i in self.rec.get("investment_items") or []]
        out += [f"Pièce prévue par la fiche : {p['label']}" for p in self.pieces]
        return out

    # ---------------------------------------------------------------- la fiche face au dossier
    def faits(self):
        """Le profil complété par les chiffres du dossier, pour comparer aux règles chiffrées de la fiche. Ne change aucun verdict d'éligibilité."""
        p, c = dict(self.profil), self.fc
        if c["uses_total"]:
            p.update(project_cost_mdh=c["uses_total"] / 1e6, own_contribution_pct=c["own_share_pct"])
        if c["loan"]:
            p["amount_needed_mdh"] = c["loan"] / 1e6
        if F.has(self.rec, "jobs_to_create"):
            p.setdefault("planned_stable_jobs", self.rec["jobs_to_create"])
        return p

    def regles(self):
        """[(règle, texte français, vrai | faux | None)] ; None : le dossier ne permet pas de le dire."""
        p = elig.derive(self.faits())
        return [(r, kbtext("rules", r["text"], "fr"), elig.node(r, p)) for r in self.programme["eligibility_rules"]]

    def apport_exige(self):
        """La règle de la fiche sur l'apport personnel, s'il y en a une."""
        return next((r for r in self.programme["eligibility_rules"] if any(c["field"] == "own_contribution_pct" for c in elig.leaves(r))), None)

    def plafond_credit(self):
        """Le montant maximal de la fiche, en MAD, quand c'est un crédit. Pour une prime, le plafond borne l'aide, pas la demande."""
        m = self.programme.get("funding_max_mdh")
        return m * 1e6 if m and self.programme["funding_type"] in ("loan", "guaranteed_loan") else None
