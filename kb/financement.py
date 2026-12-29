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
