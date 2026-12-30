"""Le filtre central : tout ce qui entre dans la base passe ici, juste avant l'écriture.

1. `detail` n'accepte que des clés connues, qui portent des codes, des noms ou des nombres ; une clé inconnue (« valeur »...) disparaît.
2. Les motifs personnels (CIN, e-mail, téléphone, dates, longues suites de chiffres, contenu encodé) sont remplacés.
3. Les valeurs du dossier en cours (nom, adresse, réponses...) sont remplacées, accents et casse compris."""
import ipaddress
import re

CACHE = "[masqué]"
TEXTES = {"outil", "source", "document", "fichier", "erreur", "error", "genre", "motif", "motifs", "quoi", "ref", "outcome", "mode"}
NOMBRES = {"i", "plafond", "etapes", "duree_s", "duree_ms", "appels", "jetons", "fichiers", "tours"}
BOOLEENS = {"envoi", "verifie", "estime"}

MOTIFS = [
    re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),                                       # e-mail
    re.compile(r"(?i)(?<![a-z0-9])[a-z]{1,2}[ ._-]?\d{5,7}(?!\d)"),                      # CIN
    re.compile(r"(?<!\d)(?:\+|00)?\d(?:[ ._-]?\d){8,}(?!\d)"),                          # téléphone, ICE, carte
    re.compile(r"(?<!\d)(?<!\d\.)(?:\d{1,2}[/._-]\d{1,2}[/._-]\d{2,4}|\d{4}[/._-]\d{1,2}[/._-]\d{1,2})(?!\.?\d)"),      # date
    re.compile(r"\d{5,}"),                                                             # montant, numéro
    re.compile(r"(?i)data:[a-z]+/[^\s]+|[A-Za-z0-9+/=]{48,}"),                         # image ou fichier encodé
]
_ACCENTS = {"a": "aàâäáã", "c": "cç", "e": "eéèêë", "i": "iîïí", "n": "nñ", "o": "oôöó", "u": "uùûüú", "y": "yÿ"}
_BASE = {c: k for k, v in _ACCENTS.items() for c in v}


def _souple(valeur):
    """La valeur, quels que soient ses accents, sa casse et ce qui sépare ses mots."""
    mots = re.findall(r"[^\W_]+", str(valeur).lower())
    if sum(map(len, mots)) < 3:
        return None
    lettre = lambda c: f"[{_ACCENTS[_BASE[c]]}]" if c in _BASE else re.escape(c)
    return re.compile(r"(?i)(?<![^\W_])" + r"[\W_]+".join("".join(map(lettre, m)) for m in mots) + r"(?![^\W_])")


class Masque:
    def __init__(self, valeurs=()):
        """`valeurs` : ce qui ne doit jamais apparaître pour ce dépôt (une liste, ou une fonction qui la donne)."""
        self._valeurs = valeurs if callable(valeurs) else lambda: valeurs
        self._cache = {}

    def _regles(self):
        for v in self._valeurs():
            v = str(v)
            if v not in self._cache:
                self._cache[v] = _souple(v)
            if self._cache[v]:
                yield self._cache[v]

    def texte(self, t, longueur=300):
        try:
            return str(ipaddress.ip_address(str(t)))       # l'hôte d'un blocage peut être une adresse IP : ce n'est pas un numéro de téléphone
        except ValueError:
            pass
        t = re.sub(r"\s+", " ", str(t if t is not None else "")).strip()
        for rx in (*self._regles(), *MOTIFS):
            t = rx.sub(CACHE, t)
        return t[:longueur]

    def detail(self, d):
        out = {}
        for k, v in (d or {}).items():
            if v is None:
                continue
            if k in NOMBRES and isinstance(v, (int, float)) and not isinstance(v, bool):
                out[k] = v
            elif k in BOOLEENS:
                out[k] = bool(v)
            elif k in TEXTES:
                out[k] = [self.texte(x, 80) for x in v[:12]] if isinstance(v, (list, tuple)) else self.texte(v, 160)
        return out
