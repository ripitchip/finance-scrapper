#!/usr/bin/env bash
set -euo pipefail

export PATH="/opt/finance-advisor-venv/bin:$PATH"

just install
just notebook-install
/opt/finance-advisor-venv/bin/python -m ipykernel install \
  --user \
  --name finance-advisor \
  --display-name "Python (Finance Advisor)"

echo
echo "Devcontainer ready. Run everything with: just dev"
