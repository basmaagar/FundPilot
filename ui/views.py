"""Vues de la page Assistant : le formulaire de profil et les fiches de programmes (tout en français ; les valeurs internes restent celles du moteur)."""
import streamlit as st

from agents import schema
from agents.schema import BY_KEY, LABEL, SPEC
from kb import documents as kbdocs
from kb import financement as fin
from kb import goal as kgoal
from ui import labels as L

NA = "(non renseigné)"
VER = {"verified_official": ("Vérifié sur source officielle", "✅"), "partly_verified": ("Partiellement vérifié", "🟡"),
       "unconfirmed_on_operator_page": ("Non confirmé sur la page de l'organisme", "⚠️")}
RELIAB = {"official_operator": "site de l'organisme", "official_legal": "texte juridique", "official_government_portal": "portail gouvernemental",
          "official_regional": "organisme public régional", "official_regional_outdated": "organisme régional (ancienne édition)", "press": "presse",
          "partner_bank_brochure": "brochure d'une banque partenaire", "international_institution": "institution internationale",
          "unofficial_guide": "guide non officiel"}
DEADLINE = {"rolling": "au fil de l'eau", "unknown": "inconnue", "eligibility_window": "fenêtre d'éligibilité"}


def P(text):
    return kgoal.kbtext("programs", text, "fr")
VERDICT = {"eligible": ("Éligible", "✅"), "unknown": ("À confirmer", "❓"), "ineligible": ("Non éligible", "❌")}
TAG = {"official": "officiel", "partner_or_secondary": "rapporté", "typical": "usuel"}


def _widget(key, label, kind, opts, current, ver):
    k = f"pf{ver}_{key}"
    if kind == "int":
        return st.number_input(label, min_value=0, step=1, value=int(current) if current is not None else None, key=k)
    if schema.is_money(key):                                 # saisi en MAD, rendu en MDH pour les règles
        v = st.number_input(label, min_value=0, step=1000, value=schema.to_mad(current) if current is not None else None, key=k)
        return None if v is None else schema.to_mdh(v)
    if kind == "float":
        return st.number_input(label, min_value=0.0, step=0.1, value=float(current) if current is not None else None, key=k)
    if kind == "enum":
        options = [NA] + list(opts)
        return st.selectbox(label, options, index=options.index(current) if current in options else 0, key=k,
                            format_func=lambda o: NA if o == NA else L.option(key, o))
    if kind == "bool":
        options = [NA, "Oui", "Non"]
        yes = current in (True, "yes", "Oui")
        idx = 0 if current is None else (1 if yes else 2)
        return st.selectbox(label, options, index=idx, key=k)
    if kind == "multi":
        return st.multiselect(label, opts, default=[x for x in (current or []) if x in opts], key=k, format_func=lambda o: L.option(key, o))


def profile_form(profile, ver, only=None):
    """Renders the form and returns the values the user filled in (only fields that changed or were filled)."""
    values = {}
    spec = [s for s in SPEC if only is None or s[0] in only]          # `only` : ne demander que ces champs
    for group in dict.fromkeys(s[4] for s in spec):
        st.markdown(f"#### {L.GROUP.get(group, group)}")
        cols = st.columns(3)
        for i, (key, label, kind, opts, g) in enumerate([s for s in spec if s[4] == group]):
            with cols[i % 3]:
                v = _widget(key, L.label(key, label), kind, opts, profile.get(key), ver)
            if v in (None, NA, []):
                continue
            values[key] = ("yes" if v == "Oui" else "no" if v == "Non" else v) if kind == "bool" else v
    return values


def _rules(items, with_needs=False):
    for it in items:
        extra = f" *(à vérifier : {it['needs_check']})*" if it.get("needs_check") else ""
        need = " - il faut : " + ", ".join(kgoal.fieldname(n, "fr") for n in it["needs"]) if with_needs and it.get("needs") else ""
        st.markdown(f"- {kgoal.kbtext('rules', it['text'], 'fr')}{extra}{need}")


def program_card(res, prog, sources, profile):
    label, icon = VERDICT[res["verdict"]]
    vlabel, vicon = VER[prog["verification"]["status"]]
    with st.expander(f"{icon} {prog.get('name_fr') or res['name']} - {label}  ·  {vicon} {vlabel}", expanded=res["verdict"] == "eligible"):
        st.markdown("**Type :** " + (", ".join(b["label"] for b in fin.badges(fin.types_of(prog))) or "non précisé. " + prog.get("type_note", "")))
        if set(fin.types_of(prog)) & set(fin.CREDITS):
            st.markdown("**Durée du crédit :** " + (fin.duration_text(fin.duration_of(prog)) or "non précisée"))
        st.write(P(prog["summary"]))
        (st.caption if prog["verification"]["status"] == "verified_official" else st.warning)(P(prog["verification"]["notes"]))
        for t in prog["terms"][:4]:
            st.markdown(f"- {P(t)}")
        for b in res["benefits"]:
            st.success("Vous concerne : " + kgoal.kbtext("benefits", b, "fr"))
        if res["unmet"]:
            st.markdown("**Conditions non remplies**")
            _rules(res["unmet"])
        if res["unknown"]:
            st.markdown("**Encore à confirmer**")
            _rules(res["unknown"], with_needs=True)
        if res["met"]:
            st.markdown("**Conditions remplies**")
            _rules(res["met"])
        for n in res["soft_notes"]:
            st.caption({"not_met": "Souhaité, non rempli : ", "to_confirm": "À confirmer : "}.get(n["result"], "Souhaité, inconnu : ") + kgoal.kbtext("rules", n["text"], "fr"))
        docs = kbdocs.resolve(prog, profile)
        status = prog["application_requirements"]["documents_status"]
        st.markdown("**Documents** " + ("(liste officielle)" if status == "published" else "(pas de liste officielle complète : documents rapportés et usuels, à confirmer auprès de l'organisme)"))
        st.markdown("\n".join(f"- {d.get('label_fr') or d['label']} [{TAG[d['confidence']]}]" for d in docs))
        c, dl = prog["contact"], prog["deadline"]
        place = fin.ou_deposer(prog, sources)
        st.markdown("**Où déposer :** " + (f"{place['text']} ([{place['source']['title']}]({place['source']['url']}), {place['source']['date']})" if place else "non précisé"))
        st.caption(f"Candidater : {P(prog['how_to_apply'])}")
        st.caption(f"{c['website']}" + (f"  |  {c['phone']}" if c.get("phone") else "") + f"  |  Échéance : {DEADLINE.get(dl['type'], dl['type'])}" + (f" ({fin.jour(dl['date'])})" if dl["date"] else "") + f" - {P(dl['note'])}")
        st.caption("Sources : " + " · ".join(f"[{fin.source(sources[x['source_id']])['title']}]({sources[x['source_id']]['url']}) "
                                            f"({RELIAB.get(sources[x['source_id']]['reliability'], '?')}, {fin.jour(sources[x['source_id']]['date'])})" for x in prog["sources"]) +
                   f"  |  dernière vérification {fin.jour(prog['last_checked'])}")


def next_questions(results):
    """The fields that would settle the most undecided programs."""
    need = {}
    for r in results:
        if r["verdict"] == "unknown":
            for it in r["unknown"]:
                for f in it.get("needs", []):
                    need.setdefault(f, set()).add(r["program_id"])
    return sorted(need.items(), key=lambda kv: -len(kv[1]))[:6]