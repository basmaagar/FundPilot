"""Libellés français du formulaire de profil et du chat (les valeurs internes restent celles du moteur de règles ; seul ce que la personne lit est traduit).
Aucune dépendance : importé par agents.schema et par ui.labels."""
GROUP = {"About you": "Vous", "Your business": "Votre entreprise", "Your project": "Votre projet"}
FORM = {
    "age": "Âge", "sex": "Sexe", "employment_status": "Situation actuelle",
    "residence_abroad": "Vous vivez à l'étranger (Marocain résidant à l'étranger)",
    "returned_resident": "Marocain revenu s'installer définitivement au Maroc",
    "has_received_public_support": "Soutien public déjà reçu", "priority_groups": "Groupes prioritaires",
    "legal_status": "Statut juridique", "company_age_years": "Âge de l'entreprise (années, 0 si non créée)",
    "company_creation_year": "Année de création", "sector": "Secteur", "province": "Province ou préfecture du projet",
    "annual_turnover_mdh": "Chiffre d'affaires annuel (MAD)",
    "turnover_band": "Ou une tranche de chiffre d'affaires, si vous n'avez pas le montant exact", "employees": "Salariés aujourd'hui", "cnss_registered": "Déclarée à la CNSS",
    "women_majority_capital": "Les femmes détiennent la majorité du capital", "woman_manager": "Une femme dirige l'entreprise",
    "large_company_capital_pct": "Capital détenu par une entreprise de plus de 200 MDH de chiffre d'affaires (%)",
    "has_public_shareholder": "Un organisme ou une entreprise publique est actionnaire",
    "debt_ratio": "Ratio d'endettement (dettes / fonds propres) avant le nouveau crédit",
    "is_innovative_startup": "Startup innovante", "stage": "Stade du projet", "has_patent": "Détient un brevet",
    "purpose": "À quoi sert l'argent", "project_cost_mdh": "Coût total du projet (MAD)",
    "amount_needed_mdh": "Montant à emprunter ou recevoir (MAD)", "own_contribution_pct": "Votre apport en fonds propres (% du plan de financement, facultatif)",
    "planned_stable_jobs": "Emplois stables que vous prévoyez de créer"}
OPT = {
    "sex": {"F": "Femme", "M": "Homme"},
    "employment_status": {"employed": "Salarié(e)", "student": "Étudiant(e)", "unemployed": "Sans emploi", "self_employed": "Indépendant(e)"},
    "priority_groups": {"rural": "Zone rurale", "young_woman": "Jeune femme", "no_diploma": "Sans diplôme", "disability": "Handicap",
                        "neet": "Ni en emploi ni en études"},
    "legal_status": {"none_yet": "Pas encore créée", "auto_entrepreneur": "Auto-entrepreneur",
                     "personne_physique": "Personne physique (entreprise individuelle)", "sarl": "SARL", "sa": "SA",
                     "cooperative": "Coopérative", "association": "Association", "other": "Autre"},
    "turnover_band": {"lt_1": "Moins de 1 MDH", "1_10": "De 1 à 10 MDH", "10_200": "De 10 à 200 MDH", "200_500": "De 200 à 500 MDH", "gt_500": "Plus de 500 MDH"},
    "sector": {"real_estate": "Immobilier", "fishing_deep_sea": "Pêche hauturière", "agri_food": "Agriculture et agroalimentaire",
               "textile_leather": "Textile et cuir", "tourism": "Tourisme", "ict_digital": "Numérique et informatique",
               "energy_green": "Énergie et environnement", "health": "Santé", "education": "Éducation", "crafts": "Artisanat",
               "industry": "Industrie", "transport_logistics": "Transport et logistique", "other": "Autre"},
    "stage": {"idea": "Juste une idée", "poc_validated": "Concept validé", "prototype_mvp": "Prototype ou première version",
              "launched": "Déjà lancé", "growing": "En croissance"},
    "purpose": {"working_capital": "Fonds de roulement", "equipment": "Équipements et investissement", "expansion": "Développement",
                "creation": "Création d'entreprise", "consulting_support": "Conseil et accompagnement"},
}
PROVINCE_OTHER = "Other (not a listed province)"
VERDICT = {"eligible": "Éligible", "unknown": "À confirmer", "ineligible": "Non éligible"}


QUESTION = {
    "sector": "Dans quel secteur l'entreprise travaille-t-elle ?", "age": "Quel âge avez-vous ?", "sex": "Êtes-vous une femme ou un homme ?",
    "employment_status": "Quelle est votre situation aujourd'hui ?",
    "has_public_shareholder": "Un organisme public ou une entreprise publique est-il actionnaire ?",
    "has_received_public_support": "Avez-vous déjà reçu une aide publique pour un projet ?",
    "large_company_capital_pct": "Quelle part du capital (%) est détenue par une entreprise dont le chiffre d'affaires dépasse 200 MDH ?",
    "planned_stable_jobs": "Combien d'emplois stables le projet va-t-il créer ?",
    "residence_abroad": "Vivez-vous à l'étranger (Marocain résidant à l'étranger) ?",
    "returned_resident": "Êtes-vous revenu(e) vivre définitivement au Maroc ?",
    "province": "Dans quelle province ou préfecture le projet se déroulera-t-il ?",
    "debt_ratio": "Quel est votre ratio d'endettement avant ce crédit (dettes divisées par fonds propres) ?",
    "is_innovative_startup": "S'agit-il d'une startup technologique innovante ?", "stage": "Où en est le projet aujourd'hui ?",
    "has_patent": "Détenez-vous un brevet ?", "cnss_registered": "L'entreprise est-elle déclarée à la CNSS ?",
    "women_majority_capital": "Les femmes détiennent-elles la majorité du capital ?", "woman_manager": "L'entreprise est-elle dirigée par une femme ?",
    "priority_groups": "L'une de ces situations vous concerne-t-elle ? (plusieurs possibles)",
    "employees": "Combien de salariés l'entreprise compte-t-elle aujourd'hui ?", "company_creation_year": "En quelle année l'entreprise a-t-elle été créée ?",
    "legal_status": "Quel est le statut juridique de l'entreprise ?", "company_age_years": "Quel est l'âge de l'entreprise, en années (0 si elle n'est pas créée) ?",
    "annual_turnover_mdh": "Quel est le chiffre d'affaires annuel, en MAD (par exemple 1 500 000) ?",
    "turnover_band": "Dans quelle tranche se situe le chiffre d'affaires annuel ?", "purpose": "À quoi doit servir l'argent ?",
    "project_cost_mdh": "Quel est le coût total du projet, en MAD (par exemple 1 500 000) ?", "amount_needed_mdh": "Quel montant devez-vous emprunter ou recevoir, en MAD (par exemple 250 000) ?",
    "own_contribution_pct": "Quelle part du plan de financement (%) apportez-vous en fonds propres ?"}


def label(key, default=None):
    return FORM.get(key, default or key)


def option(key, value):
    if key == "province" and value == PROVINCE_OTHER:
        return "Autre (province non listée)"
    return OPT.get(key, {}).get(value, value)
