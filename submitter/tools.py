"""The tools the agent can call, with the guardrails that do not depend on the model being well behaved.

  read_page, list_facts, get_fact, list_documents      reading
  fill, select, set_checked, upload, click             acting on the page (by reference)
  ask_user, hand_to_human                              the person decides or acts
  finish                                               ends the run

Guardrails: a typed value must be grounded in a fact (facts.grounded); declarations are only ticked after the user agreed;
the robot check is never typed by the agent; uploads come from the facts' files; the final submit needs the user's approval
(enforced in browser.Portal.click). A proposal of the MODEL goes through a stricter door (`call(..., acteur="modele")`): the fixed list and schema of
actions.py, then the values, documents and texts computed by valeurs.py. Every event is logged WITHOUT the values (only the label, the source and the length)."""
import re

from agents.garde import detecter
from audit import ErreurJournal

from . import secrets_interdits as secrets
from . import valeurs
from .actions import ACTIONS, valider
from .browser import DomaineBloque, PortalError
from .facts import DOC_TITLES, plain
from .plafonds import Compteur, PlafondAtteint

DECLARATION = re.compile(r"atteste|conditions|accepte|certifie|connaissance", re.I)
FILE_NAME = re.compile(r"^[A-Za-z0-9._-]+$")

# written by the program: a text proposed by the model is never shown to the person
ACCORD = "Votre accord pour les déclarations sur l'honneur"
DEMANDE_ACCORD = "Je dois cocher les déclarations (attestation sur l'honneur, conditions générales) en votre nom. Confirmez-vous ?"
ROBOT = "Vérification « Je ne suis pas un robot » : seule une personne peut la résoudre."
FINS = {"submitted": "", "cannot_continue": "L'agent n'a pas pu aller plus loin avec ce formulaire.", "needs_info": "Des informations obligatoires manquent."}
REFUS = {"secret field", "robot check refused", "not grounded", "no consent", "information missing", "action_hors_liste", "format_invalide", "unknown tool"}

NOMS = {"tool": "outil", "file": "fichier", "kind": "genre", "submit": "envoi"}          # the event as the page knows it -> the audit log


def _nom_sur(nom, document):
    """A file name FundPilot made goes to the log; one the person chose may carry a name, and does not."""
    from dossier.templates import FILENAMES
    base = str(nom).rsplit(".", 1)[0]
    return nom if base in FILENAMES.values() or base == document or re.match(r"P\d{2}_", base) else "(fichier fourni)"


MAX_FILE_ASKS = 3          # a document the person did not give (no answer, or a file that cannot be read) is asked for this many times


