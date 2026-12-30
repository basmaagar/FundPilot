"""Type de financement d'une fiche : libellés, et compte des types présents. Tout est lu dans programs.json ; aucun modèle de langage n'intervient.

`type_principal` et `type_secondaire` d'une fiche viennent de `type_source` (une source officielle), relue à la date `type_checked_on`.
Un type que la source ne permet pas de trancher reste null : l'écran affiche « Type non précisé » et la fiche garde l'explication dans `type_note`."""

TYPES = {"pret": ("Prêt", "Loan"), "garantie": ("Garantie de crédit", "Credit guarantee"), "subvention": ("Subvention ou prime", "Grant or premium"),
         "pret_honneur": ("Prêt d'honneur", "Honour loan"), "fonds_propres": ("Fonds propres", "Equity"), "concours": ("Concours", "Competition"),
         "appui_non_financier": ("Appui non financier", "Non-financial support")}

# « Besoin » : ce que la personne cherche -> les types qui y répondent. Une préférence d'affichage, jamais une condition d'éligibilité.
BESOINS = {"financement_bancaire": ("Financement bancaire", "Bank financing", ("pret", "garantie")),
           "subvention": ("Subvention", "Grant", ("subvention",)),
           "accompagnement": ("Accompagnement", "Support", ("appui_non_financier",)),
           "pret_honneur": ("Prêt d'honneur", "Honour loan", ("pret_honneur",))}


def besoins(programs, lang="fr"):
    """Les réponses possibles. « Prêt d'honneur » n'est proposé que si la base contient au moins une fiche de ce type."""
    return [{"value": k, "label": fr if lang == "fr" else en} for k, (fr, en, _) in BESOINS.items() if k != "pret_honneur" or any("pret_honneur" in types_of(p) for p in programs)]


def answers(card, besoin):
    return bool(set(BESOINS[besoin][2]) & set(card["types"]))


def split(cards, besoin):
    """-> (les cartes du besoin choisi, les autres), chacune dans l'ordre reçu. Sans besoin, ou si aucune carte n'y répond, tout est dans la première liste."""
    match = [c for c in cards if besoin and answers(c, besoin)]
    return (match, [c for c in cards if not answers(c, besoin)]) if match else (list(cards), [])

# Durée visée. Ces seuils sont des repères de FundPilot, pas des catégories officielles : l'écran le dit. En mois, bornes comprises.
DUREES = {"court": (0, 12, "Court (12 mois au plus)", "Short (up to 12 months)"),
          "moyen": (13, 84, "Moyen (plus d'un an, jusqu'à 7 ans)", "Medium (over one year, up to 7 years)"),
          "long": (85, float("inf"), "Long (plus de 7 ans)", "Long (over 7 years)")}
CREDITS = ("pret", "garantie", "pret_honneur")          # les types pour lesquels une durée a un sens


def durees(lang="fr"):
    return [{"value": k, "label": v[2 if lang == "fr" else 3]} for k, v in DUREES.items()]


def duration_of(*programs):
    """(minimum, maximum) en mois d'une fiche ou d'une piste combinée ; None = non précisé. Dans une combinaison, seuls les crédits comptent, et un crédit
    sans durée publiée rend l'ensemble non précisé."""
    credit = [p for p in programs if set(types_of(p)) & set(CREDITS)] or list(programs)
    pick = lambda k, f: None if any(p.get(k) is None for p in credit) else f(p[k] for p in credit)
    return pick("duree_min_mois", min), pick("duree_max_mois", max)


def duration_rank(duration, wanted):
    """0 : la durée publiée atteint la durée visée ; 1 : non précisée, ou les bornes publiées ne permettent pas de trancher ; 2 : elle n'y va pas.
    Un tri seulement : aucune piste n'est retirée."""
    lo, hi = duration
    if not wanted or (lo is None and hi is None):
        return 1
    a, b = DUREES[wanted][:2]
    if (hi is not None and hi < a) or (lo is not None and lo > b):
        return 2
    return 0 if (hi is not None and hi <= b) or (lo is not None and lo >= a) or (lo is not None and hi is not None) else 1


