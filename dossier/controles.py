"""Les derniers contrôles d'un texte écrit par le modèle, avant qu'il n'entre dans un document. Sans modèle : des règles, toujours les mêmes.

  personnel   pas de CIN, de téléphone ni d'e-mail qui ne soit pas dans le dossier de la personne
  nombre      chaque nombre, en chiffres ou en lettres, est un chiffre calculé (finance.py) ou écrit par la personne, avec la même nature :
              un montant, un pourcentage ou un compte ne se remplacent pas
  promesse    pas de promesse d'obtention (« garanti », « vous obtiendrez »...) ; « la garantie de Tamwilcom » et « garanti par » restent permis

Un texte refusé est remplacé par le texte déterministe (prose.py, formal.py), et le refus est noté dans audit/ : la section et le motif, jamais la valeur."""
import logging
import re

from .finance import YEARS

log = logging.getLogger("fundpilot.dossier")

CIN, TELEPHONE, EMAIL = "cin_hors_dossier", "telephone_hors_dossier", "email_hors_dossier"
NOMBRE, PROMESSE, REDACTION = "nombre_non_calcule", "promesse", "redaction"
CONSIGNES = {CIN: "aucun numéro de carte d'identité", TELEPHONE: "aucun numéro de téléphone", EMAIL: "aucune adresse e-mail",
             NOMBRE: "aucun nombre absent des faits, même écrit en lettres", PROMESSE: "aucune promesse (« garanti », « sera accordé », « vous obtiendrez »)"}

# ------------------------------------------------------------------------------------------------------ motifs personnels
_CIN = re.compile(r"(?<![A-Za-z0-9])(?:[A-Za-z]{1,2}\d{5,7}|[A-Z]{1,2}[ .\-_]\d{5,7})(?!\d)")
_TELEPHONE = re.compile(r"(?<!\d)(?:(?:\+|00)[\s.\-]?212[\s.\-]?(?:\(0\))?|0)[\s.\-]?[5-8](?:[\s.\-/]?\d){8}(?!\d)")
_EMAIL = re.compile(r"[\w.+-]+\s?(?:@|\(at\)|\[at\]|\sarobase\s)\s?[\w-]+(?:\.[\w-]+)+", re.I)


def _plat(s):
    return re.sub(r"[^a-z0-9@]", "", str(s).lower())


def _telephone(s):
    return re.sub(r"\D", "", str(s))[-9:]


def textes_de(x):
    """Toutes les chaînes d'une fiche, à toute profondeur."""
    if isinstance(x, dict):
        for k, v in x.items():
            if not str(k).startswith("_"):
                yield from textes_de(v)
    elif isinstance(x, (list, tuple)):
        for v in x:
            yield from textes_de(v)
    elif isinstance(x, str):
        yield x


def personnels(texte, dossier):
    """Les motifs personnels du texte qui ne sont pas dans `dossier` (la fiche et l'identité confirmée)."""
    connus = list(textes_de(dossier))
    plat, tels, out = " ".join(_plat(t) for t in connus), {_telephone(m) for t in connus for m in _TELEPHONE.findall(t)}, []
    if any(_plat(m) not in plat for m in _CIN.findall(texte)):
        out.append(CIN)
    if any(_telephone(m) not in tels for m in _TELEPHONE.findall(texte)):
        out.append(TELEPHONE)
    if any(_plat(re.sub(r"\(at\)|\[at\]|\sarobase\s", "@", m, flags=re.I)) not in plat for m in _EMAIL.findall(texte)):
        out.append(EMAIL)
    return out


# ------------------------------------------------------------------------------------------------------ promesses
_OBJET = r"(?:le |la |les |l'|un |une |des |votre |son |sa |ce |cette )?(?:pr[êe]t|cr[ée]dit|financement|subvention|aide|accord|prime|garantie|fonds|dossier|demande|obtention)s?"
_PROMESSES = [re.compile(p, re.I) for p in (
    r"\bgaranti(?:s)?\b(?!\s+(?:par|dans le cadre)\b)",                     # au masculin, toujours l'adjectif ; « crédit garanti par Tamwilcom » est un fait
    r"\b(?:est|sont|sera|seront|obtention|réussite|acceptation|approbation|rentabilité|croissance|vente|ventes|recette|recettes)\s+(?:\w+ment\s+)?garanties?\b(?!\s+(?:par|dans le cadre)\b)",
    r"\bgaranti(?:t|ssent|ssons|ra|ront|rait)\b",
    r"\b(?:vous|il|elle|nous|on|porteur|entreprise|projet|société)\s+(?:\w+\s+)?obtien(?:drez|dra|drons|dront|t)\b",
    _OBJET + r"\s+(?:vous\s+|lui\s+)?ser(?:a|ont)\s+(?:\w+ment\s+)?(?:accord|accept|approuv|octroy|valid|attribu|vers|débloqu)[ée]\w*",
    r"\b(?:certain|certaine|certains|assuré|assurée|assurés|sûr|sûre|sûrs)\s+(?:d['e]\s?)(?:obtenir|recevoir|être accept|être financ|réussir)",
    r"\b(?:obtention|succès|réussite|acceptation|accord|financement|crédit|prêt)\s+(?:est\s+|sera\s+)?(?:assuré|certain|acquis)e?s?\b",
    r"\b(?:sans aucun risque|zéro risque|aucun risque de refus|à coup sûr|ne peut (?:pas )?être refusé\w*|100\s*% (?:sûr|garanti|accept)\w*)",
    r"\bguarantee(?:d|s)?\b|\byou will (?:get|obtain|receive)\b|\bwill be (?:approved|granted)\b")]


