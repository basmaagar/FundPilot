"""Le relevé avant envoi : la liste exacte de ce qui sera transmis au portail, relue par la personne avant d'approuver.

Les valeurs sont lues dans la page elle-même, au moment où l'agent la quitte puis à l'approbation : ce qui a été corrigé à la main, pré-rempli par le
portail ou mis dans un champ caché y figure aussi. Les pièces sont celles que le portail a acceptées. Le relevé est comparé au récapitulatif du portail :
une valeur affichée que personne n'a saisie est signalée. Il reste en mémoire : ni journal, ni disque, ni modèle."""
import hashlib
import json
import re

from .facts import plain

SAISIES_JS = r"""
() => {
  const T = (e) => (e ? (e.innerText || e.textContent || '').replace(/\s+/g, ' ').trim() : '');
  const nom = (e) => {
    const l = e.id && document.querySelector('label[for="' + CSS.escape(e.id) + '"]'); if (l) return T(l);
    const w = e.closest('label'); if (w) return T(w);
    return e.getAttribute('aria-label') || e.name || e.id || 'champ sans nom';
  };
  const out = [];
  document.querySelectorAll('input, select, textarea').forEach((e) => {
    const t = e.tagName === 'INPUT' ? e.type : e.tagName.toLowerCase();
    if (['button', 'submit', 'reset', 'image', 'file'].includes(t)) return;
    const vu = e.getClientRects().length > 0 && getComputedStyle(e).visibility !== 'hidden';
    const c = { nature: 'champ', libelle: nom(e), valeur: e.value, cache: t === 'hidden' || !vu };
    if (t === 'checkbox' || t === 'radio') {
      if (!e.checked) return;
      const g = t === 'radio' && e.closest('[role=radiogroup], fieldset');
      const titre = g ? T(document.getElementById(g.getAttribute('aria-labelledby'))) || T(g.querySelector('legend')) : '';
      c.nature = t === 'radio' ? 'choix' : 'case'; c.valeur = t === 'radio' ? c.libelle : 'cochée';
      if (t === 'radio') c.libelle = titre || e.name || c.libelle;
    } else if (t === 'select') { c.nature = 'choix'; const o = e.value ? Array.from(e.selectedOptions).map((x) => x.text) : []; c.valeur = o.join(', '); }
    if (t === 'password' && c.valeur) c.valeur = '(masqué)';                   // un mot de passe tapé par la personne n'est jamais relevé
    if (c.valeur.trim()) out.push(c);
  });
  return { page: T(document.querySelector('h1')), saisies: out };
}
"""
RIEN = {"", "-", "—", "non fournie", "manquant", "non renseigne", "neant"}


def _forme(v):
    """Une valeur sans sa mise en forme : « 250 000 MAD » et « 250000 », « 01/02/2024 » et « 2024-02-01 » sont la même."""
    t = re.sub(r"\bmad\b|\bdh\b", " ", plain(v))
    return "".join(re.findall(r"[^\W\d_]+", t)), "".join(re.findall(r"\d+", t)), sorted(re.findall(r"\d+", t))


def meme(a, b):
    (la, ca, ga), (lb, cb, gb) = _forme(a), _forme(b)
    return la == lb and (ca == cb or ga == gb)


class Releve:
    def __init__(self):
        self._pages, self._pieces = {}, {}

    def page(self, lu):
        """Le contenu actuel d'une page : il remplace ce qui avait été lu sur la même page."""
        if lu["saisies"]:
            self._pages[lu["page"]] = [{"page": lu["page"], "nature": s["nature"], "libelle": s["libelle"], "valeur": s["valeur"], "cache": bool(s["cache"])} for s in lu["saisies"]]

    def piece(self, page, libelle, nom, donnees, titre=""):
        self._pieces[(page, libelle)] = {"page": page, "nature": "piece", "libelle": libelle, "valeur": nom, "cache": False, "titre": titre, "taille": len(donnees)}

    def liste(self):
        return [dict(x) for lignes in self._pages.values() for x in lignes] + [dict(x) for x in self._pieces.values()]

    def ecarts(self, paires):
        """Les lignes du récapitulatif du portail dont la valeur n'est pas dans le relevé."""
        connues = [x["valeur"] for x in self.liste()]
        return [{"libelle": str(k), "valeur": str(v)} for k, v in paires if plain(v).strip() not in RIEN and not any(meme(v, c) for c in connues)]


def empreinte(liste, recapitulatif):
    """Ce que la personne approuve : une autre liste, ou un autre récapitulatif, demande une autre approbation."""
    return hashlib.sha256(json.dumps([liste, recapitulatif], ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:32]
