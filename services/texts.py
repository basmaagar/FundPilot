"""Libellés, champs du profil et fiche d'un programme, prêts à afficher. Les constantes sont celles de ui/views.py (un test garde les deux d'accord)."""
from agents import fr_labels as L
from agents import schema
from dossier import templates as dtpl
from kb import documents as kbdocs
from kb import eligibility as elig
from kb import financement as fin
from kb import goal as kgoal

from . import ServiceError

KB = elig.load_kb()
SOURCES = {s["id"]: s for s in KB["sources"]}
PROGS = {p["id"]: p for p in KB["programs"]}

VER = {"verified_official": ("Vérifié sur source officielle", "✅"), "partly_verified": ("Partiellement vérifié", "🟡"),
       "unconfirmed_on_operator_page": ("Non confirmé sur la page de l'organisme", "⚠️")}
RELIAB = {"official_operator": "site de l'organisme", "official_legal": "texte juridique", "official_government_portal": "portail gouvernemental",
          "official_regional": "organisme public régional", "official_regional_outdated": "organisme régional (ancienne édition)", "press": "presse",
          "partner_bank_brochure": "brochure d'une banque partenaire", "international_institution": "institution internationale",
          "unofficial_guide": "guide non officiel"}
DEADLINE = {"rolling": "au fil de l'eau", "unknown": "inconnue", "eligibility_window": "fenêtre d'éligibilité"}
VERDICT = {"eligible": ("Éligible", "✅"), "unknown": ("À confirmer", "❓"), "ineligible": ("Non éligible", "❌")}
TAG = {"official": "officiel", "partner_or_secondary": "rapporté", "typical": "usuel"}


def P(text):
    return kgoal.kbtext("programs", text, "fr")


def pname(pid):
    return PROGS[pid].get("name_fr") or PROGS[pid]["name"]


def has_dossier(pid, profile=None):
    """FundPilot sait-il rédiger au moins un document de ce programme ?"""
    return any(d["id"] in dtpl.BUILDERS for d in kbdocs.resolve(PROGS[pid], profile or {}))


def show_value(k, v):
    """Une valeur du profil, en français."""
    if isinstance(v, bool):
        return "oui" if v else "non"
    if isinstance(v, list):
        return ", ".join(str(L.option(k, x)) if isinstance(x, str) else str(x) for x in v)
    if schema.is_money(k) and isinstance(v, (int, float)):
        return schema.show_mad(v)
    if isinstance(v, float):
        return f"{v:g}".replace(".", ",") if abs(v) < 1e6 else f"{v:,.0f}".replace(",", " ")      # « 0 », « 2,5 », jamais « 0.0 »
    return str(L.option(k, v)) if isinstance(v, str) else str(v)


def shown_key(key):
    """Le nom d'un champ dans l'interface. Un montant y est toujours en MAD et son nom le dit (`..._mad`) ; les règles gardent `..._mdh`."""
    return key[:-4] + "_mad" if schema.is_money(key) else key


def form_groups(profile, only=None):
    """Le formulaire de profil : [{label, fields: [{key, label, kind, options, value}]}]. `only` : seulement ces champs."""
    groups = {}
    for key, label, kind, opts, group in schema.SPEC:
        if only is not None and key not in only:
            continue
        v = profile.get(key)
        if kind == "bool" and v is not None:
            v = v in (True, "yes", "Oui")
        money = schema.is_money(key)
        if money and v is not None:
            v = schema.to_mad(v)
        groups.setdefault(group, []).append({"key": shown_key(key), "unit": "mad" if money else None, "label": L.label(key, label), "kind": "int" if money else kind, "value": v,
                                             "options": [{"value": o, "label": L.option(key, o)} for o in opts or []]})
    return [{"label": L.GROUP.get(g, g), "fields": f} for g, f in groups.items()]


def clean_values(values, only=None):
    """Ce que rend le formulaire : les champs remplis et du bon type ; un champ vide est ignoré (il n'efface pas une réponse).
    Les montants arrivent en MAD, sous `..._mad`, et sont convertis ici ; un champ `..._mdh` venu de l'interface est ignoré, jamais pris pour l'un ou l'autre."""
    out, inside = {}, {shown_key(k): k for k in schema.BY_KEY}
    for k, v in (values or {}).items():
        k = inside.get(k)
        if k and schema.is_money(k) and v not in (None, ""):
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v < 1e15 or v != int(v):
                raise ServiceError(f"{L.label(k)} : indiquez un montant entier, en dirhams (par exemple 1 500 000).")
            v = schema.to_mdh(v)
        spec = schema.BY_KEY.get(k)
        if spec is None or (only is not None and k not in only) or v in (None, "", []):
            continue
        kind, opts = spec["kind"], spec["options"]
        if kind == "bool" and isinstance(v, bool):
            out[k] = "yes" if v else "no"
        elif kind in ("int", "float") and isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < 1e15:
            out[k] = int(v) if kind == "int" else float(v)
        elif kind == "enum" and v in opts:
            out[k] = v
        elif kind == "multi" and isinstance(v, list) and all(x in opts for x in v):
            out[k] = [x for x in opts if x in v]
    return out


def _rules(items):
    return [{"text": kgoal.kbtext("rules", it["text"], "fr"), "check": it.get("needs_check") or "",
             "needs": [kgoal.fieldname(n, "fr") for n in it.get("needs", [])]} for it in items]


def program_card(res, profile):
    """La fiche détaillée d'un programme évalué (mêmes rubriques que ui.views.program_card)."""
    prog = PROGS[res["program_id"]]
    ver = VER[prog["verification"]["status"]]
    c, dl = prog["contact"], prog["deadline"]
    return {"id": prog["id"], "name": prog.get("name_fr") or res["name"], "types": fin.badges(fin.types_of(prog)), "type_note": prog.get("type_note") or "",
            "duree": fin.duration_text(fin.duration_of(prog)), "credit": bool(set(fin.types_of(prog)) & set(fin.CREDITS)), "verdict": res["verdict"], "verdict_label": VERDICT[res["verdict"]][0],
            "verification": {"label": ver[0], "official": prog["verification"]["status"] == "verified_official", "notes": P(prog["verification"]["notes"])},
            "summary": P(prog["summary"]), "terms": [P(t) for t in prog["terms"][:4]],
            "benefits": [kgoal.kbtext("benefits", b, "fr") for b in res["benefits"]],
            "unmet": _rules(res["unmet"]), "unknown": _rules(res["unknown"]), "met": _rules(res["met"]),
            "soft": [{"not_met": "Souhaité, non rempli : ", "to_confirm": "À confirmer : "}.get(n["result"], "Souhaité, inconnu : ") + kgoal.kbtext("rules", n["text"], "fr")
                     for n in res["soft_notes"]],
            "documents_published": prog["application_requirements"]["documents_status"] == "published",
            "documents": [{"label": d.get("label_fr") or d["label"], "tag": TAG[d["confidence"]]} for d in kbdocs.resolve(prog, profile)],
            "ou_deposer": fin.ou_deposer(prog, SOURCES), "how_to_apply": P(prog["how_to_apply"]), "website": c["website"], "phone": c.get("phone") or "",
            "deadline": DEADLINE.get(dl["type"], dl["type"]) + (f" ({fin.jour(dl['date'])})" if dl["date"] else "") + f" - {P(dl['note'])}",
            "sources": [{**fin.source(SOURCES[x["source_id"]]),
                         "reliability": RELIAB.get(SOURCES[x["source_id"]]["reliability"], "?")} for x in prog["sources"]],
            "last_checked": fin.jour(prog["last_checked"])}
