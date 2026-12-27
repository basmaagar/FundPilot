"""The tools the agent can call, with the guardrails that do not depend on the model being well behaved.

  read_page, list_facts, get_fact, list_documents      reading
  fill, select, set_checked, upload, click             acting on the page (by reference)
  ask_user, hand_to_human                              the person decides or acts
  finish                                               ends the run

Guardrails: a typed value must be grounded in a fact (facts.grounded); declarations are only ticked after the user agreed;
the robot check is never typed by the agent; uploads come from the facts' files; the final submit needs the user's approval
(enforced in browser.Portal.click); every event is logged WITHOUT the values (only the label, the source and the length)."""
import re

from .browser import PortalError

DECLARATION = re.compile(r"atteste|conditions|accepte|certifie|connaissance", re.I)
FILE_NAME = re.compile(r"^[A-Za-z0-9._-]+$")

SPECS = [
    {"name": "read_page", "description": "Describe the current page: headings, alerts and every control with its reference (r1, r2...).", "parameters": {"type": "object", "properties": {}}},
    {"name": "list_facts", "description": "List the keys and descriptions of the facts you may use (values are not shown: use get_fact).", "parameters": {"type": "object", "properties": {}}},
    {"name": "get_fact", "description": "Get the exact value of one fact.", "parameters": {"type": "object", "properties": {"key": {"type": "string"}}, "required": ["key"]}},
    {"name": "list_documents", "description": "List the documents you can upload and whether each one is available.", "parameters": {"type": "object", "properties": {}}},
    {"name": "fill", "description": "Type a value into a text box. 'source' is the fact key (or a list of keys) the value comes from. You may change only its format (digits only, JJ/MM/AAAA, no spaces) or shorten/merge texts, never add information.",
     "parameters": {"type": "object", "properties": {"ref": {"type": "string"}, "value": {"type": "string"}, "source": {"type": "array", "items": {"type": "string"}}}, "required": ["ref", "value", "source"]}},
    {"name": "select", "description": "Choose an option in a drop-down by its visible text. 'source' is the fact the choice is based on.",
     "parameters": {"type": "object", "properties": {"ref": {"type": "string"}, "option": {"type": "string"}, "source": {"type": "array", "items": {"type": "string"}}}, "required": ["ref", "option", "source"]}},
    {"name": "set_checked", "description": "Tick or untick a checkbox or radio button. Declarations (attestation, conditions) need the user's consent first (ask_user kind confirm).",
     "parameters": {"type": "object", "properties": {"ref": {"type": "string"}, "checked": {"type": "boolean"}, "source": {"type": "array", "items": {"type": "string"}}}, "required": ["ref", "checked"]}},
    {"name": "upload", "description": "Upload one of the available documents into a file slot. 'upload_name' (optional) renames the file when the form refuses the name (only letters, digits, . - _).",
     "parameters": {"type": "object", "properties": {"ref": {"type": "string"}, "document": {"type": "string"}, "upload_name": {"type": "string"}}, "required": ["ref", "document"]}},
    {"name": "click", "description": "Click a button or link. The final submit button asks the user for approval first.", "parameters": {"type": "object", "properties": {"ref": {"type": "string"}}, "required": ["ref"]}},
    {"name": "ask_user", "description": "Ask the person something you cannot know (a missing value, a choice, a confirmation, a file). kind: text, choice, confirm or file.",
     "parameters": {"type": "object", "properties": {"question": {"type": "string"}, "kind": {"type": "string", "enum": ["text", "choice", "confirm", "file"]}, "options": {"type": "array", "items": {"type": "string"}}, "document": {"type": "string"}}, "required": ["question", "kind"]}},
    {"name": "report_missing", "description": "A required control or document slot that none of your facts can fill. Report it (label, kind text/choice/file, options) instead of asking: the person is asked once, before the next run. Then go on with the other controls; never click the final submit while something is missing.",
     "parameters": {"type": "object", "properties": {"label": {"type": "string"}, "kind": {"type": "string", "enum": ["text", "choice", "file"]}, "options": {"type": "array", "items": {"type": "string"}}, "hint": {"type": "string"}}, "required": ["label"]}},
    {"name": "hand_to_human", "description": "Hand the browser to the person for something only a human may do (the 'I am not a robot' check). Waits until it is done.", "parameters": {"type": "object", "properties": {"reason": {"type": "string"}}, "required": ["reason"]}},
    {"name": "finish", "description": "End the run when the receipt page is showing (submitted), when something required is missing (needs_info: after report_missing, BEFORE any submit), or when you cannot go on (cannot_continue). Say why.", "parameters": {"type": "object", "properties": {"outcome": {"type": "string", "enum": ["submitted", "cannot_continue", "needs_info"]}, "summary": {"type": "string"}}, "required": ["outcome", "summary"]}},
]
SPEC_NAMES = {s["name"] for s in SPECS}
UNATTENDED = [s for s in SPECS if s["name"] != "ask_user"]     # the run asks nothing: what is missing is reported (report_missing)


