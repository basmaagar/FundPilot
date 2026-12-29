"""Mots de passe et codes personnels : l'agent n'en demande, n'en saisit et n'en garde jamais.

Un champ est reconnu à son type (mot de passe, code à usage unique) ou à son libellé. Dès qu'une page en affiche un, le dépôt s'arrête avant toute
saisie : la question n'est posée à personne, et une réponse qui passerait par un autre chemin est refusée (needs.py, services/portal.py)."""
import re

from .facts import plain

MESSAGE = "Le portail demande un mot de passe ou un code personnel. FundPilot n'en demande et n'en saisit jamais : terminez vous-même la démarche sur le portail."
REFUS = "FundPilot ne demande et ne garde jamais de mot de passe ni de code personnel. Ne le saisissez pas ici."
_MOTS = re.compile(r"mots? de passe|\bpass ?(word|phrase|code)|\bpasswd\b|\bmdp\b|phrase secrete|code (secret|pin|confidentiel|personnel|d acces|d authentification|sms|otp|recu|de "
                   r"(verification|validation|confirmation|securite|connexion))|\b(pin|otp|cvv|cvc|2fa)\b|usage unique|cle (secrete|privee)|double authentification")
_ARABE = re.compile("كلمة (السر|المرور)|الرمز السري|القن السري|رمز (التحقق|التأكيد|الدخول)")


def libelle_secret(texte):
    return bool(_MOTS.search(plain(texte or "")) or _ARABE.search(str(texte or "")))


def ancien_compte_demo(snap, c):
    """TRANSITION : l'ancien site de démonstration affiche lui-même un compte fictif (demo@guichet-demo.example / 000000), saisi par le programme.
    À supprimer, avec les faits « portail.identifiant » et « portail.code_acces », quand le site sans connexion est en ligne."""
    return c.get("id") == "login-code" and not c.get("masque") and plain((snap or {}).get("h1", "")) == "connexion au guichet" and plain(c.get("label", "")) == "code d acces"


def champ_secret(snap, c):
    if c.get("kind") != "textbox" or c.get("id") == "robot-code" or ancien_compte_demo(snap, c):
        return False
    return bool(c.get("secret")) or libelle_secret(c.get("label")) or libelle_secret(c.get("hint"))
