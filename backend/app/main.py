from __future__ import annotations

from pathlib import Path

from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from starlette.middleware.sessions import SessionMiddleware
from authlib.integrations.starlette_client import OAuth

from app.auth import AuthenticatedUser, get_current_user, require_permission, user_from_claims
from app.broker import JobQueue
from app.config import Settings
from app.connectors.base import ScoreConnector
from app.connectors.fund_web import FundWebConnector
from app.jobs import process_import
from app.storage import Storage


def _page(title: str, body: str) -> HTMLResponse:
    return HTMLResponse(
        f"""
        <!doctype html>
        <html lang="fr">
        <head>
          <meta charset="utf-8">
          <meta name="viewport" content="width=device-width, initial-scale=1">
          <title>{title}</title>
          <style>
            body {{ font-family: system-ui, sans-serif; margin: 2rem auto; max-width: 960px; line-height: 1.45; }}
            table {{ border-collapse: collapse; width: 100%; margin-top: 1.5rem; }}
            th, td {{ border: 1px solid #d0d7de; padding: .5rem; text-align: left; }}
            th {{ background: #f6f8fa; }}
            input, button {{ font: inherit; }}
          </style>
        </head>
        <body>{body}</body>
        </html>
        """
    )


def create_app(
    *,
    data_dir: str | Path | None = None,
    auth_required: bool | None = None,
    database_url: str | None = None,
    connectors: list[ScoreConnector] | None = None,
) -> FastAPI:
    settings = Settings.from_env(
        data_dir=data_dir,
        auth_required=auth_required,
        database_url=database_url,
    )
    storage = Storage(settings.data_dir, settings.database_url)
    job_queue = JobQueue(settings.rabbitmq_url, settings.rabbitmq_queue)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        await job_queue.close()

    app = FastAPI(title="Finance Advisor", lifespan=lifespan)
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.app_secret_key,
        https_only=settings.session_https_only,
        same_site="lax",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.allowed_origins),
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type"],
    )
    app.state.settings = settings
    app.state.storage = storage
    app.state.job_queue = job_queue
    app.state.connectors = (
        connectors
        if connectors is not None
        else [
            FundWebConnector(
                headless=settings.scraper_headless,
                timeout_seconds=settings.scraper_timeout_seconds,
                workers=settings.scraper_workers,
                quantalys_url_template=settings.quantalys_url_template,
            ),
        ]
    )
    # Injected connectors are used by tests and local integrations that expect
    # synchronous completion. Production leaves jobs pending for app.worker.
    app.state.run_jobs_inline = connectors is not None
    oauth = OAuth()
    if all([settings.oidc_issuer_url, settings.oidc_client_id, settings.oidc_client_secret]):
        oauth.register(
            name="keycloak",
            server_metadata_url=f"{settings.oidc_issuer_url.rstrip('/')}/.well-known/openid-configuration",
            client_id=settings.oidc_client_id,
            client_secret=settings.oidc_client_secret,
            client_kwargs={"scope": settings.oidc_scopes},
        )
    app.state.oauth = oauth

    def job_payload(job) -> dict:
        payload = dict(job.__dict__)
        if job.total_funds and job.status in {"running", "paused"}:
            payload["progress"] = round(
                5 + (job.processed_funds / job.total_funds) * 90,
                1,
            )
        return payload

    def authenticated(request: Request) -> bool:
        return not settings.auth_required or bool(request.session.get("user"))

    async def enqueue_job(job_id: str) -> None:
        if app.state.run_jobs_inline:
            return
        try:
            await job_queue.publish(job_id)
        except Exception as exc:
            storage.append_job_log(job_id, f"File RabbitMQ indisponible : {exc}")
            raise HTTPException(
                status_code=503,
                detail="Import enregistré, mais la file de traitement est indisponible",
            ) from exc

    @app.get("/healthz", include_in_schema=False)
    async def healthcheck() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/", response_class=HTMLResponse)
    async def dashboard(request: Request):
        if not authenticated(request):
            return RedirectResponse("/login", status_code=303)
        rows = "".join(
            f"""
            <tr>
              <td>{job.filename}</td>
              <td>{job.status}</td>
              <td>{job.created_at}</td>
              <td><a href="/imports/{job.id}">Voir</a></td>
            </tr>
            """
            for job in storage.list_jobs()
        )
        return _page(
            "Finance Advisor",
            f"""
            <h1>Finance Advisor</h1>
            <form action="/imports" method="post" enctype="multipart/form-data">
              <input type="file" name="file" accept=".csv,.xlsx,.xlsm,.pdf" required>
              <select name="enrichment_mode">
                <option value="full">Boursorama + Quantalys</option>
                <option value="boursorama">Boursorama seul</option>
              </select>
              <button type="submit">Importer</button>
            </form>
            <table>
              <thead><tr><th>Fichier</th><th>Statut</th><th>Date</th><th></th></tr></thead>
              <tbody>{rows}</tbody>
            </table>
            <p><a href="/logout">Se deconnecter</a></p>
            """,
        )

    @app.get("/login")
    async def login(request: Request):
        if not settings.auth_required:
            request.session["user"] = {"sub": "local-dev"}
            return RedirectResponse("/", status_code=303)
        if not all([settings.oidc_issuer_url, settings.oidc_client_id, settings.oidc_client_secret]):
            return _page(
                "OIDC non configure",
                "<h1>OIDC non configure</h1><p>Configure OIDC_ISSUER_URL, OIDC_CLIENT_ID et OIDC_CLIENT_SECRET.</p>",
            )
        return RedirectResponse("/oidc/start", status_code=303)

    @app.get("/oidc/start")
    async def oidc_start(request: Request):
        if "keycloak" not in app.state.oauth._clients:
            return RedirectResponse("/login", status_code=303)
        callback_url = request.url_for("oidc_callback")
        return await app.state.oauth.keycloak.authorize_redirect(request, callback_url)

    @app.get("/oidc/callback")
    async def oidc_callback(request: Request):
        if "keycloak" not in app.state.oauth._clients:
            return RedirectResponse("/login", status_code=303)
        token = await app.state.oauth.keycloak.authorize_access_token(request)
        claims = token.get("userinfo") or await app.state.oauth.keycloak.userinfo(token=token)
        user = user_from_claims(dict(claims), settings.group_permissions)
        request.session["user"] = user.model_dump(mode="json")
        return RedirectResponse(settings.frontend_url, status_code=303)

    @app.get("/logout")
    async def logout(request: Request):
        request.session.clear()
        return RedirectResponse(settings.frontend_url, status_code=303)

    @app.get("/api/me", response_model=AuthenticatedUser)
    async def current_user(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
        return user

    @app.get("/api/imports")
    async def list_imports(
        _: AuthenticatedUser = Depends(require_permission("imports:read")),
    ):
        return [job_payload(job) for job in storage.list_jobs()]

    @app.post("/api/imports")
    async def create_api_import(
        background_tasks: BackgroundTasks,
        file: UploadFile = File(...),
        enrichment_mode: str = Form("full"),
        _: AuthenticatedUser = Depends(require_permission("imports:write")),
    ):
        content = await file.read()
        try:
            job = storage.create_job(file.filename or "upload", content, enrichment_mode)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if app.state.run_jobs_inline:
            background_tasks.add_task(
                process_import,
                storage,
                app.state.connectors,
                job.id,
            )
        else:
            await enqueue_job(job.id)
        return job_payload(storage.get_job(job.id))

    @app.post("/imports")
    async def create_import(
        request: Request,
        background_tasks: BackgroundTasks,
        file: UploadFile = File(...),
        enrichment_mode: str = Form("full"),
    ):
        if not authenticated(request):
            return RedirectResponse("/login", status_code=303)
        content = await file.read()
        try:
            job = storage.create_job(file.filename or "upload", content, enrichment_mode)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if app.state.run_jobs_inline:
            background_tasks.add_task(
                process_import,
                storage,
                app.state.connectors,
                job.id,
            )
        else:
            await enqueue_job(job.id)
        return RedirectResponse(f"/imports/{job.id}", status_code=303)

    @app.delete("/api/imports/{job_id}", status_code=204)
    async def delete_api_import(
        job_id: str,
        _: AuthenticatedUser = Depends(require_permission("imports:write")),
    ) -> None:
        try:
            storage.delete_job(job_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Enrichissement introuvable") from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/imports/{job_id}/pause")
    async def pause_api_import(
        job_id: str,
        _: AuthenticatedUser = Depends(require_permission("imports:write")),
    ):
        try:
            return job_payload(storage.pause_job(job_id))
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Enrichissement introuvable") from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/imports/{job_id}/resume")
    async def resume_api_import(
        job_id: str,
        background_tasks: BackgroundTasks,
        _: AuthenticatedUser = Depends(require_permission("imports:write")),
    ):
        try:
            job = storage.resume_job(job_id)
            if app.state.run_jobs_inline:
                background_tasks.add_task(
                    process_import,
                    storage,
                    app.state.connectors,
                    job.id,
                )
            else:
                await enqueue_job(job.id)
            return job_payload(job)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Enrichissement introuvable") from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.get("/imports/{job_id}", response_class=HTMLResponse)
    async def import_detail(request: Request, job_id: str):
        if not authenticated(request):
            return RedirectResponse("/login", status_code=303)
        try:
            job = storage.get_job(job_id)
        except KeyError as exc:
            raise HTTPException(status_code=404) from exc
        download = f'<p><a href="/imports/{job.id}/download">Telecharger Excel enrichi</a></p>' if Path(job.export_path).exists() else ""
        return _page(
            f"Import {job.filename}",
            f"""
            <h1>{job.filename}</h1>
            <p>Statut: {job.status}</p>
            <p>Erreur: {job.error}</p>
            {download}
            <p><a href="/">Retour</a></p>
            """,
        )

    @app.get("/imports/{job_id}/download")
    async def download_import(request: Request, job_id: str):
        if not authenticated(request):
            return RedirectResponse("/login", status_code=303)
        try:
            job = storage.get_job(job_id)
        except KeyError as exc:
            raise HTTPException(status_code=404) from exc
        export_path = Path(job.export_path)
        if not export_path.exists():
            raise HTTPException(status_code=404, detail="Export not available")
        return FileResponse(export_path, filename=export_path.name)

    @app.get("/api/imports/{job_id}/download")
    async def download_api_import(
        job_id: str,
        _: AuthenticatedUser = Depends(require_permission("imports:download")),
    ):
        try:
            job = storage.get_job(job_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Import not found") from exc
        export_path = Path(job.export_path)
        if not export_path.exists():
            raise HTTPException(status_code=404, detail="Export not available")
        return FileResponse(export_path, filename=export_path.name)

    return app


app = create_app()
