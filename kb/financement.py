"""Type de financement d'une fiche : libellés, et compte des types présents. Tout est lu dans programs.json ; aucun modèle de langage n'intervient.

`type_principal` et `type_secondaire` d'une fiche viennent de `type_source` (une source officielle), relue à la date `type_checked_on`.
Un type que la source ne permet pas de trancher reste null : l'écran affiche « Type non précisé » et la fiche garde l'explication dans `type_note`."""

TYPES = {"pret": ("Prêt", "Loan"), "garantie": ("Garantie de crédit", "Credit guarantee"), "subvention": ("Subvention ou prime", "Grant or premium"),
         "pret_honneur": ("Prêt d'honneur", "Honour loan"), "fonds_propres": ("Fonds propres", "Equity"), "concours": ("Concours", "Competition"),
         "appui_non_financier": ("Appui non financier", "Non-financial support")}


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
