from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from starlette.middleware.sessions import SessionMiddleware
from authlib.integrations.starlette_client import OAuth

from app.config import Settings
from app.connectors import MorningstarConnector, YahooConnector
from app.connectors.base import ScoreConnector
from app.exporter import write_enriched_workbook
from app.extractors import extract_isins_from_file
from app.processing import enrich_isins_async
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
    connectors: list[ScoreConnector] | None = None,
) -> FastAPI:
    settings = Settings.from_env(data_dir=data_dir, auth_required=auth_required)
    storage = Storage(settings.data_dir)
    app = FastAPI(title="Finance Advisor")
    app.add_middleware(SessionMiddleware, secret_key=settings.app_secret_key)
    app.state.settings = settings
    app.state.storage = storage
    app.state.connectors = connectors or [YahooConnector(), MorningstarConnector()]
    oauth = OAuth()
    if all([settings.oidc_issuer_url, settings.oidc_client_id, settings.oidc_client_secret]):
        oauth.register(
            name="keycloak",
            server_metadata_url=f"{settings.oidc_issuer_url.rstrip('/')}/.well-known/openid-configuration",
            client_id=settings.oidc_client_id,
            client_secret=settings.oidc_client_secret,
            client_kwargs={"scope": "openid email profile"},
        )
    app.state.oauth = oauth

    def authenticated(request: Request) -> bool:
        return not settings.auth_required or bool(request.session.get("user"))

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
        user = token.get("userinfo") or await app.state.oauth.keycloak.userinfo(token=token)
        request.session["user"] = dict(user)
        return RedirectResponse("/", status_code=303)

    @app.get("/logout")
    async def logout(request: Request):
        request.session.clear()
        return RedirectResponse("/login", status_code=303)

    @app.post("/imports")
    async def create_import(request: Request, file: UploadFile = File(...)):
        if not authenticated(request):
            return RedirectResponse("/login", status_code=303)
        content = await file.read()
        job = storage.create_job(file.filename or "upload", content)
        try:
            storage.update_job(job.id, status="running")
            isins = extract_isins_from_file(file.filename or "", content)
            rows = await enrich_isins_async(isins, app.state.connectors)
            write_enriched_workbook(rows, Path(job.export_path))
            storage.update_job(job.id, status="succeeded" if isins else "failed", error="" if isins else "No ISIN found")
        except Exception as exc:
            storage.update_job(job.id, status="failed", error=str(exc))
        return RedirectResponse(f"/imports/{job.id}", status_code=303)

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

    return app


app = create_app()
