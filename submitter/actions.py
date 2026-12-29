"""La liste blanche d'actions et le schéma de ce que le modèle a le droit de proposer.

Le modèle choisit une action de `Action` et un repère de champ (r7). Il ne donne ni valeur, ni document, ni nom de fichier, ni texte affiché à la
personne : submitter/valeurs.py calcule tout cela depuis le dossier. `valider` refuse ce qui sort de la liste ou du format, avant toute exécution."""
import re
from enum import Enum


class Action(str, Enum):
    LIRE_PAGE = "read_page"
    LISTER_FAITS = "list_facts"
    LIRE_FAIT = "get_fact"                 # réservée au code : elle rend une valeur
    LISTER_DOCUMENTS = "list_documents"
    REMPLIR_CHAMP = "fill"
    CHOISIR_OPTION = "select"
    COCHER = "set_checked"
    JOINDRE_FICHIER = "upload"
    CLIQUER = "click"                      # comprend l'envoi final, qui demande toujours l'accord de la personne
    DEMANDER = "ask_user"
    SIGNALER_MANQUE = "report_missing"
    PASSER_LA_MAIN = "hand_to_human"
    TERMINER = "finish"


ACTIONS = frozenset(a.value for a in Action)
_REF = {"type": "string", "description": "Reference of a control of the current page, like r7."}
_SOURCE = {"type": "string", "description": "Key of the fact this field asks for (list_facts)."}


def _spec(action, description, properties=None, required=()):
    p = {"type": "object", "properties": properties or {}}
    if required:
        p["required"] = list(required)
    return {"name": action.value, "description": description, "parameters": p}


MODEL_SPECS = [
    _spec(Action.LIRE_PAGE, "Describe the current page: headings, alerts and every control with its reference (r1, r2...). Values already typed are never shown."),
    _spec(Action.LISTER_FAITS, "List the keys and descriptions of the facts. Their values are never shown to you."),
    _spec(Action.LISTER_DOCUMENTS, "List the documents and whether each one is available."),
    _spec(Action.REMPLIR_CHAMP, "Fill a text box. The program itself types the right value from the user's record; you only say which control, and which fact it asks for.",
          {"ref": _REF, "source": _SOURCE}, ("ref", "source")),
    _spec(Action.CHOISIR_OPTION, "Choose in a drop-down. The program picks the option from the fact you name.", {"ref": _REF, "source": _SOURCE}, ("ref", "source")),
    _spec(Action.COCHER, "Tick a checkbox or a radio button. The program refuses a radio button that does not match the user's record, and any declaration the user did not agree to.",
          {"ref": _REF}, ("ref",)),
    _spec(Action.JOINDRE_FICHIER, "Upload into a file slot. The program chooses the document that the slot asks for, and its file name.", {"ref": _REF}, ("ref",)),
    _spec(Action.CLIQUER, "Click a button or link. The final submit button asks the user for approval first.", {"ref": _REF}, ("ref",)),
    _spec(Action.DEMANDER, "Ask the person about one control you cannot fill (or its declaration). The program writes the question.", {"ref": _REF}, ("ref",)),
    _spec(Action.SIGNALER_MANQUE, "Report a required control or document slot that no fact can fill. Then go on with the other controls; never click the final submit while something is missing.",
          {"ref": _REF}, ("ref",)),
    _spec(Action.PASSER_LA_MAIN, "Hand the browser to the person for the 'I am not a robot' check. Waits until it is done."),
    _spec(Action.TERMINER, "End the run: submitted (the receipt page is showing), needs_info (something required is missing, BEFORE any submit) or cannot_continue.",
          {"outcome": {"type": "string", "enum": ["submitted", "cannot_continue", "needs_info"]}}, ("outcome",)),
]
MODEL_UNATTENDED = [s for s in MODEL_SPECS if s["name"] != Action.DEMANDER.value]
_SCHEMAS = {s["name"]: s["parameters"] for s in MODEL_SPECS}


def valider(name, args, sans_question=False):
    """Une proposition du modèle -> "" si elle est permise, sinon le code du refus. Aucun paramètre en trop, manquant ou d'un autre type."""
    if not isinstance(name, str) or name not in _SCHEMAS or (sans_question and name == Action.DEMANDER.value):
        return "action_hors_liste"
    if not isinstance(args, dict):
        return "format_invalide"
    schema = _SCHEMAS[name]
    if set(args) - set(schema["properties"]) or set(schema.get("required", ())) - set(args):
        return "format_invalide"
    for k, v in args.items():
        spec = schema["properties"][k]
        if not isinstance(v, str) or len(v) > 80 or ("enum" in spec and v not in spec["enum"]):
            return "format_invalide"
        if k == "ref" and not re.fullmatch(r"r\d{1,4}", v):
            return "format_invalide"
    return ""
