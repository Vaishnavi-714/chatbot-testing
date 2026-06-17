#!/bin/bash
# App Service startup script — sets PYTHONPATH and PLAYWRIGHT_BROWSERS_PATH
# so pre-installed packages and the bundled Chromium binary are always found.
#
# The Chromium binary is bundled inside .playwright-browsers/ by the CI
# pipeline (see azure-pipelines-ci.yml Package stage).
#
# OS-level system dependencies for Chromium are NOT reliably pre-installed in
# the Azure App Service Python 3.11 image — production logs showed Chromium
# failing to launch with "libgobject-2.0.so.0: cannot open shared object
# file", which silently degrades every crawl to requests-only mode (no JS
# rendering), even when config.render_mode is explicitly set to "playwright".
#
# Deterministic path: the CI pipeline (azure-pipelines-ci.yml Package stage)
# now best-effort stages the required .deb package contents into
# .chromium-deps/extracted at *build* time and bundles that into the deploy
# zip. Prepending its lib dir to LD_LIBRARY_PATH means Chromium can find
# those libraries even if the App Service image's runtime apt-get below is
# unavailable (no network, no permissions) — that runtime apt-get is now a
# secondary safety net, not the only mechanism.

export PYTHONPATH="/home/site/wwwroot/.python_packages/lib/site-packages:/home/site/wwwroot${PYTHONPATH:+:$PYTHONPATH}"
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-/home/site/wwwroot/.playwright-browsers}"

CHROMIUM_DEPS_DIR="/home/site/wwwroot/.chromium-deps/extracted"
if [ -d "$CHROMIUM_DEPS_DIR" ]; then
  export LD_LIBRARY_PATH="$(find "$CHROMIUM_DEPS_DIR" -type d -name '*-linux-gnu' 2>/dev/null | tr '\n' ':')${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
  echo "Bundled Chromium deps present — LD_LIBRARY_PATH includes $CHROMIUM_DEPS_DIR"
fi

# ldconfig -p only reflects the system cache, not LD_LIBRARY_PATH — so it
# would falsely report "missing" even when the bundled deps above make the
# library loadable. Use an actual dlopen probe via ctypes, which respects
# LD_LIBRARY_PATH, so we only fall through to the (possibly unwritable)
# runtime apt-get when the library genuinely cannot be loaded.
if python3 -c "import ctypes; ctypes.CDLL('libgobject-2.0.so.0')" >/dev/null 2>&1; then
  echo "Chromium runtime deps already satisfied (bundled or system) — skipping apt-get"
elif command -v apt-get >/dev/null 2>&1; then
  echo "Chromium runtime deps missing — installing (best-effort)..."
  apt-get update -qq \
    && apt-get install -y -qq --no-install-recommends \
      libglib2.0-0 libnss3 libnspr4 libatk1.0-0 libatk-bridge2.0-0 libcups2 \
      libdrm2 libxkbcommon0 libxcomposite1 libxdamage1 libxfixes3 libxrandr2 \
      libgbm1 libasound2 libpango-1.0-0 libcairo2 libpangocairo-1.0-0 \
      libx11-6 libxext6 \
    && echo "Chromium runtime deps installed" \
    || echo "WARNING: could not install Chromium runtime deps — Playwright will fail to launch Chromium for this run"
else
  echo "WARNING: apt-get not available and bundled deps not found — Playwright will likely fail to launch Chromium"
fi

cd /home/site/wwwroot

# Best-effort Chromium launch validation at startup — never blocks API boot
# (the chatbot/API works without the crawler). Writes CHROMIUM LAUNCH
# OK/FAILED to the startup logs and a small status file so a broken
# deployment is visible immediately instead of only surfacing later as
# "Azure crawls fewer pages than localhost".
python3 -m crawler.chromium_healthcheck || echo "WARNING: Chromium healthcheck failed at startup — see logs above"

# Worker count: 2*CPU+1, capped at 9 to avoid excessive memory pressure.
# Azure App Service B/P-series typically has 1–4 vCPUs; cap prevents
# runaway allocation on under-resourced SKUs.
# I/O-bound async API — 2*cpu+1 (the CPU-bound formula) creates too many workers
# and multiplies startup cost (each worker runs the full ASGI lifespan independently).
# Default 4 covers B/P-series plans; override via GUNICORN_WORKERS app setting if needed.
GUNICORN_WORKERS=${GUNICORN_WORKERS:-4}
echo "Starting Gunicorn with $GUNICORN_WORKERS workers"

exec python -m gunicorn chatbot.main:app \
  -k uvicorn.workers.UvicornWorker \
  -w "$GUNICORN_WORKERS" \
  --bind=0.0.0.0:8000 \
  --timeout 120 \
  --capture-output \
  --error-logfile - \
  --access-logfile -
