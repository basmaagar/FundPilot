"""FastAPI : un point d'entrée par action d'écran. Chaque écriture renvoie la vue à jour ; aucune règle métier n'est ici.

Protection d'une application locale : hôte 127.0.0.1 / localhost seulement (pas de « DNS rebinding »), origine de l'interface seulement, aucun
partage CORS, cookie SameSite=Strict, en-tête X-FundPilot et jeton de session exigés pour écrire et pour suivre l'agent, la revue ou la caméra, corps
limité à 25 Mo, journaux sans aucune valeur saisie."""
import asyncio
import logging
import mimetypes
import os
import re
import threading
import traceback
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, FastAPI, File, Form, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException
from starlette.formparsers import MultiPartParser
from starlette.middleware.trustedhost import TrustedHostMiddleware

from services import ServiceError, aide, dossier, goal, identity, portal, programme, revue, runtime, snippets, tracker
from rag.gemini import api_key
from services.local import known_identity

from .sessions import TTL_S, Session, Store

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "web" / "dist"
COOKIE, MAX_BODY = "fp_sid", 25 * 1024 * 1024
CSP = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; media-src 'self' blob:; object-src 'none'; "
       "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
HOSTS = ("127.0.0.1", "localhost")
STREAMS = re.compile(r"/api/(portal(/[^/]+)?|identity/live/frame|revue/.+)/?")      # relevés en continu : l'agent de dépôt, la caméra et la revue
HEADERS = {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Content-Security-Policy": CSP}
log = logging.getLogger("fundpilot.api")
store = Store()
MultiPartParser.spool_max_size = MAX_BODY + 1              # un fichier reçu reste en mémoire : par défaut, au-delà de 1 Mo, il passerait par le disque
mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("text/javascript", ".js")               # le registre de Windows donne parfois text/plain


# ---------------------------------------------------------------- barrières
class TooLarge(Exception):
    pass


def _ui_origin():
    """L'origine de l'interface en développement (Vite), seulement si FUNDPILOT_UI_ORIGIN la donne, et locale. Sinon : celle de l'API même."""
    o = os.environ.get("FUNDPILOT_UI_ORIGIN", "").strip().rstrip("/")
    return o if re.fullmatch(r"http://(127\.0\.0\.1|localhost):\d{1,5}", o) else None


def _foreign(head):
    """La requête vient-elle d'une autre page que l'interface ? Le navigateur écrit lui-même ces deux en-têtes : une page ne peut pas mentir."""
    origin = head.get("origin")
    if origin is not None and origin not in {"http://" + head.get("host", ""), _ui_origin()}:
        return True
    return head.get("sec-fetch-site", "none") not in ("same-origin", "none")


class Guard:
    """Hôte, origine, jeton de session, taille du corps, en-tête d'écriture, en-têtes de sécurité, et erreurs imprévues journalisées sans leur message (il peut contenir une saisie)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        head, size, started = {k.decode().lower(): v.decode("latin-1") for k, v in scope["headers"]}, 0, False

        async def refuse(status, text, **more):
            await JSONResponse({"error": text, **more}, status, headers=HEADERS)(scope, receive, reply)

        async def limited():
            nonlocal size
            m = await receive()
            size += len(m.get("body") or b"")
            if size > MAX_BODY:
                raise TooLarge
            return m

        async def reply(m):
            nonlocal started
            if m["type"] == "http.response.start":
                started = True
                m["headers"] = [*m.get("headers", []), *((k.lower().encode(), v.encode()) for k, v in HEADERS.items())]
                if scope["path"].startswith("/api/"):
                    m["headers"].append((b"cache-control", b"no-store"))
            await send(m)

        writes, path = scope["method"] not in ("GET", "HEAD"), scope["path"]
        if head.get("host", "").rsplit(":", 1)[0] not in HOSTS:
            return await refuse(400, "Requête refusée.")
        # une page extérieure peut ouvrir l'interface par un lien, jamais appeler l'API ni écrire
        if (head.get("origin") is not None or path.startswith("/api") or writes) and _foreign(head):
            return await refuse(403, "Requête refusée.")
        if writes and head.get("x-fundpilot") != "1":
            return await refuse(403, "Requête refusée.")
        if (writes or STREAMS.fullmatch(path)) and not store.knows(Request(scope).cookies.get(COOKIE), head.get("x-fundpilot-token")):
            return await refuse(403, "La session a changé. Réessayez.", code="jeton")
        length = head.get("content-length", "0")
        if not length.isdigit() or int(length) > MAX_BODY:
            return await refuse(413, "Le fichier dépasse 25 Mo.")
        try:
            await self.app(scope, limited, reply)
        except TooLarge:
            if not started:
                await refuse(413, "Le fichier dépasse 25 Mo.")
        except Exception as e:
            last = traceback.extract_tb(e.__traceback__)[-1]
            log.error("erreur %s dans %s:%s", type(e).__name__, Path(last.filename).name, last.lineno)
            if not started:
                await refuse(500, "Une erreur inattendue s'est produite. Réessayez.")


async def _sweeper():
    while True:
        await asyncio.sleep(60)
        try:
            await asyncio.to_thread(store.sweep)
        except Exception as e:
            log.error("nettoyage : %s", type(e).__name__)


@asynccontextmanager
async def lifespan(_):
    task = asyncio.create_task(_sweeper())
    yield
    task.cancel()
    await asyncio.to_thread(store.close)                    # agents arrêtés, dossiers temporaires et images effacés


app = FastAPI(title="FundPilot", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(HOSTS))
app.add_middleware(Guard)                                   # ajouté en dernier : le plus à l'extérieur


@app.exception_handler(ServiceError)
async def _expected(_, e):
    return JSONResponse({"error": str(e)}, 400)


@app.exception_handler(RequestValidationError)
async def _invalid(_, e):
    return JSONResponse({"error": "Requête non valide."}, 422)   # sans renvoyer la valeur reçue


@app.exception_handler(HTTPException)
async def _http(_, e):
    return JSONResponse({"error": "Introuvable." if e.status_code == 404 else "Requête refusée."}, e.status_code)


async def session(request: Request, response: Response):
    old = request.cookies.get(COOKIE)
    sid, s = store.get(old)
    if sid != old:
        response.set_cookie(COOKIE, sid, max_age=TTL_S, httponly=True, samesite="strict", path="/api")
    while not s.lock.acquire(blocking=False):               # une action à la fois par session, sans occuper de fil d'exécution en attendant
        await asyncio.sleep(0.02)
    try:
        identity.purge_images(s.ss)
        yield s
    finally:
        s.lock.release()


S = Annotated[Session, Depends(session, scope="function")]
Data = Annotated[dict[str, Any], Body()]
api = APIRouter(prefix="/api")


# ---------------------------------------------------------------- session
def session_view(ss):
    return {"route": (ss.get("goal_route") or {}).get("name"), "verified": identity.verified(ss)}


@api.get("/session")
def get_session(s: S):
    return session_view(s.ss)


@api.get("/session/token")
def session_token(s: S):
    """Le jeton de la page : elle le garde en mémoire et le renvoie dans X-FundPilot-Token. Une autre origine ne peut pas lire cette réponse."""
    return {"token": s.token}


@api.post("/session/open")
def open_page(s: S):
    """Appelé une fois à chaque chargement de la page, avant tout affichage : ce qui est sensible ne survit pas à un rechargement."""
    ss = s.ss
    identity.forget_private(ss)
    portal.forget_private(ss)
    A = runtime.get_assistant()
    for pid, files in list(A.dossier_files(s.thread).items()):      # le pack d'e-mail gardait une copie des pièces
        A.set_dossier_files(s.thread, pid, {n: b for n, b in files.items() if not n.startswith("pieces/")})
    return {**session_view(ss), "runs": portal.actifs(ss)}


@api.post("/session/reset")
def reset(request: Request, response: Response):
    store.drop(request.cookies.get(COOKIE))
    response.delete_cookie(COOKIE, path="/api")
    return {"route": None, "verified": False}


# ---------------------------------------------------------------- programme et objectif
@api.get("/programme")
def get_programme(s: S):
    return programme.view(s.ss)


@api.post("/programme")
def post_programme(s: S, data: Data):
    if "pick" in data:
        programme.choose(s.ss, data["pick"])
    if isinstance(data.get("values"), dict):
        programme.answer(s.ss, data["values"])
    return programme.view(s.ss)


@api.post("/programme/continue")
def programme_continue(s: S):
    programme.proceed(s.ss)
    return session_view(s.ss)


@api.get("/goal")
def get_goal(s: S):
    return goal.view(s.ss, runtime.get_delivery())


@api.post("/goal")
def post_goal(s: S, data: Data):
    dlv = runtime.get_delivery()
    goal.act(s.ss, data.get("action"), data, dlv)
    return goal.view(s.ss, dlv)


# ---------------------------------------------------------------- identité
@api.get("/identity")
def get_identity(s: S):
    return identity.view(s.ss)


def _reset_thread(s):
    """L'assistant garde une copie de l'identité : elle part avec elle. Les réponses de l'étape Piste seront redonnées au nouveau fil."""
    runtime.get_assistant().delete(s.thread)
    s.thread = Session().thread
    s.ss.pop("_goal_sig", None)


@api.post("/identity/{action}")
def identity_action(s: S, action: str, data: Annotated[dict[str, Any] | None, Body()] = None):
    ss, data = s.ss, data or {}
    if action == "consent":
        identity.consent(ss, data.get("agree") is True)
    elif action == "forget":
        identity.forget(ss)
        revue.oublier(ss)
        _reset_thread(s)
    elif action == "settings":
        identity.set_settings(ss, data)
    elif action == "live":
        identity.start_live(ss, data.get("side"), data.get("source", "0"))
    elif action == "clear":
        identity.clear_photos(ss)
    elif action == "phone":
        identity.phone_link(ss, data.get("host"))
    elif action == "phone-take":
        identity.take_phone(ss)
    elif action == "read":
        identity.read(ss)
    elif action == "confirm":
        identity.confirm(ss, data)
        A = runtime.get_assistant()
        if A.started(s.thread):                             # les données corrigées remplacent celles que l'assistant connaissait
            A.set_identity(s.thread, dossier.identity_of(ss))
    elif action == "poses":
        identity.new_poses(ss)
    elif action == "save":
        if "confirmed" not in ss or "face" not in ss:
            raise ServiceError("Il n'y a pas encore de résultat à enregistrer.")
        return {"path": str(identity.save_decision(identity.decision(ss)))}
    elif action == "continue":
        if not identity.verified(ss):
            raise ServiceError("L'identité doit être vérifiée pour créer le dossier.")
        identity.drop_images(ss)                            # vérification terminée : les images ne servent plus
        return session_view(ss)
    else:
        raise HTTPException(404)
    return identity.view(ss)


@api.delete("/identity/live")
def stop_live(s: S):
    identity.stop_live(s.ss)
    return identity.view(s.ss)


@api.post("/identity/photo/{side}")
def identity_photo(s: S, side: str, file: Annotated[UploadFile, File()]):
    identity.set_photo(s.ss, side, file.file.read())
    return identity.view(s.ss)


@api.post("/identity/face/check")
def identity_face(s: S, file: Annotated[UploadFile | None, File()] = None):
    identity.set_face(s.ss, file.file.read() if file else None)
    return identity.view(s.ss)


@api.post("/identity/pose/{i}")
def identity_pose(s: S, i: int, file: Annotated[UploadFile, File()]):
    identity.set_pose(s.ss, i, file.file.read())
    if identity.verified(s.ss):
        identity.end_verification(s.ss)
    return identity.view(s.ss)


@api.get("/identity/image/{kind}/{side}")
def identity_image(s: S, kind: str, side: str):
    data = identity.image(s.ss, kind, side) if kind in ("card", "live") else None
    if data is None:
        raise HTTPException(404)
    return Response(data, media_type="image/jpeg")


@api.get("/identity/live/frame")
def live_frame(s: S):
    data = (s.ss.get("live_job") or {}).get("frame")
    return Response(data, media_type="image/jpeg") if data else Response(status_code=204)


# ---------------------------------------------------------------- dossier
def _state(s):
    A = runtime.get_assistant()
    state = dossier.sync(s.ss, A, s.thread)
    dossier.merge_selection(s.ss, state, dossier.programme_ids(state.get("profile", {})))
    return A, state


def _dossier_view(s, message="", errors=()):
    A, state = _state(s)
    tracker.follow(s.ss)
    v = dossier.view(s.ss, state, runtime.get_llm() is not None)
    for pid, out in s.ss.get("dossier_out", {}).items():        # le pack d'e-mail suit les pièces ajoutées ou retirées
        if pid in s.ss["sel_programs"]:
            d = dossier.Desk(s.ss, state, pid)
            A.set_dossier_files(s.thread, pid, dossier.pack_files(out, d.needs, d.held))
    return {**v, "message": message, "errors": list(errors)}


@api.get("/dossier")
def get_dossier(s: S):
    return _dossier_view(s)


@api.post("/dossier/programmes")
def dossier_programmes(s: S, data: Data):
    dossier.set_programmes(s.ss, _state(s)[1], data.get("ids"))
    return _dossier_view(s)


@api.post("/dossier/profile")
def dossier_profile(s: S, data: Data):
    A, _ = _state(s)
    dossier.set_profile(s.ss, A, s.thread, data)
    return _dossier_view(s, "Profil enregistré.")


@api.post("/dossier/{pid}/plan")
def dossier_plan(s: S, pid: str, file: Annotated[UploadFile, File()]):
    msg = dossier.load_plan(dossier.Desk(s.ss, _state(s)[1], pid), file.filename or "", file.file.read(), runtime.get_llm())
    return _dossier_view(s, msg)


@api.post("/dossier/{pid}/pieces/{piece}")
def add_piece(s: S, pid: str, piece: str, file: Annotated[UploadFile, File()]):
    dossier.add_piece(dossier.Desk(s.ss, _state(s)[1], pid), piece, file.filename or "", file.file.read())
    return _dossier_view(s)


@api.delete("/dossier/{pid}/pieces/{piece}")
def remove_piece(s: S, pid: str, piece: str):
    dossier.Desk(s.ss, _state(s)[1], pid).held.pop(piece, None)
    return _dossier_view(s)


def _build(s, pid, gaps):
    if (s.ss.get("build", {}).get(pid) or {}).get("running"):
        raise ServiceError("La construction est déjà en cours.")
    work = dossier.build_job(dossier.Desk(s.ss, _state(s)[1], pid), gaps)
    job = {"running": True, "fraction": 0.0, "text": "Préparation...", "error": ""}
    s.ss.setdefault("build", {})[pid] = job
    ss, thread = s.ss, s.thread

    def run():                                              # hors du verrou : l'écran suit la progression
        try:
            out = work(runtime.get_llm(), lambda f, t: job.update(fraction=min(f, 1.0), text=t))
            with s.lock:
                if s.thread == thread and ss.get("build", {}).get(pid) is job:      # la session n'a pas été effacée entre-temps
                    ss.setdefault("dossier_out", {})[pid] = out
                    tracker.note_event(tracker.dossier_built, pid)
        except Exception as e:
            log.error("construction : %s", type(e).__name__)
            job["error"] = "La construction a échoué. Réessayez."
        finally:
            job["running"] = False
    threading.Thread(target=run, daemon=True).start()


@api.post("/dossier/{pid}/{action}")
def dossier_action(s: S, pid: str, action: str, data: Annotated[dict[str, Any] | None, Body()] = None):
    data, msg, errs = data or {}, "", []
    if action == "documents":
        dossier.set_documents(s.ss, _state(s)[1], pid, data.get("ids"))
    elif action == "build":
        _build(s, pid, data.get("gaps") is True)
    elif action in ("fiche", "suggest", "cv", "cv-profile", "balance", "specimens"):
        desk = dossier.Desk(s.ss, _state(s)[1], pid)
        if action == "fiche":
            errs = dossier.fill(desk, data)
        elif action == "suggest":
            msg = dossier.suggest(desk, runtime.get_llm())
        elif action == "cv":
            dossier.set_cv(desk, data)
        elif action == "cv-profile":
            dossier.propose_cv(desk, runtime.get_llm())
        elif action == "balance":
            dossier.balance(desk, data.get("key"))
        else:
            dossier.add_specimens(desk)
    else:
        raise HTTPException(404)
    return _dossier_view(s, msg, errs)


@api.get("/dossier/{pid}/files/{name}")
def dossier_file(s: S, pid: str, name: str):
    data = dossier.file_bytes(s.ss, pid, name)
    if data is None:
        raise HTTPException(404)
    mime = "application/pdf" if name.endswith(".pdf") else "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    return Response(data, media_type=mime, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


# ---------------------------------------------------------------- revue du dossier (revue/)
@api.post("/revue/demarrer")
def revue_start(s: S, data: Data):
    r = revue.demarrer(dossier.Desk(s.ss, _state(s)[1], str(data.get("programme") or "")), api_key(), data.get("mode"))
    return revue.vue(s.ss, r.id)


@api.get("/revue/{rid}/evenements")
def revue_events(s: S, rid: str, apres: int = 0):
    return revue.vue(s.ss, rid, apres)


@api.post("/revue/{rid}/arreter")
def revue_stop(request: Request, rid: str, apres: int = 0):
    """Comme « Arrêter » au guichet : sans attendre l'action en cours de la session (Guard a vérifié le jeton)."""
    ss = store.get(request.cookies.get(COOKIE))[1].ss
    revue.arreter(ss, rid)
    return revue.vue(ss, rid, apres)


@api.post("/revue/{rid}/accepter")
def revue_decide(s: S, rid: str, data: Data, apres: int = 0):
    revue.accepter(s.ss, rid, data.get("choix"), data.get("textes"))
    _dossier_view(s)                                        # le pack d'envoi suit les documents acceptés
    return revue.vue(s.ss, rid, apres)


# ---------------------------------------------------------------- envoi
def _counter(s, pid):
    return portal.Counter(s.ss, _state(s)[1], pid)


def _counter_view(s, pid):
    c = _counter(s, pid)
    tracker.follow(s.ss)
    return portal.counter_view(c, runtime.get_delivery(), runtime.get_llm() is not None)


@api.get("/portal")
def get_portal(s: S):
    A, state = _state(s)
    return portal.view(s.ss, state, runtime.get_delivery(), runtime.get_llm() is not None, A.deliveries(s.thread))


@api.get("/portal/actifs")
def active_runs(request: Request):
    """Sans attendre l'action en cours de la session : le bouton « Arrêter » suit l'agent, pas le reste."""
    return {"runs": portal.actifs(store.get(request.cookies.get(COOKIE))[1].ss)}


@api.post("/portal/{pid}/stop")
def portal_stop(request: Request, pid: str):
    """« Arrêter » passe devant tout : ni le verrou de la session, ni un dossier en construction ne le retardent (Guard a vérifié le jeton)."""
    ss = store.get(request.cookies.get(COOKIE))[1].ss
    portal.arreter(ss, pid)
    return {"runs": portal.actifs(ss)}


@api.get("/portal/{pid}")
def get_counter(s: S, pid: str):
    return _counter_view(s, pid)


@api.post("/portal/{pid}/launch")
def portal_launch(s: S, pid: str, data: Data):
    answers = data.get("answers")
    gone = portal.start(_counter(s, pid), str(data.get("url") or ""), str(data.get("to") or ""), answers if isinstance(answers, dict) else {}, data.get("consent"))
    return {**_counter_view(s, pid), "more": not gone}


@api.post("/portal/{pid}/approve")
def portal_approve(s: S, pid: str, data: Data):
    portal.approve(_counter(s, pid), data.get("yes"), data.get("empreinte"))
    return _counter_view(s, pid)


@api.post("/portal/{pid}/close")
def portal_close(s: S, pid: str):
    portal.close(_counter(s, pid))
    return _counter_view(s, pid)


@api.post("/portal/{pid}/complete")
def portal_complete(s: S, pid: str, labels: Annotated[list[str] | None, Form()] = None, values: Annotated[list[str] | None, Form()] = None,
                    file_labels: Annotated[list[str] | None, Form()] = None, files: Annotated[list[UploadFile] | None, File()] = None,
                    consent: Annotated[bool, Form()] = False):
    got = {lab: (f.filename or "", f.file.read()) for lab, f in zip(file_labels or [], files or [])}
    portal.complete(_counter(s, pid), dict(zip(labels or [], values or [])), got, consent)
    return _counter_view(s, pid)


# ---------------------------------------------------------------- suivi et textes réutilisables (gardés sur cet ordinateur)
def _download(data, name):
    return JSONResponse(data, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@api.get("/tracker")
def get_tracker(s: S):
    A = runtime.get_assistant()
    tracker.follow(s.ss, A.deliveries(s.thread) if A.started(s.thread) else ())
    return tracker.view()


@api.get("/tracker/export")
def export_tracker(s: S):
    return _download(tracker.export(), "fundpilot-suivi.json")


@api.post("/tracker/{pid}/{action}")
def tracker_action(s: S, pid: str, action: str, data: Data):
    if action == "sent":
        tracker.mark_sent(pid, data.get("date"))
    elif action == "receipt":
        tracker.set_receipt(pid, data.get("number"), known_identity(s.ss))
    elif action == "answer":
        tracker.set_answer(pid, data.get("outcome"))
    elif action == "note":
        tracker.set_note(pid, data.get("note"), known_identity(s.ss))
    else:
        raise HTTPException(404)
    return tracker.view()


@api.delete("/tracker/{pid}")
def delete_application(s: S, pid: str):
    tracker.delete(pid)
    return tracker.view()


@api.delete("/tracker")
def delete_tracker(s: S):
    tracker.delete_all()
    return tracker.view()


def _snippets_view(s):
    return {"snippets": snippets.view([d.get("record") or {} for p, d in s.ss.get("dossiers", {}).items() if p in s.ss.get("sel_programs", [])])}


@api.get("/snippets")
def get_snippets(s: S):
    return _snippets_view(s)


@api.get("/snippets/export")
def export_snippets(s: S):
    return _download(snippets.export(), "fundpilot-textes.json")


@api.post("/snippets/{kind}")
def save_snippet(s: S, kind: str, data: Data):
    warnings = snippets.save(kind, data.get("text"), known_identity(s.ss), data.get("confirm") is True)
    return {**_snippets_view(s), "saved": not warnings, "warnings": warnings}


@api.delete("/snippets/{kind}")
def delete_snippet(s: S, kind: str):
    snippets.delete(kind)
    return _snippets_view(s)


@api.delete("/snippets")
def delete_snippets(s: S):
    snippets.delete_all()
    return _snippets_view(s)


# ---------------------------------------------------------------- aide
def _help_view(s):
    A, state = _state(s)
    return {"messages": aide.messages(state), "settings": aide.settings(A, runtime.get_retriever())}


@api.get("/help")
def get_help(s: S):
    return _help_view(s)


@api.post("/help/ask")
def help_ask(s: S, data: Data):
    aide.ask(_state(s)[0], s.thread, data.get("question"))
    return _help_view(s)


@api.get("/help/compare")
def help_compare(s: S):
    return aide.compare(_state(s)[1].get("profile", {}))


@api.api_route("/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
def unknown(rest: str):
    raise HTTPException(404)


app.include_router(api)


# ---------------------------------------------------------------- application React construite (web/dist)
@app.get("/{path:path}")
def web(path: str):
    if not (DIST / "index.html").exists():
        return Response("Interface non construite : lancez « npm install » puis « npm run build » dans le dossier web.", 503, media_type="text/plain; charset=utf-8")
    f = (DIST / path).resolve()
    if path and f.is_relative_to(DIST.resolve()) and f.is_file():
        return FileResponse(f)
    if path.startswith("assets/"):
        raise HTTPException(404)
    return FileResponse(DIST / "index.html", headers={"Cache-Control": "no-cache"})
