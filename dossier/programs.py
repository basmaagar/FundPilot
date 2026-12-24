"""Program-specific terms the documents quote (guarantee rates, commission, ceilings). They come from kb/programs.json `terms`
(reported by banks and the press, not confirmed by Tamwilcom): every document that uses them says so. test_dossier.py checks that
these values still appear in the KB text, so a KB change that contradicts them fails a test."""

TERMS = {
    "intelaka": {"name": "Damane Intelak", "guarantee_pct": 80, "guarantee_women_pct": 85, "women_or_mre_note": "entreprises dirigées par des femmes et entreprises promues par des MRE",
                 "commission": "La garantie est gratuite : aucune commission.", "ceiling_mdh": 1.2, "ceiling_text": "plafond de risque de 1,2 MDH par entreprise, tous concours confondus",
                 "kb_check": ["80%", "85%", "1.2 MDH"],
                 "notes": ["Frais de dossier gratuits et assurance décès-invalidité de 0,1 % HT du capital restant dû (guide bancaire BMCI sur Intelaka).",
                           "Sûretés demandées uniquement sur les composantes du projet (même guide)."],
                 "advice": "Le parcours Intelaka recommande de faire valider l'étude de marché et le business plan par une structure d'accompagnement (expert-comptable, CRI, ANAPEC) avant le dépôt à la banque."},
    "damane_express": {"name": "Damane Express", "guarantee_pct": 75, "guarantee_women_pct": 80, "women_or_mre_note": "entreprises principalement promues ou dirigées par des femmes",
                       "commission": "Commission de 0,5 % HT pour les crédits à court terme (12 mois ou moins) ; 1,5 % HT forfaitaire pour les crédits à moyen et long terme ; minimum 200 DH HT par opération.",
                       "ceiling_mdh": 2.0, "ceiling_text": "plafond de risque de 2 MDH par entreprise et par établissement prêteur",
                       "kb_check": ["75%", "80%", "2 MDH", "0.5%", "1.5%", "200 DH"]},
}


def guarantee(program_id, loan_mad, months, women_led=False):
    """Indicative guaranteed amount and commission. Returns None for a program with no terms here."""
    t = TERMS.get(program_id)
    if not t:
        return None
    pct = t["guarantee_women_pct"] if women_led else t["guarantee_pct"]
    out = {"program": t["name"], "pct": pct, "guaranteed_mad": loan_mad * pct / 100, "commission_text": t["commission"], "ceiling_text": t["ceiling_text"],
           "ceiling_mad": t["ceiling_mdh"] * 1_000_000, "over_ceiling": loan_mad > t["ceiling_mdh"] * 1_000_000}
    if program_id == "damane_express":
        rate = 0.5 if months <= 12 else 1.5
        out["commission_mad"] = max(loan_mad * rate / 100, 200)
    else:
        out["commission_mad"] = 0.0
    return out