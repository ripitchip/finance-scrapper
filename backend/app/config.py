from dataclasses import dataclass
import json
from pathlib import Path
import os


@dataclass(frozen=True)
class Settings:
    app_secret_key: str
    oidc_issuer_url: str
    oidc_client_id: str
    oidc_client_secret: str
    scraper_headless: bool
    scraper_timeout_seconds: float
    scraper_workers: int
    worker_lease_seconds: int
    rabbitmq_url: str
    rabbitmq_queue: str
    rabbitmq_persistence_queue: str
    quantalys_url_template: str
    oidc_scopes: str
    group_permissions: dict[str, frozenset[str]]
    frontend_url: str
    allowed_origins: tuple[str, ...]
    session_https_only: bool
    auth_required: bool
    data_dir: Path
    database_url: str

    @classmethod
    def from_env(
        cls,
        *,
        data_dir: str | Path | None = None,
        auth_required: bool | None = None,
        database_url: str | None = None,
    ) -> "Settings":
        raw_permissions = os.getenv(
            "OIDC_GROUP_PERMISSIONS",
            '{"/finance-admin":["imports:read","imports:write","imports:download"],'
            '"/finance-user":["imports:read","imports:write","imports:download"],'
            '"/finance-viewer":["imports:read","imports:download"]}',
        )
        parsed_permissions = json.loads(raw_permissions)
        group_permissions = {
            str(group): frozenset(str(permission) for permission in permissions)
            for group, permissions in parsed_permissions.items()
        }
        return cls(
            app_secret_key=os.getenv("APP_SECRET_KEY", "change-me-in-production"),
            oidc_issuer_url=os.getenv("OIDC_ISSUER_URL", ""),
            oidc_client_id=os.getenv("OIDC_CLIENT_ID", ""),
            oidc_client_secret=os.getenv("OIDC_CLIENT_SECRET", ""),
            scraper_headless=os.getenv("SCRAPER_HEADLESS", "true").lower() not in {"0", "false", "no"},
            scraper_timeout_seconds=float(os.getenv("SCRAPER_TIMEOUT_SECONDS", "30")),
            scraper_workers=max(1, int(os.getenv("SCRAPER_WORKERS", "10"))),
            worker_lease_seconds=max(60, int(os.getenv("WORKER_LEASE_SECONDS", "900"))),
            rabbitmq_url=os.getenv("RABBITMQ_URL", "amqp://guest:guest@localhost:5672/"),
            rabbitmq_queue=os.getenv("RABBITMQ_QUEUE", "finance-advisor.imports"),
            rabbitmq_persistence_queue=os.getenv(
                "RABBITMQ_PERSISTENCE_QUEUE",
                "finance-advisor.persistence",
            ),
            quantalys_url_template=os.getenv("QUANTALYS_URL_TEMPLATE", ""),
            oidc_scopes=os.getenv("OIDC_SCOPES", "openid email profile groups"),
            group_permissions=group_permissions,
            frontend_url=os.getenv("FRONTEND_URL", "http://localhost:3000"),
            allowed_origins=tuple(
                origin.strip()
                for origin in os.getenv("ALLOWED_ORIGINS", "http://localhost:3000").split(",")
                if origin.strip()
            ),
            session_https_only=os.getenv("SESSION_HTTPS_ONLY", "false").lower() in {"1", "true", "yes"},
            auth_required=(
                os.getenv("AUTH_REQUIRED", "true").lower() not in {"0", "false", "no"}
                if auth_required is None
                else auth_required
            ),
            data_dir=Path(data_dir or os.getenv("DATA_DIR", "./data")),
            database_url=(
                database_url
                or (
                    f"sqlite:///{Path(data_dir) / 'app.sqlite3'}"
                    if data_dir is not None
                    else os.getenv("DATABASE_URL", "")
                )
            ),
        )