MAX_FILE_ASKS = 3          # a document the person did not give (no answer, or a file that cannot be read) is asked for this many times


class Toolbox:
    def __init__(self, portal, facts, ask=None, human=None):
        self.portal, self.facts = portal, facts
        self.ask = ask or (lambda q, kind, options, document: None)
        self.human = human or (lambda reason: portal.wait_for_human_robot_check())
        self.snap = None
        self.events = []
        self.asked = 0
        self.failed_files = {}          # document -> how many times the person was asked for it without giving a readable file
        self.finished = None
        self.blocked_attempts = 0
        self.missing = []               # what the run could not ground (label, kind, options, hint): reported, never asked in the middle of the run

    # ---------------------------------------------------------------- helpers
    def _page(self):
        self.snap = self.portal.snapshot()
        return self.portal.render(self.snap)

    def _control(self, ref):
        for c in (self.snap or {}).get("controls", []):
            if c["ref"] == ref:
                return c
        return {}

    def _log(self, tool, ok, **kw):
        self.events.append({"i": len(self.events) + 1, "tool": tool, "ok": ok, **kw})

    # ---------------------------------------------------------------- dispatcher
    def call(self, name, args):
        args = args or {}
        if name not in SPEC_NAMES:
            return {"ok": False, "error": f"Unknown tool '{name}'."}
        try:
            out = getattr(self, "t_" + name)(**{k: v for k, v in args.items()})
        except PortalError as e:
            self._log(name, False, error=str(e)[:160], ref=args.get("ref"))
            return {"ok": False, "error": str(e)}
        except TypeError as e:
            self._log(name, False, error="bad arguments")
            return {"ok": False, "error": f"Bad arguments for {name}: {e}"}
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
        if c.get("kind") not in (None, "textbox"):
            return {"ok": False, "error": f"{ref} is a {c.get('kind')}, not a text box."}
        ok, why = self.facts.grounded(value, source)
        if not ok:
            self._log("fill", False, ref=ref, label=c.get("label"), source=source, error="not grounded")
            return {"ok": False, "error": "Refused: " + why}
        self.portal.fill(ref, value)
        self._log("fill", True, ref=ref, label=c.get("label"), source=source, chars=len(str(value)))
        return {"ok": True}

    def t_select(self, ref, option, source=None):
        c = self._control(ref)
        srcs = [source] if isinstance(source, str) else list(source or [])
        if not srcs or any(s not in self.facts.items for s in srcs):
            return {"ok": False, "error": "Give the fact(s) this choice is based on (source). Use list_facts, or ask_user."}
        self.portal.select(ref, option)
        self._log("select", True, ref=ref, label=c.get("label"), source=srcs)
        return {"ok": True, "page": self._page()}

    def t_set_checked(self, ref, checked, source=None):
        c = self._control(ref)
        label = c.get("label", "")
        if c.get("id") == "robot":
            self.portal.click_robot()
            self._log("set_checked", True, ref=ref, label=label)
            return {"ok": True, "page": self._page(), "note": "If a verification image appeared, call hand_to_human."}
        if DECLARATION.search(label) and checked and not self.facts.consent:
            self._log("set_checked", False, ref=ref, label=label, error="no consent")
            return {"ok": False, "error": "This is a declaration made in the user's name. Ask the user first (ask_user, kind confirm) and tick it only if they agree."}
        if c.get("kind") == "radio" and checked:
            srcs = [source] if isinstance(source, str) else list(source or [])
            if not srcs or any(s not in self.facts.items for s in srcs):
                return {"ok": False, "error": "Give the fact this choice is based on (source)."}
        self.portal.set_checked(ref, checked)
        self._log("set_checked", True, ref=ref, label=label, source=source)
        return {"ok": True}

    def t_upload(self, ref, document, upload_name=None):
        f = self.facts.files.get(document)
        if not f or not f[2]:
            self._log("upload", False, ref=ref, error="document not available", document=document)
            return {"ok": False, "error": f"The document '{document}' is not available. Ask the user for it (ask_user, kind file)."}
        name, data = f[0], f[1]
        if upload_name:
            if not FILE_NAME.match(upload_name):
                return {"ok": False, "error": "upload_name may only contain letters, digits, . - _"}
            ext = name.rsplit(".", 1)[-1] if "." in name else ""
            name = upload_name if "." in upload_name else f"{upload_name}.{ext}"
        self.portal.upload(ref, name, data)
        label = self._control(ref).get("label")
        page = self._page()
        status = next((c.get("status", "") for c in self.snap["controls"] if c["ref"] == ref), "")
        if not status.startswith("Reçu"):
            self._log("upload", False, ref=ref, label=label, document=document, file=name, error="portal refused the file")
            return {"ok": False, "error": f"The portal refused the file: {status or 'no confirmation'}", "page": page}
        self._log("upload", True, ref=ref, label=label, document=document, file=name)
        return {"ok": True, "page": page}

    def t_click(self, ref):
        c = self._control(ref)
        if c.get("id") == "submit" and self.missing:
            self._log("click", False, ref=ref, label=c.get("label"), error="information missing")
            return {"ok": False, "error": "Something required is still missing (" + ", ".join(m["label"] for m in self.missing[:5]) + "). Do not submit: call finish with outcome needs_info."}
        self.portal.click(ref)
        self._log("click", True, ref=ref, label=c.get("label"), submit=bool(c.get("id") == "submit"))
        return {"ok": True, "page": self._page()}

    # ---------------------------------------------------------------- the person
    def t_ask_user(self, question, kind="text", options=None, document=None):
        fkey = (document or question) if kind == "file" else None
        if fkey and self.failed_files.get(fkey, 0) >= MAX_FILE_ASKS:        # asked enough: stop, and say which document is missing
            self._log("ask_user", False, kind=kind, error="gave up", document=document)
            self.finished = {"outcome": "cannot_continue",
                             "summary": f"Document manquant : {document or question} (demandé {MAX_FILE_ASKS} fois sans fichier lisible)."[:300]}
            return {"ok": False, "error": "The user did not provide this document after several requests. The task is stopped: do not ask again."}
        self.asked += 1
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
        if not any(m["label"] == label for m in self.missing):
            self.missing.append({"label": label, "kind": kind, "options": [o for o in (options or []) if o and not str(o).strip().startswith(("—", "-"))],
                                 "hint": hint or "", "page": page or (self.snap or {}).get("h1", "")})
        self._log("report_missing", True, label=label, kind=kind)
        return {"ok": True}

    def t_hand_to_human(self, reason):
        ok = bool(self.human(reason))
        self._log("hand_to_human", ok)
        return {"ok": ok, "page": self._page(), **({} if ok else {"error": "The person did not complete it in time."})}

    def t_finish(self, outcome, summary):
        self.finished = {"outcome": outcome, "summary": summary[:300]}
        self._log("finish", True, outcome=outcome)
        return {"ok": True}
