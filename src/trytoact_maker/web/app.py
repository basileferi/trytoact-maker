"""Application FastAPI : connexion, envoi d'une vidéo ou d'un lien, suivi, téléchargement."""

from __future__ import annotations

import logging
import re
from contextlib import asynccontextmanager
from importlib.resources import files
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from ..pipeline import clean_title
from ..youtube import parse_youtube_url
from .auth import LoginLimiter, SessionStore, UserStore
from .config import Settings
from .jobs import JOB_ID_RE, JobManager, QueueFull, UserBusy

log = logging.getLogger("trytoact_maker.web")
STATIC = files("trytoact_maker.web") / "static"
LANGUAGES = {"", "fr", "en", "es", "de", "it", "pt", "ja"}
CHUNK = 1024 * 1024
SMALL_BODY = 16 * 1024

CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
)


# ------------------------------------------------------------------ middlewares ASGI


class SecurityHeaders:
    def __init__(self, app: ASGIApp, hsts: bool):
        self.app = app
        self.headers = [
            (b"content-security-policy", CSP.encode()),
            (b"x-content-type-options", b"nosniff"),
            (b"x-frame-options", b"DENY"),
            (b"referrer-policy", b"no-referrer"),
            (b"permissions-policy", b"camera=(), microphone=(), geolocation=(), payment=(), usb=()"),
            (b"cross-origin-opener-policy", b"same-origin"),
            (b"cross-origin-resource-policy", b"same-origin"),
        ]
        if hsts:
            self.headers.append((b"strict-transport-security", b"max-age=31536000; includeSubDomains"))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [h for h in message.get("headers", []) if h[0].lower() != b"server"]
                headers.extend(self.headers)
                if scope["path"].startswith("/api/"):
                    headers.append((b"cache-control", b"no-store"))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)


class BodyLimit:
    """Refuse les corps de requête trop gros, avant et pendant leur lecture."""

    def __init__(self, app: ASGIApp, upload_limit: int):
        self.app = app
        self.upload_limit = upload_limit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        is_upload = scope["path"] == "/api/jobs" and scope["method"] == "POST"
        limit = self.upload_limit + CHUNK if is_upload else SMALL_BODY

        for name, value in scope.get("headers", []):
            if name == b"content-length":
                try:
                    too_big = int(value) > limit
                except ValueError:
                    too_big = True
                if too_big:
                    await _send_json(send, 413, "Fichier trop volumineux.")
                    return

        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise _BodyTooLarge
            return message

        try:
            await self.app(scope, limited_receive, send)
        except _BodyTooLarge:
            await _send_json(send, 413, "Fichier trop volumineux.")


class _BodyTooLarge(Exception):
    pass


async def _send_json(send: Send, status: int, detail: str) -> None:
    body = ('{"detail":"' + detail + '"}').encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
        }
    )
    await send({"type": "http.response.body", "body": body})


# ------------------------------------------------------------------ application