def duration_text(duration, lang="fr"):
    """« jusqu'à 84 mois (7 ans) », ou None si rien n'est publié."""
    lo, hi = duration
    en = lang != "fr"
    def m(n):
        years = f" ({n // 12} {'years' if en else 'ans'})" if n >= 24 and n % 12 == 0 else ""
        return f"{n} {'months' if en else 'mois'}{years}"
    if lo is not None and hi is not None:
        return f"{'from' if en else 'de'} {m(lo)} {'to' if en else 'à'} {m(hi)}"
    if hi is not None:
        return ("up to " if en else "jusqu'à ") + m(hi)
    return None if lo is None else ("from " if en else "à partir de ") + m(lo)


def jour(d, lang="fr"):
    """« 2026-11-25 » -> « 25/11/2026 », « 2026-08 » -> « 08/2026 » ; en anglais, la date ISO."""
    return "/".join(reversed(d.split("-"))) if d and lang == "fr" else d


def source(s, lang="fr", date=None):
    """Une source telle qu'elle est citée : son titre dans la langue (`title_fr` quand l'original n'est pas en français correct), son adresse, sa date."""
    return {"title": (s.get("title_fr") if lang == "fr" else None) or s["title"], "url": s["url"], "date": jour(date or s["date"], lang)}


def delai(program, sources, lang="fr"):
    """Le délai annoncé par une source, et ce qu'il mesure exactement (qui répond à qui) ; None = aucun dans nos sources.
    `text` (court) est None quand la source dit elle-même qu'aucun délai n'est fixé. `days` ne sert qu'au tri et à l'affichage « ~N jours »."""
    d = program.get("delai")
    if not d:
        return None
    s, en = source(sources[d["source"]], lang), lang != "fr"
    colon = ": " if en else " : "
    quoi = d["quoi"] and d["quoi"][lang]
    text = f"{quoi}{colon}~{d['days']} {'days' if en else 'jours'}" if d["days"] else None
    long = (f"{quoi[0].upper()}{quoi[1:]}{colon}" if quoi else "") + d["detail"][lang] + f" (source{colon}{s['title']}, {s['date']})"
    return {"days": d["days"], "text": text, "long": long}


def ou_deposer(program, sources, lang="fr"):
    """Où déposer la demande, avec sa source ; None = non précisé."""
    w = program.get("ou_deposer")
    if not w:
        return None
    return {"text": w[lang], "source": source(sources[w["source"]], lang, w["checked_on"])}


def autres_voies(kb, lang="fr"):
    """Les autres voies que les programmes : information sourcée, sans promesse ni plateforme recommandée."""
    sources = {s["id"]: s for s in kb["sources"]}
    return [{"id": v["id"], "title": v["title"][lang], "text": v["text"][lang], "sources": [source(sources[i], lang) for i in v["sources"]]}
            for v in kb.get("autres_voies", [])]


def label(code, lang="fr"):
    return TYPES[code][0 if lang == "fr" else 1]


def types_of(*programs):
    """Les types d'une fiche, ou d'une piste qui en réunit plusieurs : principal puis secondaire, sans doublon ni valeur vide."""
    return list(dict.fromkeys(t for p in programs for t in (p.get("type_principal"), p.get("type_secondaire")) if t))


def badges(types, lang="fr"):
    return [{"value": t, "label": label(t, lang)} for t in types]


def facets(cards, lang="fr"):
    """Les filtres à proposer : un par type présent dans `cards` (une liste de types par carte), avec son nombre. Jamais de filtre vide."""
    return [{"value": t, "label": label(t, lang), "count": n} for t in TYPES if (n := sum(t in c for c in cards))]
