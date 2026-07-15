# Finance Advisor

Application web FastAPI protegee par OIDC pour importer un Excel/CSV/PDF contenant des ISIN et produire un Excel enrichi avec les champs Yahoo/Morningstar disponibles.

## Configuration

Copier `.env.example` ou exporter ces variables:

```bash
APP_SECRET_KEY=change-me
OIDC_ISSUER_URL=https://keycloak.example.com/realms/finance
OIDC_CLIENT_ID=finance-advisor
OIDC_CLIENT_SECRET=secret
DATA_DIR=./data
```

## Lancement local

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'
uvicorn app.main:app --reload
```

Pour developper sans Keycloak:

```bash
AUTH_REQUIRED=false uvicorn app.main:app --reload
```

## Notes sources

Les connecteurs Yahoo et Morningstar sont volontairement isoles. Yahoo est interroge via son endpoint de recherche public pour resoudre un symbole quand possible. Morningstar est livre comme adaptateur explicite a brancher sur un acces officiel ou approuve.
# finance-scrapper
