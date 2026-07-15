from dataclasses import dataclass
from pathlib import Path
import os


@dataclass(frozen=True)
class Settings:
    app_secret_key: str
    oidc_issuer_url: str
    oidc_client_id: str
    oidc_client_secret: str
    auth_required: bool
    data_dir: Path

    @classmethod
    def from_env(
        cls,
        *,
        data_dir: str | Path | None = None,
        auth_required: bool | None = None,
    ) -> "Settings":
        return cls(
            app_secret_key=os.getenv("APP_SECRET_KEY", "change-me-in-production"),
            oidc_issuer_url=os.getenv("OIDC_ISSUER_URL", ""),
            oidc_client_id=os.getenv("OIDC_CLIENT_ID", ""),
            oidc_client_secret=os.getenv("OIDC_CLIENT_SECRET", ""),
            auth_required=(
                os.getenv("AUTH_REQUIRED", "true").lower() not in {"0", "false", "no"}
                if auth_required is None
                else auth_required
            ),
            data_dir=Path(data_dir or os.getenv("DATA_DIR", "./data")),
        )
