"""Les outils du Vérificateur : du code, qui juge. Un nombre, un nom ou une date d'un texte révisé doit figurer dans une sortie des outils du Rédacteur.

Le doute compte comme un écart : un mot inconnu avec une majuscule, même en début de phrase, est tenu pour un nom. Au pire, une bonne phrase est
refusée et le texte d'avant reste. Limite : un nom propre écrit sans majuscule ne se reconnaît pas."""
import difflib
import re
import unicodedata

from dossier import controles
from dossier.controles import ARGENT, COMPTE, POURCENT, nombres

NOMBRE, NOM, DATE, PERSONNEL, PROMESSE, FORME = "nombre", "nom", "date", "personnel", "promesse", "forme"
_MOIS = {m: i for i, m in enumerate("janvier fevrier mars avril mai juin juillet aout septembre octobre novembre decembre".split(), 1)}
_RX_MOIS = "|".join(_MOIS)
_ORDINAUX = {n: i for i, n in enumerate("deuxieme troisieme quatrieme cinquieme sixieme septieme huitieme neuvieme dixieme".split(), 2)} | {"second": 2, "seconde": 2}
_PARTS = re.compile(r"\b(moitie|tiers|quart|double\w*|triple\w*|quadruple\w*)\b")
# les mots par lesquels une phrase commence sans que ce soit un nom propre
_DEBUTS = set("""le la les l un une des du de d ce cet cette ces c cela ceci celui celle ceux celles son sa ses leur leurs il elle ils elles on qui que quoi dont ou
    au aux a en dans par pour sur sous avec sans selon entre vers chez des depuis pendant avant apres afin grace outre malgre suite face quant lors
    et mais or donc car ni puis ensuite enfin ainsi aussi alors toutefois cependant neanmoins egalement notamment
    si comme lorsque quand tandis bien tout toute tous toutes chaque plusieurs certains certaines aucun aucune autre autres meme
    projet entreprise porteur porteuse activite marche offre clientele clients concurrence concurrents risques risque ventes vente equipe besoin besoins
    apport credit financement investissement resultat chiffre tresorerie mensualite seuil emplois emploi demarrage formation experience pieces piece
    premier premiere y ne n s se""".split())


def plat(t):
    t = unicodedata.normalize("NFKD", str(t).replace("’", "'"))
    return "".join(c for c in t if not unicodedata.combining(c)).lower()


def _ecart(genre, valeur):
    return {"genre": genre, "valeur": re.sub(r"\s+", " ", str(valeur)).strip()}


# ------------------------------------------------------------------------------------------------------ nombres
def _valeurs(texte):
    out = {ARGENT: set(), POURCENT: set(), COMPTE: set()}
    for v, _, nature, _ in nombres(texte):
        out[nature].add(round(v, 6))
    out[COMPTE] |= {float(n) for n, _ in _ordinaux(texte)}
    return out


def _ordinaux(texte):
    """« 3e année », « troisième année » : [(valeur, texte)]."""
    p = plat(texte)
    return ([(int(m[1]), m[0]) for m in re.finditer(r"(?<![\w.,])(\d+)\s?(?:er|ere|re|nd|nde|e|eme|ieme)\b", p)] +
            [(_ORDINAUX[m[0]], m[0]) for m in re.finditer(r"\b(?:" + "|".join(_ORDINAUX) + r")\b", p)])


def comparer_nombres(texte, sources):
    """Les nombres du texte absents des sources, avec la même nature : un montant ne vaut ni un pourcentage ni un compte."""
    tout = "\n".join(sources)
    ok, out = _valeurs(tout), []
    montre = {ARGENT: lambda v: f"{v:g} MAD", POURCENT: lambda v: f"{v:g} %", COMPTE: lambda v: f"{v:g}"}
    for v, _, nature, _ in nombres(texte):
        v = round(v, 6)
        if v in ok[nature] or (nature == COMPTE and v >= 1000 and v in ok[ARGENT]):
            continue
        out.append(_ecart(NOMBRE, montre[nature](v).replace(".", ",")))
    out += [_ecart(NOMBRE, m) for n, m in _ordinaux(texte) if float(n) not in ok[COMPTE] and n != 1]
    mots = plat(tout)
    out += [_ecart(NOMBRE, m[0]) for m in _PARTS.finditer(plat(texte)) if not re.search(r"\b" + m[0] + r"\b", mots)]
    # un chiffre collé à des lettres (« 80m2 », « B2B ») n'est pas un nombre pour les règles ci-dessus : le mot entier doit être connu
    out += [_ecart(NOMBRE, m[0]) for m in re.finditer(r"\w*[^\W\d_]\d\w*|\d+[^\W\d_]\w*", plat(texte)) if m[0] not in mots and not re.fullmatch(r"\d+(?:er|ere|re|nd|nde|e|eme|ieme)", m[0])]
    return _uniques(out)


