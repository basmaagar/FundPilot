"""Run the submission agent on the demo portal.

    python -m submitter.run --url http://localhost:8800/index.html --program intelaka --policy rules --headed
    python -m submitter.run --url https://basmaagar.github.io/guichet-demo/ --policy gemini --headed

It uses the FICTIONAL sample dossier (Savonnerie Argan Test). Without --headed the browser is hidden (the robot check then needs --headed: a
person must solve it). Before the final submit it asks you. The portal stores nothing and sends nothing."""
import argparse
import json
import os
import sys

from .agent import run_agent
from .browser import Portal
from . import needs as N
from .facts import build_facts
from .policy import FailoverPolicy, GeminiPolicy, rule_policy

PROGRAM_TEXT = {
    "intelaka": "Intelaka: a bank loan for a young entrepreneur's start-up, with a public guarantee (the portal calls it 'prêt bancaire pour jeunes entrepreneurs').",
    "damane_express": "Damane Express: a public guarantee on a bank credit that the bank already agreed in principle (the portal calls it 'garantie de prêt express').",
    "ilayki_invest": "Ilayki Invest: an investment loan for women-led companies (the portal calls it 'prêt d'investissement pour entreprises dirigées par des femmes').",
    "indh_entrepreneurship": "INDH entrepreneurship: a small grant from the local authority (the portal calls it 'subvention locale pour micro-activités').",
    "tech_start": "Tech Start: a grant for innovative start-ups filed through an accredited structure (the portal calls it 'subvention pour projets innovants').",
    "charte_tpme": "Investment charter for very small and medium businesses: an investment premium (the portal calls it 'prime à l'investissement des TPME').",
    "tech_boost": "Tech Boost: an honour loan for technology companies (the portal calls it 'prêt d'honneur pour entreprises technologiques').",
    "mdm_invest": "MDM Invest: an investment premium for Moroccans living abroad (the portal calls it 'prime à l'investissement pour Marocains résidant à l'étranger').",
    "pact_maroc_pme": "Pact Maroc PME: a consulting subsidy for established SMEs (the portal calls it 'subvention de conseil pour PME').",
    "tahfiz_anapec": "Tahfiz: a hiring incentive (the portal calls it 'incitation à l'embauche'); it has no financing plan.",
    "capaccess": "CapAccess: a joint bank and public-fund credit for established companies (the portal calls it 'crédit conjoint pour entreprises établies').",
    "start_tpe": "Start TPE: an honour loan tied to a small bank credit (the portal calls it 'prêt d'honneur pour très petites entreprises').",
    "green_invest": "Green Invest: a loan for green-energy projects (the portal calls it 'prêt pour projets d'énergie verte').",
    "istitmar_tpe": "Istitmar TPE: an investment premium for very small industrial companies (the portal calls it 'prime industrielle TPE').",
    "istitmar_pme": "Istitmar PME: an investment premium for small and medium industrial companies (the portal calls it 'prime industrielle PME').",
}
PROGRAMS = list(PROGRAM_TEXT)


def sample_record(program="intelaka"):
    """The fictional record, with the amount asked capped at the programme's ceiling (what a real applicant would do)."""
    from dossier import sample as S
    from kb import eligibility as elig
    rec = dict(S.SAMPLE_RECORD)
    prog = next(p for p in elig.load_kb()["programs"] if p["id"] == program)
    cap = prog.get("funding_max_mdh")
    inv = sum(int(i.get("amount_mad", 0)) for i in rec.get("investment_items") or []) + int(rec.get("working_capital_mad") or 0)
    ask = int(rec.get("amount_requested_mad") or 0)
    if cap and ask > cap * 1_000_000:
        ask = int(cap * 1_000_000)
        rec["amount_requested_mad"] = ask
        rec["own_contribution_mad"] = inv - ask
    return rec


def sample_files(program="intelaka"):
    """The documents FundPilot builds for this programme (the ones its portal form asks for and the builders can make)."""
    from dossier import agent as dag, sample as S, templates
    from kb import documents as kdocs, eligibility as elig
    prog = next(p for p in elig.load_kb()["programs"] if p["id"] == program)
    ids = [d["id"] for d in kdocs.resolve(prog, S.SAMPLE_PROFILE) if d["id"] in templates.FILENAMES]
    d = dag.Dossier(ids, sample_record(program))
    out = dag.build_all(d, prog, S.SAMPLE_IDENTITY, S.SAMPLE_PROFILE)["files"]
    return {i: (templates.FILENAMES[i] + ".docx", out[templates.FILENAMES[i] + ".docx"]) for i in ids if templates.FILENAMES[i] + ".docx" in out}