def promesse(texte):
    t = re.sub(r"\s+", " ", str(texte).replace("’", "'"))
    return any(p.search(t) for p in _PROMESSES)


# ------------------------------------------------------------------------------------------------------ nombres
ARGENT, POURCENT, COMPTE = "argent", "pourcent", "compte"
_ESP = " \u00a0\u2007\u2009\u202f"
_CHIFFRES = rf"\d{{1,3}}(?:[{_ESP}.]\d{{3}})+(?:,\d+)?(?!\d)|\d+(?:[.,]\d+)?"
_UNITES = {n: i for i, n in enumerate("zéro un deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze quinze seize".split())}
_DIZAINES = {"vingt": 20, "vingts": 20, "trente": 30, "quarante": 40, "cinquante": 50, "soixante": 60}
_GROUPES = {"dizaine": 10, "douzaine": 12, "quinzaine": 15, "vingtaine": 20, "trentaine": 30, "quarantaine": 40, "cinquantaine": 50, "soixantaine": 60, "centaine": 100, "millier": 1000}
_MULT = {"cent": 100, "cents": 100, "mille": 1000, "million": 1e6, "millions": 1e6, "milliard": 1e9, "milliards": 1e9}
_MOTS = "|".join(sorted({*_UNITES, *_DIZAINES, *_MULT, "une"}, key=len, reverse=True))
_LETTRES = rf"(?:{_MOTS})(?:(?:[ -]et[ -]|[ -])(?:{_MOTS}))*|(?:{'|'.join(_GROUPES)})s?"
_NOMBRES = re.compile(rf"(?<![\w.,])(?:(?P<chiffres>{_CHIFFRES})|(?P<lettres>{_LETTRES}))(?![\w])"
                      rf"(?:[{_ESP}]?(?P<echelle>millions?|milliards?|mille|milliers?|mdh|kdh)\b)?(?:[{_ESP}]?(?:de |d')?(?P<unite>%|pour[ -]cent|mad\b|dhs?\b|dirhams?\b|euros?\b|€|\$|usd\b))?", re.I)
_ECHELLES = {"mil": 1e3, "mdh": 1e6, "kdh": 1e3}


def _en_lettres(mots):
    total = courant = 0.0
    for m in re.split(r"[ -]", mots.lower()):
        if m == "et":
            continue
        g = _GROUPES.get(m.rstrip("s")) or _GROUPES.get(m)
        if g:
            return g
        if m in _MULT:
            if _MULT[m] == 100:
                courant = max(courant, 1) * 100
            else:
                total, courant = total + max(courant, 1) * _MULT[m], 0
        elif m == "vingts" or (m == "vingt" and courant % 100 == 4):
            courant += 76                                   # quatre-vingt(s)
        else:
            courant += _UNITES.get(m) if m in _UNITES else _DIZAINES.get(m, 1)
    return total + courant


def nombres(texte):
    """[(valeur, précision, nature, contexte)] : précision = la moitié du dernier chiffre écrit, à l'échelle dite (« 1,2 million » : 50 000)."""
    out, t = [], str(texte or "").replace("’", "'")
    for m in _NOMBRES.finditer(t):
        lettres, echelle, unite = m["lettres"], (m["echelle"] or "").lower(), (m["unite"] or "").lower()
        if lettres:
            if re.fullmatch(r"une?", lettres, re.I):         # l'article
                continue
            v, dec = _en_lettres(lettres), 0
        else:
            brut = re.sub(rf"[{_ESP}]", "", m["chiffres"])
            if re.fullmatch(r"\d{1,3}(\.\d{3})+(,\d+)?", brut):
                brut = brut.replace(".", "")
            brut = brut.replace(",", ".")
            v, dec = float(brut), len(brut.partition(".")[2])
        k = 1.0
        if echelle:
            k = _ECHELLES.get(echelle[:3], 1.0)
            k = 1e9 if echelle.startswith("milliard") else 1e6 if echelle.startswith("million") else k
        nature = POURCENT if unite in ("%",) or unite.startswith("pour") else ARGENT if unite or echelle in ("mdh", "kdh") else COMPTE
        out.append((v * k, 0.5 * k / 10 ** dec, nature, (t[max(0, m.start() - 14):m.start()].lower(), t[m.end():m.end() + 12].lower())))
    return out