# ------------------------------------------------------------------------------------------------------ noms et dates
def _dates(texte):
    """{date} : (jour, mois, année), avec None pour ce qui n'est pas écrit."""
    p, out = plat(texte), {}
    for m in re.finditer(rf"\b(?:(\d{{1,2}})(?:er)?\s+)?({_RX_MOIS})\b(?:\s+(\d{{4}}))?", p):
        out[(int(m[1]) if m[1] else None, _MOIS[m[2]], int(m[3]) if m[3] else None)] = m[0]
    for m in re.finditer(r"(?<!\d)(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2,4})(?!\d)", p):
        out[(int(m[1]), int(m[2]), int(m[3]) + (2000 if len(m[3]) == 2 else 0))] = m[0]
    for m in re.finditer(r"(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)", p):
        out[(int(m[3]), int(m[2]), int(m[1]))] = m[0]
    for m in re.finditer(r"(?<![\d.,])(?:19|20)\d{2}(?![\d]|[.,]\d)(?!\s\d{3})", p):
        out.setdefault((None, None, int(m[0])), m[0])
    return out


def _date_connue(d, connues):
    """Une date moins précise que la source reste vraie (« mars 2027 » pour « le 5 mars 2027 »)."""
    return any(all(a is None or a == b for a, b in zip(d, c)) for c in connues)


def _mots(texte):
    return re.findall(r"[^\W\d_]+", texte)


def comparer_noms_dates(texte, sources):
    tout = "\n".join(sources)
    connues, connus = _dates(tout), {plat(m) for m in _mots(tout)}
    out = [_ecart(DATE, brut) for d, brut in _dates(texte).items() if not _date_connue(d, connues)]
    for m in re.finditer(r"[^\W\d_]+", texte):
        mot, p = m[0], plat(m[0])
        if not mot[0].isupper() or p in connus or p in _MOIS:
            continue
        debut = not texte[:m.start()].strip() or re.search(r"[.!?:;»]\s*[«\"(]*\s*$", texte[:m.start()])
        if debut and (p in _DEBUTS or (len(p) > 5 and p.endswith(("ment", "ant")))):
            continue
        out.append(_ecart(NOM, mot))
    return _uniques(out)


# ------------------------------------------------------------------------------------------------------ différence de texte
def difference_de_texte(avant, apres):
    """[{op: '=' | '-' | '+', t}] : les mots gardés, retirés, ajoutés."""
    a, b = re.findall(r"\s+|[^\s]+", avant or ""), re.findall(r"\s+|[^\s]+", apres or "")
    out = []

    def poser(op, mots):
        t = "".join(mots)
        if t:
            if out and out[-1]["op"] == op:
                out[-1]["t"] += t
            else:
                out.append({"op": op, "t": t})
    for op, i, j, k, n in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal":
            poser("=", a[i:j])
        else:
            poser("-", a[i:j])
            poser("+", b[k:n])
    return out


def nombres_retires(avant, apres):
    """Combien de nombres de l'original ne sont plus dans la version révisée : ce n'est pas un écart, mais la personne doit le savoir."""
    a, b = _valeurs(avant), _valeurs(apres)
    return sum(len(a[k] - b[k]) for k in a)


def _uniques(ecarts):
    return list({(e["genre"], e["valeur"]): e for e in ecarts}.values())


# ------------------------------------------------------------------------------------------------------ tout ensemble
_FR = {"le", "la", "les", "de", "des", "du", "et", "un", "une", "pour", "par", "dans", "en", "au", "aux", "sur", "est", "sont", "avec", "qui", "que", "a", "d", "l"}


def forme(texte, francais=True):
    """Un texte français sans lien, balise ni étiquette oubliée."""
    mots = [plat(m) for m in _mots(texte)]
    mauvais = re.search(r"https?://|www\.|@|[\[\]{}<>]|\*\*|^\s*[-#*•]", texte, re.M) or len(texte) > 4000
    return [] if not mauvais and (not francais or len(mots) < 8 or sum(m in _FR for m in mots) / len(mots) >= .08) else [_ecart(FORME, "lien, balise ou texte qui n'est pas en français")]


def verifier(texte, sources, dossier=(), francais=True):
    """Tous les écarts d'un texte révisé ; liste vide = fidèle. `dossier` : ce que la personne a donné (ses propres coordonnées ne sont pas un ajout)."""
    out = comparer_nombres(texte, sources) + comparer_noms_dates(texte, sources) + forme(texte, francais)
    out += [_ecart(PERSONNEL, {controles.CIN: "un numéro de carte", controles.TELEPHONE: "un numéro de téléphone", controles.EMAIL: "une adresse e-mail"}[c])
            for c in controles.personnels(texte, list(dossier))]
    if controles.promesse(texte) and not controles.promesse("\n".join(sources)):
        out.append(_ecart(PROMESSE, "une promesse de résultat"))
    return out


def phrase(e):
    """L'écart, en une phrase."""
    return {NOMBRE: "Le nombre « {} » ne vient ni des calculs ni de vos réponses.", NOM: "Le nom « {} » n'est ni dans vos réponses ni dans la fiche.",
            DATE: "La date « {} » ne correspond à aucune de vos réponses.", PERSONNEL: "Le texte contient {} qui n'est pas dans le dossier.",
            PROMESSE: "Le texte contient {} : personne ne peut la garantir.", FORME: "Le texte contient un {}."}[e["genre"]].format(e["valeur"])
