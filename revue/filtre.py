"""Ce que le modèle ne reçoit jamais : nom, prénom, CIN, date de naissance, adresse, téléphone, e-mail (les images n'ont aucun chemin jusqu'ici).

L'identité vérifiée n'est jamais donnée aux agents. Mais la personne a pu écrire son nom dans un texte, et les documents le portent : chaque
passage reconnu est remplacé par une étiquette ([PORTEUR], [MASQUE_A]...). La correspondance reste ici ; `restaurer` remet les mots en place dans
le texte révisé. `fuites` est le dernier contrôle, sur la requête complète, juste avant son départ."""
import re
from datetime import date

from audit.masque import _souple
from dossier import controles

PORTEUR = "[PORTEUR]"
# le jeton tiré au hasard des blocs de agents/garde.py : « ab12345... » a parfois l'allure d'une CIN. `bloc` retire « <<< » du contenu : rien ne s'y cache
_JETON = re.compile(r"(?<=<<<)(?:FIN_)?DONNEES_NON_FIABLES [^<>\n]*jeton=[0-9a-f]{12}\b")
MOIS = "janvier février mars avril mai juin juillet août septembre octobre novembre décembre".split()
_MRZ = re.compile(r"[A-Z0-9<]*[A-Z0-9]<{2,}[A-Z0-9<]*")
_VIDES = {"de", "la", "le", "les", "du", "des", "el", "al", "et", "n", "no", "bis", "ter", "d", "l", "ibn", "ben", "bent", "bin", "ait", "ould"}
# les clés d'une fiche ou d'une identité qui ne sont jamais données à un agent, quelle que soit leur valeur
CLES = {"phone", "email", "rib", "ice", "rc_number", "company_name", "first_name", "last_name", "father_name", "mother_name", "birth_date", "birth_place", "address",
        "cin_number", "card_number", "civil_status_number", "expiry_date", "issue_date", "sex", "age", "photo", "image", "identity", "promoter_name"}


def _mots(s):
    return re.findall(r"[^\W_]+", str(s or ""))


def _formes_de_date(iso):
    try:
        a, m, j = (int(x) for x in str(iso)[:10].split("-"))
        date(a, m, j)
    except ValueError:
        return []
    s = r"\s*[/.\-_ ]\s*"
    aa = rf"(?:{a}|{a % 100:02d})"
    mois = _souple(MOIS[m - 1]).pattern.replace("(?i)", "")
    return [re.compile(rf"(?<!\d){a}{s}0?{m}{s}0?{j}(?!\d)"), re.compile(rf"(?<!\d)0?{j}{s}0?{m}{s}{aa}(?!\d)"),
            re.compile(rf"(?<!\d)0?{j}(?:er)?\s*{mois}\s*{aa}(?!\d)", re.I), re.compile(rf"{mois}\s+{a}(?!\d)", re.I)]


def _adresse(adresse):
    """L'adresse entière, et toute suite d'au moins deux de ses mots : une ville seule n'est pas une adresse."""
    mots = _mots(adresse)
    pleins = [i for i, m in enumerate(mots) if m.lower() not in _VIDES]
    paires = [" ".join(mots[a:b + 1]) for a, b in zip(pleins, pleins[1:])]
    return [r for r in map(_souple, [" ".join(mots), *paires]) if r]


class Filtre:
    def __init__(self, identite=None, fiche=None, porteur=""):
        idt, rec = identite or {}, fiche or {}
        self._table, self._regles = {}, []                  # étiquette -> texte d'origine ; (expression, sorte)
        ajouter = lambda sorte, *rx: self._regles.extend((r, sorte) for r in rx if r is not None)
        ajouter("email", controles._EMAIL)
        for v in filter(None, (rec.get("email"),)):
            ajouter("email", re.compile(re.escape(str(v)), re.I))
        for v in filter(None, (rec.get("phone"),)):
            chiffres = re.sub(r"\D", "", str(v))
            if len(chiffres) >= 6:
                ajouter("telephone", re.compile(r"(?<!\d)" + r"[\s.\-/()]*".join(chiffres) + r"(?!\d)"))
        ajouter("telephone", controles._TELEPHONE)
        for k in ("cin_number", "card_number", "civil_status_number"):
            ajouter("cin", _colle(idt.get(k)))
        ajouter("cin", controles._CIN, _MRZ)
        ajouter("naissance", *_formes_de_date(idt.get("birth_date")))
        ajouter("adresse", *_adresse(idt.get("address")))
        noms = [idt.get(k) for k in ("first_name", "last_name")]
        self._porteur = porteur if any(noms) else ""
        entiers = [" ".join(filter(None, noms)), " ".join(filter(None, reversed(noms))), *noms, idt.get("father_name"), idt.get("mother_name")]
        ajouter("nom", *(_souple(n) for n in entiers if n), *(_souple(m) for n in entiers for m in _mots(n) if len(m) >= 3 and m.lower() not in _VIDES))

    def _etiquette(self, trouve):
        if self._porteur and trouve == self._porteur:
            self._table[PORTEUR] = trouve
            return PORTEUR
        for e, v in self._table.items():
            if v == trouve:
                return e
        n, lettres = len(self._table), ""
        while True:                                          # A..Z, AA.. : pas de chiffre, pour ne pas ajouter de nombre au texte
            lettres = chr(65 + n % 26) + lettres
            n = n // 26 - 1
            if n < 0:
                break
        e = f"[MASQUE_{lettres}]"
        self._table[e] = trouve
        return e

    def texte(self, t):
        t = str(t if t is not None else "")
        for rx, _ in self._regles:                          # on ne cherche que hors des étiquettes déjà posées
            t = "".join(b if b.startswith("[") and (b == PORTEUR or b.startswith("[MASQUE_")) else rx.sub(lambda m: self._etiquette(m.group(0)), b)
                        for b in re.split(r"(\[PORTEUR\]|\[MASQUE_[A-Z]+\])", t))
        return t

    def objet(self, x):
        """Une sortie ou une entrée d'outil : les clés d'identité disparaissent, tous les textes sont filtrés."""
        if isinstance(x, dict):
            return {k: self.objet(v) for k, v in x.items() if k not in CLES}
        if isinstance(x, (list, tuple)):
            return [self.objet(v) for v in x]
        return self.texte(x) if isinstance(x, str) else x

    def restaurer(self, t):
        for e, v in self._table.items():
            t = t.replace(e, v)
        return t

    def fuites(self, t):
        """Les sortes de données d'identité encore lisibles dans ce texte ; vide = il peut partir."""
        t = _JETON.sub("", str(t))
        return sorted({sorte for rx, sorte in self._regles if rx.search(t)})


def _colle(v):
    """Un numéro, quels que soient ses espaces : « AB 123 456 »."""
    c = re.sub(r"[^A-Za-z0-9]", "", str(v or ""))
    return re.compile(r"(?<![A-Za-z0-9])" + r"[\s.\-_]*".join(map(re.escape, c)) + r"(?![A-Za-z0-9])", re.I) if len(c) >= 5 else None