def run_submission(url, identity, profile, record, files, *, policy="rules", program="intelaka", headed=False, approve=None, ask=None,
                   human=None, login=("demo@guichet-demo.example", "000000"), max_steps=None, key=None, on_event=None, answers=None, consent=False, on_portal=None):
    facts = build_facts(identity, profile, record, files)
    interactive = ask is not None
    # compte fictif de l'ancien site de démonstration ; à supprimer quand le site sans connexion est en ligne (secrets_interdits.py)
    facts.add("portail.identifiant", "Adresse e-mail du compte du portail", login[0])
    facts.add("portail.code_acces", "Code d'accès du compte du portail", login[1])
    N.apply(facts, answers, consent)
    if policy == "gemini":
        pol = GeminiPolicy(facts, PROGRAM_TEXT.get(program, program), key=key, interactive=interactive)
        if not pol.key:
            raise RuntimeError("No Gemini API key: put GEMINI_API_KEY in .env, or use --policy rules")
        pol = FailoverPolicy(pol, rule_policy(facts, program, interactive))
    else:
        pol = rule_policy(facts, program, interactive)
    with Portal(url, headed=headed, approve=approve) as portal:
        if on_portal:
            on_portal(portal)
        res = run_agent(pol, portal, facts, ask=ask, human=human, max_steps=max_steps, on_event=on_event, program=program)
    res["repli"] = getattr(pol, "switched", False)            # the rules finished the run instead of the model
    res["model_calls"] = getattr(pol, "calls", 0)
    return res


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", required=True)
    ap.add_argument("--program", default="intelaka", choices=PROGRAMS)
    ap.add_argument("--policy", default="rules", choices=["rules", "gemini"])
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--yes", action="store_true", help="approve the final submit without asking (demo portal only)")
    ap.add_argument("--max-steps", type=int, default=None, help="lower the number of steps (FUNDPILOT_MAX_ETAPES, 90 by default)")
    a = ap.parse_args()
    from dossier import sample as S

    def approve(summary):
        if a.yes:
            return True
        t = porte[0].transmis()
        print("\n--- CE QUI SERA TRANSMIS ---")
        for x in t["liste"]:
            print(f"  {x['page']} | {x['libelle']} : {x['valeur']}" + (" (champ caché)" if x["cache"] else "") + (f" ({x['taille']} octets)" if x["nature"] == "piece" else ""))
        for x in t["ecarts"]:
            print(f"  ATTENTION, affiché par le portail mais saisi par personne | {x['libelle']} : {x['valeur']}")
        return input("Soumettre au portail de démonstration ? [o/N] ").strip().lower() in ("o", "oui", "y", "yes")

    def ask(question, kind, options, document):
        print("\n[Question de l'agent] " + question)
        if kind == "confirm":
            return input("[o/N] ").strip().lower() in ("o", "oui", "y", "yes")
        if options:
            real = [o for o in options if o and not o.strip().startswith(("—", "-"))]
            for i, o in enumerate(real, 1):
                print(f"   {i}. {o}")
            while True:
                r = input("Numéro ou texte > ").strip()
                if r.isdigit() and 1 <= int(r) <= len(real):
                    return real[int(r) - 1]
                if r:
                    return r
        if kind == "file":
            import os
            while True:
                r = input("Chemin complet d'un fichier PDF ou Word (Entrée = abandonner) > ").strip().strip('"')
                if not r:
                    return ""
                if os.path.isdir(r):
                    print("   C'est un dossier, pas un fichier. Ajoutez le nom du fichier avec son extension (ex. ...\\cin.pdf).")
                elif not os.path.isfile(r):
                    print("   Fichier introuvable. Astuce : dans l'Explorateur, Maj + clic droit sur le fichier > « Copier en tant que chemin ».")
                elif not r.lower().endswith((".pdf", ".docx")):
                    print("   Le portail n'accepte que .pdf ou .docx.")
                else:
                    return r
        while True:
            r = input("> ").strip()
            if r:
                return r

    def show(e):
        print(f"  {e['i']:>3}  {e['tool']:<14} {'ok ' if e['ok'] else 'ERR'} {e.get('label') or ''} {e.get('error') or ''}")

    files, porte = sample_files(a.program), []
    res = run_submission(a.url, S.SAMPLE_IDENTITY, S.SAMPLE_PROFILE, sample_record(a.program), files, policy=a.policy, program=a.program,
                         headed=a.headed, approve=approve, ask=ask, max_steps=a.max_steps, on_event=show, on_portal=porte.append)
    res.pop("events")
    res.pop("trace")
    print("\n" + json.dumps(res, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()