class Toolbox:
    def __init__(self, portal, facts, ask=None, human=None, program=None, plafonds=None, journal=None):
        self.portal, self.facts = portal, facts
        self.ask = ask or (lambda q, kind, options, document: None)
        self.human = human or (lambda reason: portal.wait_for_human_robot_check())
        self.snap = None
        self.events = []
        self.asked = 0
        self.failed_files = {}          # document -> how many times the person was asked for it without giving a readable file
        self.finished = None
        self.blocked_attempts = 0
        self.program, self.acteur, self.journal = program, "code", journal
        self.compteur = Compteur(plafonds, self.noter)
        self.envoi_demande = False
        self.sans_question = ask is None
        self.trace = []                 # every action, refusal and suspicion, without any value: what the audit log received
        self.injections = 0
        self.reponses = {}              # control label -> fact key of the answer the person gave for it (questions proposed by the model)
        self.missing = []               # what the run could not ground (label, kind, options, hint): reported, never asked in the middle of the run

    # ---------------------------------------------------------------- helpers
    def _page(self):
        self.snap = self.portal.snapshot()
        self.relever()
        if not self.finished and self._page_secrete():
            self._log("read_page", False, error="secret field")
            self.finished = {"outcome": "cannot_continue", "summary": secrets.MESSAGE}      # le dépôt s'arrête ici : rien n'est demandé ni saisi
        return self.portal.render(self.snap)

    def _page_secrete(self):
        return any(secrets.champ_secret(self.snap, c) for c in (self.snap or {}).get("controls", []))

    def noter(self, type_, cible="", resultat="", acteur=None, **detail):
        """One line of the audit log (audit/). `detail`: codes and counts written by the program, never a value nor a text of the page.
        When the log cannot be written ErreurJournal goes up and stops the run: no action without a trace."""
        if self.journal:
            self.journal.ajouter(type_, acteur or self.acteur, cible, resultat, **detail)
        self.trace.append({"type": type_, "acteur": acteur or self.acteur, "cible": cible, "resultat": resultat, "detail": detail})

    def _agir(self, outil, c, faire, *args):
        """Act on the page. The intention is written down first, the outcome by _log: a crash in between still leaves a trace."""
        self.noter("action_agent", c.get("label") or "", "engage", outil=outil)
        return faire(*args)

    def suspecter(self, ou, motifs, acteur="code"):
        self.injections += 1
        self.noter("injection_suspectee", ou, "ignoree", acteur, motifs=list(motifs))

    def relever(self):
        """Write down what the browser noticed on its own since the last call."""
        while getattr(self.portal, "suspects", None):
            self.suspecter(*self.portal.suspects.pop(0))
        while getattr(self.portal, "blocages", None):
            hote, motif, quoi = self.portal.blocages.pop(0)
            self.noter("domaine_bloque", hote, "bloque", "code", motif=motif, quoi=quoi)

    def _control(self, ref):
        for c in (self.snap or {}).get("controls", []):
            if c["ref"] == ref:
                return c
        return {}

    def _log(self, tool, ok, refus=False, **kw):
        e = {"i": len(self.events) + 1, "tool": tool, "ok": ok, **kw}
        self.events.append(e)
        refus = not ok and (refus or kw.get("error") in REFUS)
        self.noter("action_refusee" if refus else "action_agent", kw.get("label") or "", "refusee" if refus else "ok" if ok else "echec",
                   **{NOMS.get(k, k): (_nom_sur(v, e.get("document")) if k == "file" else v) for k, v in e.items() if k not in ("label", "chars", "ok") and v is not None})

    # ---------------------------------------------------------------- dispatcher
    def call(self, name, args, acteur="code"):
        self.acteur = acteur
        try:
            cle, modele = self._cle(name, args), acteur == "modele"
            if name != "ask_user":                          # the person may leave questions unanswered; files have their own limit
                self.compteur.tentative(cle, modele)
            avant = len(self.events)
            out = self._modele(name, args) if modele else self._call(name, args)
            if not out.get("ok") and len(self.events) == avant:              # refused before any step was counted: still written down
                self.noter("action_refusee", cle[2], "refusee", outil=name if name in ACTIONS else "inconnue")
            if not out.get("ok"):
                self.compteur.echec(cle, modele)
            return out
        finally:
            self.acteur = "code"
            self.relever()

    def _cle(self, name, args):
        """What is being tried: the same action on the same control, whatever its reference became since."""
        a = args if isinstance(args, dict) else {}
        return (str(name)[:40], (self.snap or {}).get("h1", ""), str(self._control(a.get("ref")).get("label") or a.get("document") or a.get("ref") or "")[:200])

    def _refuser(self, name, code):
        """A proposal of the model that the program does not run."""
        outil = name if name in ACTIONS else "inconnue"                # an invented name may hold anything: it is not written down
        self._log(outil, False, error=code, refus=True)
        return {"ok": False, "refus": True, "error": f"Refused: {code}."}

    def _modele(self, name, args):
        args = {} if args is None else args
        code = valider(name, args, self.sans_question)
        if code:
            return self._refuser(name, code)
        c = self._control(args.get("ref")) if "ref" in args else {}
        if "ref" in args and not c:
            return self._refuser(name, "repère absent de la page")
        try:
            out = self._call(name, self._imposer(name, args, c))
        except valeurs.Refus as e:
            return self._refuser(name, str(e))
        if name == "ask_user" and out.get("fact_key"):
            self.reponses[c.get("label")] = out["fact_key"]
        out = {k: v for k, v in out.items() if k in ("ok", "page", "error", "note", "facts", "documents")}      # no answer, no value
        if "documents" in out:
            out["documents"] = [{k: d[k] for k in ("document", "title", "available")} for d in out["documents"]]
        if not out.get("ok") and self.events and not self.events[-1]["ok"]:
            out["error"] = str(self.events[-1].get("error") or "failed")     # the short code: a browser message may quote the typed value
        return out

    def _imposer(self, name, args, c):
        """The arguments the program uses, computed from the record: the model only pointed at a control."""
        ref, libelle, sorte = args.get("ref"), c.get("label", ""), c.get("kind")
        if name == "fill" and c.get("id") == "robot-code":
            return {"ref": ref, "value": "", "source": []}                   # t_fill refuses it, whatever the value
        if name in ("fill", "select"):
            if sorte != ("select" if name == "select" else "textbox"):
                raise valeurs.Refus("ce n'est pas l'action de ce champ")
            v, src = valeurs.pour_champ(self.facts, self.snap, c, args["source"], self.reponses)
            return {"ref": ref, "value" if name == "fill" else "option": str(v), "source": src}
        if name == "set_checked":
            if sorte == "radio":
                return {"ref": ref, "checked": True, "source": valeurs.pour_radio(self.facts, self.snap, c, self.program)}
            if sorte != "checkbox":
                raise valeurs.Refus("ce repère n'est pas une case")
            if c.get("id") != "robot" and not self.facts.consent:            # whatever the label says, an unknown box commits the person
                raise valeurs.Refus("la personne n'a pas donné son accord")
            return {"ref": ref, "checked": True}
        if name == "upload":
            doc = valeurs.document_pour(c)
            nom = valeurs.nom_de_fichier(doc, (self.facts.files.get(doc) or (None,))[0])
            return {"ref": ref, "document": doc, **({"upload_name": nom} if nom else {})}
        if name == "click":
            if sorte not in ("button", "link"):
                raise valeurs.Refus("ce repère n'est ni un bouton ni un lien")
            return {"ref": ref}
        if name in ("ask_user", "report_missing"):
            if sorte not in ("textbox", "select", "file", "checkbox") or c.get("id") in ("robot", "robot-code"):
                raise valeurs.Refus("ce repère ne se demande pas à la personne")
            genre = {"select": "choice", "file": "file", "checkbox": "confirm"}.get(sorte, "text")
            if name == "report_missing":
                return {"label": ACCORD if genre == "confirm" else libelle, "kind": genre, "options": c.get("options", []), "hint": c.get("hint")}
            if genre == "confirm":
                return {"question": DEMANDE_ACCORD, "kind": genre}
            if genre == "file":
                try:
                    doc = valeurs.document_pour(c)
                except valeurs.Refus:
                    doc = f"slot_{ref}"
                return {"question": f"Il me manque : {libelle}. Indiquez le chemin du fichier à joindre.", "kind": genre, "document": doc}
            return {"question": f"Que dois-je saisir pour « {libelle} » ?", "kind": genre, "options": c.get("options", [])}
        if name == "hand_to_human":
            if not any(x.get("kind") == "image" or x.get("id") == "robot" for x in (self.snap or {}).get("controls", [])):
                raise valeurs.Refus("aucune vérification n'est affichée")
            return {"reason": ROBOT}
        if name == "finish":
            return {"outcome": args["outcome"], "summary": FINS[args["outcome"]]}
        return {}

    def _call(self, name, args):
        args = args or {}
        if name not in ACTIONS:
            self._log("inconnue", False, error="unknown tool")
            return {"ok": False, "error": f"Unknown tool '{name}'."}
        try:
            out = getattr(self, "t_" + name)(**{k: v for k, v in args.items()})
        except PortalError as e:
            self._log(name, False, error=str(e)[:160], ref=args.get("ref"), refus=isinstance(e, DomaineBloque))
            return {"ok": False, "error": str(e)}
        except TypeError as e:
            self._log(name, False, error="bad arguments")
            return {"ok": False, "error": f"Bad arguments for {name}: {e}"}
        except (PlafondAtteint, ErreurJournal):
            raise
        except Exception as e:                          # a browser hiccup must not crash the run
            self._log(name, False, error=type(e).__name__)
            return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:200]}"}
        return out

    # ---------------------------------------------------------------- reading
    def t_read_page(self):
        return {"ok": True, "page": self._page()}

    def t_list_facts(self):
        return {"ok": True, "facts": self.facts.listing()}

    def t_get_fact(self, key):
        v = self.facts.get(key)
        if v is None:
            return {"ok": False, "error": f"No fact '{key}'. Use list_facts, or ask_user."}
        self._log("get_fact", True, source=key)
        return {"ok": True, "key": key, "value": v}

    def t_list_documents(self):
        return {"ok": True, "documents": self.facts.doc_listing()}

    # ---------------------------------------------------------------- acting
    def t_fill(self, ref, value, source=None):
        c = self._control(ref)
        if c.get("id") == "robot-code":
            self._log("fill", False, ref=ref, error="robot check refused")
            return {"ok": False, "error": "Only the person may solve the verification. Call hand_to_human."}
        if secrets.champ_secret(self.snap, c):
            self._log("fill", False, ref=ref, error="secret field")
            return {"ok": False, "error": "Passwords and personal codes are never typed. Call finish with cannot_continue."}
        if c.get("kind") not in (None, "textbox"):
            return {"ok": False, "error": f"{ref} is a {c.get('kind')}, not a text box."}
        ok, why = self.facts.grounded(value, source)
        if not ok:
            self._log("fill", False, ref=ref, label=c.get("label"), source=source, error="not grounded")
            return {"ok": False, "error": "Refused: " + why}
        self._agir("fill", c, self.portal.fill, ref, value)
        self._log("fill", True, ref=ref, label=c.get("label"), source=source, chars=len(str(value)))
        return {"ok": True}

    def t_select(self, ref, option, source=None):
        c = self._control(ref)
        srcs = [source] if isinstance(source, str) else list(source or [])
        if not srcs or any(s not in self.facts.items for s in srcs):
            return {"ok": False, "error": "Give the fact(s) this choice is based on (source). Use list_facts, or ask_user."}
        self._agir("select", c, self.portal.select, ref, option)
        self._log("select", True, ref=ref, label=c.get("label"), source=srcs)
        return {"ok": True, "page": self._page()}

    def t_set_checked(self, ref, checked, source=None):
        c = self._control(ref)
        label = c.get("label", "")
        if c.get("id") == "robot":
            self._agir("set_checked", c, self.portal.click_robot)
            self._log("set_checked", True, ref=ref, label=label)
            return {"ok": True, "page": self._page(), "note": "If a verification image appeared, call hand_to_human."}
        if DECLARATION.search(label) and checked and not self.facts.consent:
            self._log("set_checked", False, ref=ref, label=label, error="no consent")
            return {"ok": False, "error": "This is a declaration made in the user's name. Ask the user first (ask_user, kind confirm) and tick it only if they agree."}
        if c.get("kind") == "radio" and checked:
            srcs = [source] if isinstance(source, str) else list(source or [])
            if not srcs or any(s not in self.facts.items for s in srcs):
                return {"ok": False, "error": "Give the fact this choice is based on (source)."}
        self._agir("set_checked", c, self.portal.set_checked, ref, checked)
        self._log("set_checked", True, ref=ref, label=label, source=source)
        return {"ok": True}

    def t_upload(self, ref, document, upload_name=None):
        f = self.facts.files.get(document)
        if not f or not f[2]:
            self._log("upload", False, ref=ref, error="document not available", document=document)
            return {"ok": False, "error": f"The document '{document}' is not available. Ask the user for it (ask_user, kind file)."}
        name, data = f[0], f[1]
        motifs = detecter(name)
        if motifs:                                          # an order written in a file name: the portal and the log only see a neutral name
            self.suspecter("nom de fichier", motifs)
            ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
            name, upload_name = document + ("." + ext if re.fullmatch(r"[a-z0-9]{2,4}", ext) else ".pdf"), None
        if upload_name:
            if not FILE_NAME.match(upload_name):
                return {"ok": False, "error": "upload_name may only contain letters, digits, . - _"}
            ext = name.rsplit(".", 1)[-1] if "." in name else ""
            name = upload_name if "." in upload_name else f"{upload_name}.{ext}"
        self.compteur.fichier()
        self._agir("upload", self._control(ref), self.portal.upload, ref, name, data)
        label = self._control(ref).get("label")
        page = self._page()
        status = next((c.get("status", "") for c in self.snap["controls"] if c["ref"] == ref), "")
        if not status.startswith("Reçu"):
            self._log("upload", False, ref=ref, label=label, document=document, file=name, error="portal refused the file")
            return {"ok": False, "error": f"The portal refused the file: {status or 'no confirmation'}", "page": page}
        releve = getattr(self.portal, "releve", None)
        if releve:
            releve.piece(self.snap.get("h1", ""), label, name, data, DOC_TITLES.get(document, "Pièce fournie"))
        self._log("upload", True, ref=ref, label=label, document=document, file=name)
        return {"ok": True, "page": page}

    def t_click(self, ref):
        c = self._control(ref)
        final = c.get("id") == "submit" or (c.get("kind") == "button" and bool(re.search(r"\b(soumettre|envoyer|deposer|transmettre)\b", plain(c.get("label") or ""))))
        if final and self.missing:
            self._log("click", False, ref=ref, label=c.get("label"), error="information missing")
            return {"ok": False, "error": "Something required is still missing (" + ", ".join(m["label"] for m in self.missing[:5]) + "). Do not submit: call finish with outcome needs_info."}
        self._agir("click", c, self.portal.click, ref)      # raises when the person does not approve the final submit
        if final:
            self.envoi_demande = True
            self.noter("envoi", getattr(self.portal, "hote", ""), "demande", "code")
        self._log("click", True, ref=ref, label=c.get("label"), submit=final)
        return {"ok": True, "page": self._page()}

    # ---------------------------------------------------------------- the person
    def t_ask_user(self, question, kind="text", options=None, document=None):
        if secrets.libelle_secret(question) or self._page_secrete():
            self._log("ask_user", False, kind=kind, error="secret field")
            return {"ok": False, "error": "A password or a personal code is never asked for. Call finish with cannot_continue."}
        fkey = (document or question) if kind == "file" else None
        if fkey and self.failed_files.get(fkey, 0) >= MAX_FILE_ASKS:        # asked enough: stop, and say which document is missing
            self._log("ask_user", False, kind=kind, error="gave up", document=document)
            self.finished = {"outcome": "cannot_continue",
                             "summary": f"Document manquant : {document or question} (demandé {MAX_FILE_ASKS} fois sans fichier lisible)."[:300]}
            return {"ok": False, "error": "The user did not provide this document after several requests. The task is stopped: do not ask again."}
        self.asked += 1
        with self.compteur.pause():
            ans = self.ask(question, kind, options or [], document)
        if ans is None or ans == "":
            if fkey:
                self.failed_files[fkey] = self.failed_files.get(fkey, 0) + 1
            self._log("ask_user", False, kind=kind, error="no answer")
            return {"ok": False, "error": "The user did not answer. If you cannot go on without it, finish with cannot_continue."}
        if kind == "confirm":
            yes = ans is True or str(ans).strip().lower() in ("oui", "yes", "y", "ok", "true")
            if yes and re.search(r"d[ée]clar|atteste|condition", question, re.I):
                self.facts.consent = True
            self.noter("consentement", "declarations", "accorde" if yes else "refuse", "utilisateur")
            self._log("ask_user", True, kind=kind, answer="yes" if yes else "no")
            return {"ok": True, "answer": "yes" if yes else "no"}
        if kind == "file":
            import os
            path = str(ans)
            try:
                with open(path, "rb") as fh:
                    data = fh.read(6 * 1024 * 1024)
            except OSError:
                self.failed_files[fkey] = self.failed_files.get(fkey, 0) + 1
                self._log("ask_user", False, kind=kind, error="file not readable")
                return {"ok": False, "error": "That file could not be read."}
            doc = document or f"user_file_{self.asked}"
            self.facts.files[doc] = (os.path.basename(path), data, True)
            self._log("ask_user", True, kind=kind, document=doc)
            return {"ok": True, "document": doc, "note": "Now upload it with upload(ref, document)."}
        key = self.facts.add_answer(str(ans))
        self._log("ask_user", True, kind=kind, source=key)
        return {"ok": True, "answer": str(ans), "fact_key": key}

    def t_report_missing(self, label, kind="text", options=None, hint=None, page=None):
        """A required control no fact can fill. The run goes on with the rest, then stops BEFORE the submit button."""
        if secrets.libelle_secret(label) or self._page_secrete():                   # never listed as something the person could give to FundPilot
            self._log("report_missing", False, kind=kind, error="secret field")
            return {"ok": False, "error": "A password or a personal code is never asked for. Call finish with cannot_continue."}
        if not any(m["label"] == label for m in self.missing):
            self.missing.append({"label": label, "kind": kind, "options": [o for o in (options or []) if o and not str(o).strip().startswith(("—", "-"))],
                                 "hint": hint or "", "page": page or (self.snap or {}).get("h1", "")})
        self._log("report_missing", True, label=label, kind=kind)
        return {"ok": True}

    def t_hand_to_human(self, reason):
        with self.compteur.pause():
            ok = bool(self.human(reason))
        self._log("hand_to_human", ok)
        return {"ok": ok, "page": self._page(), **({} if ok else {"error": "The person did not complete it in time."})}

    def t_finish(self, outcome, summary):
        self.finished = {"outcome": outcome, "summary": summary[:300]}
        self._log("finish", True, outcome=outcome)
        return {"ok": True}
