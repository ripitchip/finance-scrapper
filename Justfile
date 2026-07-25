set dotenv-load := true

default:
    @just --list

# Installe les dépendances Python et Node.
install:
    python -m pip install --disable-pip-version-check -e 'backend[dev]'
    npm --prefix frontend install

# Installe Chromium utilisé par le notebook de collecte.
notebook-install:
    #!/usr/bin/env bash
    set -euo pipefail
    if [[ -x /opt/finance-advisor-venv/bin/python ]]; then
        PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright \
            /opt/finance-advisor-venv/bin/python -m playwright install chromium
    else
        python -m playwright install chromium
    fi

# Ouvre Jupyter Lab avec le notebook de collecte.
notebook:
    python -m jupyter lab notebooks

# Lance FastAPI sur http://localhost:8000.
api:
    cd backend && uvicorn app.main:app --host 0.0.0.0 --reload

# Lance Next.js sur http://localhost:3000.
frontend:
    npm --prefix frontend run dev

# Lance le backend et le frontend ensemble.
dev:
    #!/usr/bin/env bash
    set -euo pipefail
    setsid bash -c 'cd backend && exec uvicorn app.main:app --host 0.0.0.0 --reload' &
    api_pid=$!
    setsid bash -c 'cd frontend && exec npm run dev' &
    frontend_pid=$!

    cleanup() {
        trap - EXIT INT TERM
        kill -TERM -- "-$api_pid" "-$frontend_pid" 2>/dev/null || true
        wait "$api_pid" "$frontend_pid" 2>/dev/null || true
    }

    trap cleanup EXIT INT TERM
    wait -n "$api_pid" "$frontend_pid"

# Exécute les tests Python.
test:
    cd backend && python -m pytest -q

# Vérifie Python, le frontend et les fichiers modifiés.
lint:
    python -m compileall -q backend/app backend/tests
    npm --prefix frontend run lint
    git diff --check

# Exécute tous les contrôles locaux.
check: lint test

# Produit le build frontend.
build:
    npm --prefix frontend run build
