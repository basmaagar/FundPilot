"""Les valeurs sont imposées par le code. Le modèle désigne un champ (et le fait que ce champ demande) ; ici on calcule la valeur, l'option, le
document et le nom du fichier depuis le dossier. Une donnée sensible ne va que dans un champ que les règles reconnaissent elles-mêmes : un libellé
trompeur, ou un modèle détourné, ne peut pas la faire écrire ailleurs."""
import re

from .facts import date_forms, digits, plain
from .secrets_interdits import champ_secret

SENSIBLES = ("identite.", "contact.", "portail.identifiant", "portail.code_acces", "portail.mre_carte", "portail.numero_ae", "entreprise.ice", "entreprise.rc")


class Refus(Exception):
    """Le code refuse la proposition. Le message ne contient ni valeur ni texte de la page."""


def _regle(facts, c):
    from .policy import RulePolicy
    p = RulePolicy(facts)
    return p.rule_for(c) or p.generic_for(c)


def _connexion(snap, c):
    if "connexion" not in plain((snap or {}).get("h1", "")):
        return None
    return "portail.identifiant" if re.search(r"mail|adresse", plain(c.get("label", ""))) else "portail.code_acces"


def _format(c, brut):
    """Le fait dans la forme que le champ demande (date, chiffres seuls, longueur)."""
    aide = plain(c.get("hint") or "") + " " + plain(c.get("label", ""))
    d = date_forms(brut)
    if d and re.search(r"jj/mm/aaaa|\bdate\b", aide):
        return d[1] if d[0] == "day" else f"01/{d[1][0]:02d}/{d[1][1]}"
    if "chiffres uniquement" in aide or "mad" in plain(c.get("label", "")).split():
        return digits(brut)
    return str(brut)[:1500]


def pour_champ(facts, snap, c, source, reponses=None):
    """Zone de texte ou liste. -> (valeur ou option, [faits]). Lève Refus."""
    if c.get("kind") not in ("textbox", "select"):
        raise Refus("ce repère n'est ni une zone de texte ni une liste")
    if champ_secret(snap, c):
        raise Refus("mot de passe ou code personnel")
    cle = _connexion(snap, c) or (reponses or {}).get(c.get("label"))
    if not cle:
        act = _regle(facts, c)
        if act and act["tool"] == ("select" if c["kind"] == "select" else "fill"):
            return act["args"].get("value", act["args"].get("option")), act["args"]["source"]
        if source not in facts.items:
            raise Refus("fait inconnu")
        if source.startswith(SENSIBLES):
            raise Refus("donnée sensible dans un champ non reconnu")
        cle = source
    brut = facts.get(cle)
    if brut is None:
        raise Refus("fait absent du dossier")
    if c["kind"] == "textbox":
        return _format(c, brut), [cle]
    from . import needs
    opt = needs.option_for(brut, c.get("options", []))
    if not opt:
        raise Refus("aucune option ne correspond au dossier")
    return opt, [cle]


def pour_radio(facts, snap, c, program):
    """Un bouton radio n'est coché que s'il correspond au dossier. -> [faits]. Lève Refus."""
    if "programme" in plain((snap or {}).get("h1", "")):
        from .policy import PROGRAM_WORDS
        mots = PROGRAM_WORDS.get(program)
        if mots and mots in plain(c.get("label", "")):
            return ["entreprise.nom"]
        raise Refus("ce n'est pas le programme choisi")
    act = _regle(facts, dict(c, checked=False))
    if act and act["tool"] == "set_checked":
        return act["args"]["source"]
    raise Refus("ce choix ne correspond pas au dossier")


def document_pour(c):
    """Le document que demande cet emplacement, d'après son libellé. Lève Refus."""
    from .policy import DOC_RULES
    if c.get("kind") != "file":
        raise Refus("ce repère n'est pas un emplacement de fichier")
    doc = next((d for rx, d in DOC_RULES if re.search(rx, plain(c.get("label", "")))), None)
    if not doc:
        raise Refus("aucun document du dossier ne correspond à cet emplacement")
    return doc


def nom_de_fichier(document, nom):
    """Un nom accepté par le portail. -> le nouveau nom, ou None si l'actuel convient."""
    if not nom or re.fullmatch(r"[A-Za-z0-9._-]+", nom):
        return None
    return re.sub(r"[^A-Za-z0-9._-]", "_", nom)