_PAS_ARGENT = {"year", "month", "months", "rate_pct", "own_share_pct", "loan_share_pct", "net_margin_pct", "payback_year", "dscr"}
_LIAISONS = "et|ou|en|au|aux|à|la|le|les|par|pour|sur|dont|avec|soit|sont|est|puis|hors|chaque|contre|de|d|l"
_SANS_NOMBRE = ("phone", "email", "ice", "rc_number", "rib")               # des identifiants : leurs chiffres ne valent pas comme quantités


def permis(ctx):
    """{nature: valeurs} : les chiffres calculés et ceux que la personne a écrits."""
    fc, rec = ctx["forecast"], ctx["record"]
    out = {ARGENT: set(), POURCENT: set(), COMPTE: {fc["months"], fc["payback_year"], ctx["today"].year if ctx.get("today") else None}}

    def ajouter(cle, v):
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return
        out[POURCENT if str(cle).endswith("_pct") else COMPTE if cle in _PAS_ARGENT else ARGENT].add(abs(float(v)))
    for k, v in fc.items():
        ajouter(k, v)
    for ligne in (*fc["rows"], *fc["monthly"]):
        for k, v in ligne.items():
            if k not in ("year", "month"):
                ajouter(k, v)
    for k, v in fc["assumptions"].items():
        ajouter(k, v)
    for k, v in rec.items():
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out[POURCENT if k.endswith("_pct") else ARGENT if "_mad" in k else COMPTE].add(abs(float(v)))
        elif isinstance(v, list):
            for x in v:
                if isinstance(x, dict):
                    ajouter("montant", x.get("amount_mad"))
    ecrits = [t for k, v in rec.items() if k not in _SANS_NOMBRE for t in textes_de(v)] + [ctx.get("company", ""), ctx.get("promoter_name", ""), str((ctx.get("program") or {}).get("name", ""))]
    for t in ecrits:
        for v, _, nature, _ in nombres(t):
            out[nature].add(v)
    return {k: {x for x in v if x is not None} for k, v in out.items()}


def nombres_inventes(texte, ctx, permis_=None):
    """Le nombre de nombres du texte qui ne viennent de nulle part."""
    ok, mois, mauvais = permis_ or permis(ctx), ctx["forecast"]["months"], 0
    for v, precision, nature, (avant, apres) in nombres(texte):
        proche = lambda valeurs: any(abs(v - x) <= precision + 1e-6 for x in valeurs)
        if nature == COMPTE:
            duree_calculee = re.match(r"\s*(?:ans?|années?|exercices?)\b", apres) and (v == YEARS or mois and v * 12 == mois) or re.match(r"\s*mois\b", apres) and v == 12
            rang = v < 100 and re.search(r"(?:année|exercice|an)\s+$", avant)              # « année 6 » : le plan s'arrête avant, même si un 6 est écrit ailleurs
            annee_calculee = rang and v in range(1, YEARS + 1)
            seul = not re.match(r"\s+[^\W\d_]", apres) or re.match(rf"\s+(?:{_LIAISONS})\b", apres)       # un montant sans « MAD », pas « 250 000 clients »
            bon = v in ok[COMPTE] and not rang or duree_calculee or annee_calculee or (v >= 1000 and seul and proche(ok[ARGENT]))
        else:
            bon = proche(ok[nature])
        mauvais += not bon
    return mauvais


# ------------------------------------------------------------------------------------------------------ contrôle et journal
def controler(texte, ctx, permis_=None):
    """Les motifs de refus de ce texte (codes, jamais la valeur) ; liste vide = accepté."""
    out = personnels(texte, [ctx["record"], ctx.get("identity") or {}, ctx.get("promoter_name", ""), ctx.get("company", "")])
    if nombres_inventes(texte, ctx, permis_):
        out.append(NOMBRE)
    if promesse(texte):
        out.append(PROMESSE)
    return out


def consignes(motifs):
    """Ce qu'on redemande au modèle, sans répéter ce qu'il a écrit."""
    return [CONSIGNES[m] for m in motifs if m in CONSIGNES]


def journaliser(refus):
    """refus : [(texte, motifs)]. Une ligne par texte refusé dans audit/, sans la valeur. -> vrai si tout est noté. N'ouvre rien s'il n'y a rien à dire."""
    if not refus:
        return True
    from audit import ErreurJournal, Journal, nouvel_id
    try:
        j = Journal(nouvel_id("dossier"), nouvel_id("session"))
        try:
            for champ, motifs in refus:
                j.ajouter("texte_refuse", "code", champ, "texte_deterministe", motifs=sorted(motifs))
        finally:
            j.fermer()
        return True
    except ErreurJournal as e:
        log.error("contrôles du texte : %s", e)
        return False
