"""Le verrou de domaine : les seules origines (schéma, hôte exact, port) que le navigateur de l'agent peut joindre.

Configuration unique : FUNDPILOT_HOTES_AUTORISES, des origines séparées par des virgules (« https://hote » ou « https://hote:port »). Sans elle, seul le
portail de démonstration est permis. Une copie locale du portail (http://127.0.0.1:port ou localhost, donnée comme adresse de DÉPART par la personne)
est permise pour cette exécution, avec ce port seulement ; FUNDPILOT_PORTAIL_LOCAL=0 l'interdit aussi."""
import ipaddress
import os
import re
from urllib.parse import urlsplit

DEFAUT = "https://basmaagar.github.io"
LOCAUX = ("127.0.0.1", "localhost", "::1")
PORTS = {"https": 443, "http": 80}


def _origine(url):
    """-> (schéma, hôte, port) ou lève ValueError (le port, en particulier, peut être invalide)."""
    u = urlsplit(url)
    return u.scheme.lower(), (u.hostname or "").lower(), u.port or PORTS.get(u.scheme.lower())


def hotes_configures():
    out = set()
    for brut in re.split(r"[,\s]+", os.environ.get("FUNDPILOT_HOTES_AUTORISES") or DEFAUT):
        if not brut:
            continue
        try:
            o = _origine(brut)
        except ValueError:
            o = ("", "", None)
        if o[0] != "https" or not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)*", o[1]) or "@" in brut:
            raise ValueError("FUNDPILOT_HOTES_AUTORISES : chaque entrée s'écrit https://hote ou https://hote:port")
        out.add(o)
    return out


def hote_affichable(url):
    """Ce qu'on peut écrire d'une adresse bloquée : l'hôte seul, jamais le chemin ni les paramètres (ils peuvent porter des valeurs)."""
    try:
        h = _origine(url)[1]
    except ValueError:
        h = ""
    return re.sub(r"[^a-z0-9.:-]", "", h)[:100] or "(sans hôte)"


class Verrou:
    def __init__(self, depart):
        self.permis = hotes_configures()
        try:
            o = _origine(depart)
        except ValueError:
            return
        if o[0] == "http" and o[1] in LOCAUX and os.environ.get("FUNDPILOT_PORTAIL_LOCAL") != "0":
            self.permis = self.permis | {o}

    def motif(self, url):
        """"" si l'adresse est permise, sinon la raison du refus."""
        url = str(url)
        if re.search(r"[\x00-\x20\x7f\\]", url):
            return "adresse_invalide"
        try:
            schema, hote, port = _origine(url)
            if schema not in PORTS:
                return "schema"
            if "@" in urlsplit(url).netloc:
                return "identifiants_dans_l_adresse"
        except ValueError:
            return "adresse_invalide"
        if (schema, hote, port) in self.permis:
            return ""
        schemas = {s for s, h, _ in self.permis if h == hote}
        if schemas:
            return "port" if schema in schemas else "schema"
        try:
            ipaddress.ip_address(hote)
            return "adresse_ip"
        except ValueError:
            return "hote"

    def regles_dns(self):
        """Une seconde barrière dans le navigateur : aucun autre nom d'hôte n'y est résolu."""
        return "MAP * ~NOTFOUND , " + " , ".join(f"EXCLUDE {h}" for h in sorted({f"[{h}]" if ":" in h else h for _, h, _ in self.permis}))
