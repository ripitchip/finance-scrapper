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
    openfigi_api_key: str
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
            openfigi_api_key=os.getenv("OPENFIGI_API_KEY", ""),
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