def create_app(settings: Settings, jobs: JobManager | None = None) -> FastAPI:
    settings.data_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
    users = UserStore(settings.users_file)
    sessions = SessionStore(settings.session_idle_min * 60, settings.session_max_hours * 3600)
    limiter = LoginLimiter(settings.login_max_failures, settings.login_window_min * 60)
    jobs = jobs or JobManager(settings)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        jobs.start()
        if not users.list():
            log.warning("Aucun compte : crée-en un avec « trytoact-maker-users add <nom> ».")
        yield
        jobs.stop()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.settings, app.state.users, app.state.sessions, app.state.jobs = settings, users, sessions, jobs

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)
    app.add_middleware(BodyLimit, upload_limit=settings.max_upload_bytes)
    app.add_middleware(SecurityHeaders, hsts=settings.cookie_secure)

    # -------------------------------------------------------------- utilitaires

    def current_user(request: Request) -> str | None:
        token = request.cookies.get(settings.cookie_name)
        session = sessions.get(token)
        if session is None:
            return None
        user = users.get(session.username)
        if user is None or user.get("changed", 0) > session.created:
            sessions.delete(token)  # compte supprimé ou mot de passe changé
            return None
        return session.username

    def require_user(request: Request) -> str:
        username = current_user(request)
        if username is None:
            raise HTTPException(401, "Connexion requise.")
        return username

    def require_same_origin(request: Request) -> None:
        origin = request.headers.get("origin")
        if origin is None or origin.lower() not in settings.public_origins:
            raise HTTPException(403, "Requête refusée.")

    def client_ip(request: Request) -> str:
        return request.client.host if request.client else "?"

    @app.exception_handler(RequestValidationError)
    async def _validation(_request: Request, _exc: RequestValidationError):
        return JSONResponse({"detail": "Requête invalide."}, status_code=400)

    @app.exception_handler(Exception)
    async def _internal(_request: Request, exc: Exception):
        log.exception("Erreur interne", exc_info=exc)
        return JSONResponse({"detail": "Erreur interne."}, status_code=500)

    # -------------------------------------------------------------- pages

    @app.get("/", include_in_schema=False)
    def index(request: Request):
        if current_user(request) is None:
            return RedirectResponse("/login", status_code=303)
        return FileResponse(str(STATIC / "index.html"), media_type="text/html")

    @app.get("/login", include_in_schema=False)
    def login_page(request: Request):
        if current_user(request) is not None:
            return RedirectResponse("/", status_code=303)
        return FileResponse(str(STATIC / "login.html"), media_type="text/html")

    @app.get("/healthz", include_in_schema=False)
    def healthz():
        return {"status": "ok"}

    app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")

    # -------------------------------------------------------------- session

    @app.post("/api/login", status_code=204)
    async def login(request: Request):
        require_same_origin(request)
        try:
            data = await request.json()
        except ValueError:
            raise HTTPException(400, "Requête invalide.") from None
        if not isinstance(data, dict):
            raise HTTPException(400, "Requête invalide.")
        username = str(data.get("username", ""))[:64].strip().lower()
        password = data.get("password", "")
        ip = client_ip(request)
        if limiter.blocked(username, ip):
            raise HTTPException(429, "Trop de tentatives. Réessaie dans quelques minutes.")
        ok = await run_in_threadpool(users.verify, username, password)
        if not ok:
            limiter.failure(username, ip)
            log.warning("Échec de connexion depuis %s", ip)
            raise HTTPException(401, "Identifiants incorrects.")
        limiter.success(username)
        sessions.delete(request.cookies.get(settings.cookie_name))
        token = sessions.create(username)
        response = Response(status_code=204)
        response.set_cookie(
            settings.cookie_name,
            token,
            max_age=settings.session_max_hours * 3600,
            path="/",
            secure=settings.cookie_secure,
            httponly=True,
            samesite="strict",
        )
        return response

    @app.post("/api/logout", status_code=204)
    def logout(request: Request):
        require_same_origin(request)
        sessions.delete(request.cookies.get(settings.cookie_name))
        response = Response(status_code=204)
        response.delete_cookie(
            settings.cookie_name, path="/", secure=settings.cookie_secure, httponly=True, samesite="strict"
        )
        return response

    @app.get("/api/me")
    def me(request: Request):
        return {
            "username": require_user(request),
            "allowYoutube": settings.allow_youtube,
            "maxUploadMb": settings.max_upload_mb,
            "maxDurationMin": settings.max_duration_min,
        }

    # -------------------------------------------------------------- conversions

    @app.post("/api/jobs", status_code=202)
    async def create_job(request: Request):
        require_same_origin(request)
        username = require_user(request)
        try:
            jobs.check_capacity(username)
        except UserBusy:
            raise HTTPException(409, "Tu as déjà une conversion en cours.") from None
        except QueueFull:
            raise HTTPException(429, "Le serveur est occupé. Réessaie dans quelques minutes.") from None

        job_id, job_dir = jobs.new_job_dir()
        try:
            args = await _read_job_request(request, settings, job_dir)
            job = jobs.submit(job_id, job_dir, username, args)
            return job.public(jobs.position(job))
        except UserBusy:
            jobs.discard(job_dir)
            raise HTTPException(409, "Tu as déjà une conversion en cours.") from None
        except QueueFull:
            jobs.discard(job_dir)
            raise HTTPException(429, "Le serveur est occupé. Réessaie dans quelques minutes.") from None
        except BaseException:
            jobs.discard(job_dir)
            raise

    def owned_job(request: Request, job_id: str):
        username = require_user(request)
        if not re.fullmatch(JOB_ID_RE, job_id):
            raise HTTPException(404, "Conversion introuvable.")
        job = jobs.get(job_id, username)
        if job is None:
            raise HTTPException(404, "Conversion introuvable.")
        return job

    @app.get("/api/jobs/{job_id}")
    def job_status(request: Request, job_id: str):
        job = owned_job(request, job_id)
        return job.public(jobs.position(job))

    @app.get("/api/jobs/{job_id}/download")
    def job_download(request: Request, job_id: str):
        job = owned_job(request, job_id)
        if job.status != "done" or job.result is None or not job.result.is_file():
            raise HTTPException(404, "Pack indisponible.")
        name = job.result.name
        ascii_name = name.encode("ascii", "ignore").decode() or "pack.trytoact"
        ascii_name = re.sub(r'["\\\r\n]', "", ascii_name)
        disposition = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"
        return FileResponse(
            str(job.result),
            media_type="application/vnd.trytoact+zip",
            headers={"content-disposition": disposition},
        )

    return app


async def _read_job_request(request: Request, settings: Settings, job_dir: Path) -> list[str]:
    """Valide le formulaire et renvoie les arguments de la ligne de commande."""
    async with request.form(max_files=1, max_fields=4) as form:
        characters = str(form.get("characters") or "auto")
        if characters not in ("auto", "1", "2", "3", "4"):
            raise HTTPException(400, "Nombre de personnages invalide.")
        language = str(form.get("language") or "")
        if language not in LANGUAGES:
            raise HTTPException(400, "Langue invalide.")

        upload = form.get("file")
        url = str(form.get("url") or "").strip()
        out = (job_dir / "out").resolve()
        args = [
            f"--sortie={out}",
            f"--duree-max={settings.max_duration_min * 60}",
            f"--taille-max={settings.max_upload_bytes}",
        ]
        if characters != "auto":
            args.append(f"--personnages={characters}")
        if language:
            args.append(f"--langue={language}")

        if isinstance(upload, UploadFile) and upload.filename:
            if url:
                raise HTTPException(400, "Envoie une vidéo ou un lien, pas les deux.")
            dest = job_dir / "input"
            size = 0
            with dest.open("wb") as f:
                while chunk := await upload.read(CHUNK):
                    size += len(chunk)
                    if size > settings.max_upload_bytes:
                        raise HTTPException(413, "Fichier trop volumineux.")
                    f.write(chunk)
            if size == 0:
                raise HTTPException(400, "Le fichier est vide.")
            title = clean_title(Path(upload.filename).stem)
            return [*args, f"--titre={title}", "--", str(dest.resolve())]

        if url:
            if not settings.allow_youtube:
                raise HTTPException(400, "Les liens sont désactivés sur ce serveur.")
            try:
                video_id = parse_youtube_url(url)
            except ValueError as e:
                raise HTTPException(400, str(e)) from None
            return [*args, "--", f"https://www.youtube.com/watch?v={video_id}"]

    raise HTTPException(400, "Envoie une vidéo ou un lien YouTube.")
