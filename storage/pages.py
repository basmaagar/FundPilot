"""Les deux petites pages que le téléphone peut voir en plus de la page des photos : le test du réseau, et « page non construite ».
Chacune tient en un seul fichier : le serveur de transfert ne livre rien d'autre. Couleurs et polices viennent de web/src/styles/tokens.css,
le fichier de l'interface ; s'il manque, la page reste lisible avec les polices du téléphone."""
import base64
import logging
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOKENS = ROOT / "web" / "src" / "styles" / "tokens.css"
FONTS = ("cormorant-garamond-latin-500-normal", "hanken-grotesk-latin-400-normal", "hanken-grotesk-latin-600-normal")
log = logging.getLogger("fundpilot.phone")

_HTML = """<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="color-scheme" content="only light"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; font-src data:; img-src data:; base-uri 'none'; form-action 'none'">
<link rel="icon" href="data:,"><title>FundPilot - @TITLE@</title><style>@TOKENS@
*{box-sizing:border-box}body{margin:0;min-height:100vh;background:var(--creme);color:var(--texte);font:400 1.05rem/1.6 var(--sans,sans-serif)}
.mark{display:flex;align-items:center;gap:.5rem;margin:0;padding:.7rem 1.1rem 0;font:500 1.5rem/1.2 var(--serif,serif);color:var(--encre)}
main{max-width:480px;margin:0 auto;padding:1.5rem 1.1rem 2rem;text-align:center}
.sign{display:flex;align-items:center;justify-content:center;width:9rem;height:10.5rem;margin:1rem auto 1.8rem;border-radius:4.5rem 4.5rem 0 0}
.sign svg{width:4.5rem;height:4.5rem;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
.ok{background:var(--menthe);color:var(--menthe-texte)}.no{background:var(--rose-clair);color:var(--encre)}
h1{margin:0 0 .9rem;font:500 2.05rem/1.1 var(--serif,serif);color:var(--encre)}p{margin:0 0 1rem}
</style></head><body><p class="mark"><svg width="32" height="32" viewBox="0 0 32 32" aria-hidden="true"><g fill="none" stroke="var(--majorelle)" stroke-width="1.8"><rect x="7" y="7" width="18" height="18"/><rect x="7" y="7" width="18" height="18" transform="rotate(45 16 16)"/></g><circle cx="16" cy="16" r="2.8" fill="var(--safran)"/></svg>FundPilot</p>
<main><div class="sign @KIND@"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="@PATH@"/></svg></div><h1>@TITLE@</h1>@BODY@</main></body></html>"""


def _tokens():
    """Les variables de couleur et trois polices, écrites dans la page."""
    try:
        css = TOKENS.read_text(encoding="utf-8")
        root = re.search(r":root \{.*?\n\}", css, re.S).group(0)
        faces = []
        for face in re.findall(r"@font-face \{.*\}", css):
            name = re.search(r"fonts/([\w-]+)\.woff2", face).group(1)
            if name in FONTS:
                data = base64.b64encode((ROOT / "static" / "fonts" / (name + ".woff2")).read_bytes()).decode()
                faces.append(re.sub(r"url\([^)]*\)", f"url(data:font/woff2;base64,{data})", face))
        return "\n".join(faces + [root])
    except (OSError, AttributeError):
        return ""


def _page(kind, title, path, body):
    out = _HTML
    for k, v in (("@TOKENS@", _tokens()), ("@KIND@", kind), ("@TITLE@", title), ("@PATH@", path), ("@BODY@", body)):
        out = out.replace(k, v)
    return out


PING = _page("ok", "Connecté", "M5 12.5l4.5 4.5L19 7.5", "<p>Ce téléphone peut joindre FundPilot sur l’ordinateur.</p><p>Retournez scanner le vrai QR code.</p>")
NOT_BUILT = _page("no", "Page du téléphone non construite", "M12 5v9M12 18.5v.01",
                  "<p>FundPilot ne peut pas recevoir de photo depuis ce téléphone pour le moment : la page qui sert à les prendre n’a pas été préparée sur l’ordinateur.</p>"
                  "<p>Sur l’ordinateur, ajoutez les photos par fichier ou avec la webcam, ou demandez à la personne qui a installé FundPilot de construire l’interface.</p>")


def phone_page(path):
    """La page des photos construite par « npm --prefix web run build ». Absente : un avertissement dans le journal, et la page qui le dit."""
    if path.is_file():
        return path.read_text(encoding="utf-8")
    log.warning("Page du téléphone non construite : %s est absent. Lancez « npm --prefix web run build », puis relancez FundPilot. "
                "D'ici là, le transfert depuis le téléphone est indisponible.", path)
    return NOT_BUILT
