FROM mcr.microsoft.com/devcontainers/python:1-3.12-bookworm

# The base image can contain Yarn's legacy APT repository. Its rotated signing
# key makes any later `apt update` fail, including the Docker feature install.
RUN rm -f /etc/apt/sources.list.d/yarn.list

# Create the project environment in the image so VS Code can resolve Python
# immediately, before postCreateCommand installs the project dependencies.
RUN python -m venv /opt/finance-advisor-venv \
    && chown -R vscode:vscode /opt/finance-advisor-venv

ENV PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright

# Install Chromium and all native libraries required by Playwright. Keeping the
# browser in the image avoids a download race with VS Code and Jupyter startup.
RUN /opt/finance-advisor-venv/bin/pip install --disable-pip-version-check "playwright>=1.46" \
    && /opt/finance-advisor-venv/bin/python -m playwright install --with-deps chromium \
    && chown -R vscode:vscode /opt/finance-advisor-venv /opt/ms-playwright
