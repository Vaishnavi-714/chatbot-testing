# Azure Deployment 503 Fix Plan — FastAPI Chatbot Backend

## Executive Summary

The zip deployment succeeds and app settings are applied, but the app returns 503 for every health check probe. This is a **startup crash**, not a routing or network issue. The gunicorn workers die during their async lifespan phase before they ever begin accepting requests. Five root causes compound each other.

---

## Root Cause Analysis

### RC-1 — `ContentDBService.initialize()` crashes the entire lifespan (CRITICAL)

**File:** `chatbot/main.py` (lines ~62-65), `admins/services/content_db_service.py`

In `lifespan()`:
```python
content_db = ContentDBService()
import asyncio
await asyncio.get_event_loop().run_in_executor(None, content_db.initialize)
app.state.content_db = content_db
```

`ContentDBService.initialize()` calls internally:
```python
def _get_conn():
    return psycopg2.connect(os.environ["PGVECTOR_DSN"])   # ← KeyError if unset
```

This uses `os.environ["PGVECTOR_DSN"]` with square brackets — **a hard crash (`KeyError`) if the variable is not set or is blank.** There is **no try/except** around the `run_in_executor` call in `lifespan()`. When this raises, the entire lifespan context manager propagates the exception, the uvicorn worker exits, gunicorn marks the worker as dead, and all requests return 503.

Even if `PGVECTOR_DSN` is set, if PostgreSQL is momentarily unreachable at the exact second the worker starts (common right after zip deploy while the DB connection warms up), the same crash happens.

### RC-2 — `asyncio.get_event_loop()` inside an async function (Python 3.10+)

**File:** `chatbot/main.py`

```python
await asyncio.get_event_loop().run_in_executor(None, content_db.initialize)
```

In Python 3.10+, calling `asyncio.get_event_loop()` inside a coroutine raises a `DeprecationWarning` and in some worker threading contexts (particularly uvicorn workers forked by gunicorn) can raise:

```
RuntimeError: There is no current event loop in thread 'MainThread'
```

The correct call inside an `async def` is `asyncio.get_running_loop()`.

### RC-3 — `--preload` is incompatible with async startup dependencies

**File:** `startup.sh`

```bash
exec python -m gunicorn chatbot.main:app \
  -k uvicorn.workers.UvicornWorker \
  -w 2 \
  --preload \            ← the problem
  ...
```

`--preload` instructs gunicorn to import and execute the module in the **master process** before forking workers. With `UvicornWorker`, this means:

1. `app = create_app()` runs in the master — OK because it is synchronous.
2. Workers fork and each runs its own uvicorn event loop + lifespan.
3. BUT: if `--preload` is combined with any module-level side effects that open sockets or connections (e.g. if psycopg2 ever opened a connection at import time), those file descriptors are inherited by all workers and become corrupted.

More critically: `--preload` with `UvicornWorker` has a known interaction bug where the lifespan callback fires in the wrong event loop context when the master has already executed module-level async machinery. The safer, officially-recommended pattern is to remove `--preload` and let each worker initialise independently. This also gives each worker a clean async event loop for the lifespan.

### RC-4 — No `connect_timeout` on PostgreSQL connections

**File:** `admins/services/content_db_service.py`, `chatbot/db/pgvector_client.py`

Both `psycopg2.connect(dsn)` calls use the raw DSN with no timeout. If PostgreSQL is unreachable, the default OS TCP connect timeout applies — which can be **over 2 minutes** on Azure's virtual network. With gunicorn's `--timeout 120`, workers are killed before the connection attempt finishes, producing a silent 503 with no useful log output.

### RC-5 — Smoke test is too short and too silent

**File:** `azure-pipelines-cd.yml`

```bash
for i in 1 2 3 4 5; do
  if curl -fsS "$URL"; then exit 0; fi
  echo "Waiting for app... ($i)"; sleep 15
done
```

Total wait: **5 × 15s = 75 seconds**. App Service + gunicorn startup (including pgvector schema init, content DB init, 2 worker forks) routinely takes 90–150 seconds after a fresh zip deploy. The probe fails before the app has finished booting even when nothing is actually broken.

Additionally the script provides no diagnostics — when it fails, there is no HTTP status code, no response body, and no indication of which specific component failed.

---

## Files to Inspect & Change

| File | Problem | Fix |
|---|---|---|
| `chatbot/main.py` | No try/except around `content_db.initialize()`, wrong `asyncio` call | Wrap in try/except, use `get_running_loop()` |
| `startup.sh` | `--preload` flag | Remove `--preload` |
| `chatbot/api/endpoints/health.py` | `/health` returns `ok` even when called before lifespan completes | Add startup guard; add `/health/ready` endpoint |
| `admins/services/content_db_service.py` | `os.environ["PGVECTOR_DSN"]` hard-crashes if unset | Use `os.environ.get()` with clear error |
| `chatbot/db/pgvector_client.py` | No connect_timeout on psycopg2 | Inject `connect_timeout=10` |
| `azure-pipelines-cd.yml` | Smoke test too short, no diagnostics | Extend to 12 × 20s, add curl verbose on failure |

---

## Exact Code Changes

### 1. `chatbot/main.py` — fix lifespan

**Before:**
```python
content_db = ContentDBService()
import asyncio
await asyncio.get_event_loop().run_in_executor(None, content_db.initialize)
app.state.content_db = content_db
```

**After:**
```python
import asyncio as _asyncio

content_db = ContentDBService()
try:
    loop = _asyncio.get_running_loop()
    await loop.run_in_executor(None, content_db.initialize)
    app.state.content_db = content_db
    log.info("Content DB initialized successfully")
except Exception as e:
    log.error(f"Content DB initialization failed — admin routes will be unavailable: {e}")
    app.state.content_db = None
```

Also mark startup as complete so the health endpoint can confirm readiness:

```python
app.state.startup_complete = True
```

Add `app.state.startup_complete = False` at the top of lifespan before all init, and set it to `True` at the end (before `yield`).

### 2. `startup.sh` — remove `--preload`

**Before:**
```bash
exec python -m gunicorn chatbot.main:app \
  -k uvicorn.workers.UvicornWorker \
  -w 2 \
  --bind=0.0.0.0:8000 \
  --timeout 120 \
  --preload \
  --capture-output \
  --error-logfile - \
  --access-logfile -
```

**After:**
```bash
exec python -m gunicorn chatbot.main:app \
  -k uvicorn.workers.UvicornWorker \
  -w 2 \
  --bind=0.0.0.0:8000 \
  --timeout 120 \
  --capture-output \
  --error-logfile - \
  --access-logfile -
```

(`--preload` line removed.)

### 3. `chatbot/api/endpoints/health.py` — add startup guard and `/health/ready`

**Current `/health`:**
```python
@router.get("/health", response_model=HealthResponse)
async def health():
    return HealthResponse(status="ok")
```

The `/health` endpoint itself is fine — it returns 200 immediately regardless of startup state, which is correct for a **liveness** probe. The 503s are not coming from this endpoint; they come from gunicorn/uvicorn not being ready to accept connections at all.

However, a **readiness** endpoint is missing. Azure App Service's health check probe and the smoke test should call `/health/ready` once the app is known to be up, to confirm the lifespan completed.

**Add:**
```python
@router.get("/health/ready")
async def health_ready(request: Request):
    """Readiness probe — confirms lifespan startup completed."""
    startup_complete = getattr(request.app.state, "startup_complete", False)
    if not startup_complete:
        from fastapi.responses import JSONResponse
        return JSONResponse(
            status_code=503,
            content={"status": "starting", "message": "App is still initialising"},
        )
    return HealthResponse(status="ok")
```

### 4. `admins/services/content_db_service.py` — safe env var access

**Before:**
```python
def _get_conn():
    return psycopg2.connect(os.environ["PGVECTOR_DSN"])
```

**After:**
```python
def _get_conn():
    dsn = os.environ.get("PGVECTOR_DSN", "")
    if not dsn:
        raise RuntimeError(
            "PGVECTOR_DSN environment variable is not set. "
            "Set it in Azure App Service configuration."
        )
    return psycopg2.connect(dsn, connect_timeout=10)
```

### 5. `chatbot/db/pgvector_client.py` — add connect_timeout

**Before:**
```python
def _new_connection(dsn: str):
    conn = psycopg2.connect(dsn)
    ...
```

**After:**
```python
def _new_connection(dsn: str):
    conn = psycopg2.connect(dsn, connect_timeout=10)
    ...
```

### 6. `azure-pipelines-cd.yml` — improve smoke test (both Staging and Production)

**Before:**
```bash
for i in 1 2 3 4 5; do
  if curl -fsS "$URL"; then
    echo "Health OK"; exit 0
  fi
  echo "Waiting for app... ($i)"; sleep 15
done
echo "Health check failed against $URL"; exit 1
```

**After:**
```bash
echo "Health check URL: $URL"
echo "Waiting 30s for App Service to restart after zip deploy..."
sleep 30

for i in $(seq 1 12); do
  HTTP_CODE=$(curl -o /tmp/health_resp.json -w "%{http_code}" -sS --max-time 10 "$URL" 2>/tmp/health_err.txt || true)
  if [ "$HTTP_CODE" = "200" ]; then
    echo "Health OK (attempt $i) — $(cat /tmp/health_resp.json)"
    exit 0
  fi
  echo "Attempt $i/12: HTTP $HTTP_CODE — $(cat /tmp/health_resp.json 2>/dev/null || cat /tmp/health_err.txt)"
  sleep 20
done

echo ""
echo "=== Health check failed after 12 attempts ==="
echo "Final response body: $(cat /tmp/health_resp.json 2>/dev/null)"
echo ""
echo "=== Recent App Service logs ==="
az webapp log tail \
  --name $(appName) \
  --resource-group $(resourceGroup) \
  --timeout 10 2>/dev/null || true
exit 1
```

Total wait: **30s initial + 12 × 20s = 270 seconds (4.5 min)** — enough for cold starts.

---

## Required Azure App Settings Checklist

The CD pipeline only sets infrastructure settings. These **must** be configured in Azure App Service → Configuration → Application Settings (or via Key Vault references):

### Core (required for startup)

| Setting | Example value | Notes |
|---|---|---|
| `PGVECTOR_DSN` | `postgresql://user:pass@host:5432/dbname` | **Without this, startup crashes (RC-1)** |
| `AZURE_OPENAI_API_KEY` | `sk-...` | Required for embedding at chat time |
| `AZURE_OPENAI_ENDPOINT` | `https://xxx.openai.azure.com/` | Required for embedding at chat time |
| `AZURE_OPENAI_DEPLOYMENT_NAME` | `gpt-4o` | Chat LLM deployment |
| `AZURE_EMBEDDING_DEPLOYMENT` | `tss-website-chatbot-text-embedding-3-small` | Embedding model |

### Optional (graceful degradation without these)

| Setting | Default | Notes |
|---|---|---|
| `MEMORY_BACKEND` | `in_memory` | Set `redis` only if Redis is provisioned |
| `REDIS_URL` | `redis://localhost:6379` | Only if `MEMORY_BACKEND=redis` |
| `ADMIN_API_TOKEN` | — | Admin API protection |
| `SENDGRID_API_KEY` | — | Contact form emails |
| `CORS_ORIGINS` | `*` | Lock down in production |

### Already set by CD pipeline (no action needed)

| Setting | Value |
|---|---|
| `SCM_DO_BUILD_DURING_DEPLOYMENT` | `0` |
| `ENABLE_ORYX_BUILD` | `false` |
| `WEBSITES_PORT` | `8000` |
| `APP_ENVIRONMENT` | `staging` / `production` |
| `APP_LOG_LEVEL` | `INFO` |
| `PYTHONPATH` | `/home/site/wwwroot/.python_packages/lib/site-packages:/home/site/wwwroot` |

---

## Startup Command Verification

`startup.sh` is deployed in the zip and invoked via:
```
bash /home/site/wwwroot/startup.sh
```

The gunicorn target `chatbot.main:app` is correct given `PYTHONPATH` includes `/home/site/wwwroot`.

After removing `--preload`, the command becomes:
```bash
python -m gunicorn chatbot.main:app \
  -k uvicorn.workers.UvicornWorker \
  -w 2 \
  --bind=0.0.0.0:8000 \
  --timeout 120 \
  --capture-output \
  --error-logfile - \
  --access-logfile -
```

---

## Local Verification Commands

```bash
# 1. Simulate missing PGVECTOR_DSN (should not crash the app — should degrade gracefully after fix)
unset PGVECTOR_DSN
cd /path/to/repo
PYTHONPATH=. uvicorn chatbot.main:app --host 0.0.0.0 --port 8000
# Expect: app starts, logs warning about content DB, /health returns 200

# 2. Run with all env vars set (normal path)
export PGVECTOR_DSN="postgresql://..."
export AZURE_OPENAI_API_KEY="..."
export AZURE_OPENAI_ENDPOINT="..."
PYTHONPATH=. uvicorn chatbot.main:app --host 0.0.0.0 --port 8000
curl http://localhost:8000/api/v1/health
# Expect: {"status":"ok","version":"1.0.0"}

# 3. Test gunicorn without --preload (simulates Azure)
PYTHONPATH=. gunicorn chatbot.main:app \
  -k uvicorn.workers.UvicornWorker \
  -w 1 --bind=0.0.0.0:8000 --timeout 120
curl http://localhost:8000/api/v1/health

# 4. Test readiness endpoint
curl http://localhost:8000/api/v1/health/ready
# Before lifespan: 503 {"status":"starting"}
# After lifespan: 200 {"status":"ok"}
```

---

## Azure Verification Steps

After deploying the fixed pipeline:

1. **Check App Service log stream immediately after deploy:**
   ```
   Azure Portal → App Service → Log stream
   ```
   Look for:
   - `Starting Techno-AI`
   - `Content DB initialized successfully` (or warning if DB unavailable)
   - `Techno-AI startup complete`
   - `[INFO] Booting worker with pid:`

2. **Confirm no `KeyError` or `RuntimeError`** in the log stream.

3. **Verify health endpoint manually:**
   ```bash
   curl -v https://technossus-website-bot-api-bfbwfgbffqexh3fm.westus2-01.azurewebsites.net/api/v1/health
   ```

4. **Verify readiness after lifespan:**
   ```bash
   curl https://technossus-website-bot-api-bfbwfgbffqexh3fm.westus2-01.azurewebsites.net/api/v1/health/ready
   ```

5. **Kudu console — confirm `admins/` is present:**
   ```
   https://<app>.scm.azurewebsites.net/api/vfs/site/wwwroot/admins/
   ```

6. **Check all required App Settings are populated:**
   ```
   Azure Portal → App Service → Configuration → Application Settings
   ```
   Confirm `PGVECTOR_DSN` is present and non-empty.

---

## Final Validation Checklist

- [ ] `startup.sh` — `--preload` removed
- [ ] `chatbot/main.py` — `content_db.initialize()` wrapped in try/except
- [ ] `chatbot/main.py` — `asyncio.get_event_loop()` → `asyncio.get_running_loop()`
- [ ] `chatbot/main.py` — `app.state.startup_complete` set to `True` after all init
- [ ] `chatbot/api/endpoints/health.py` — `/health/ready` endpoint added
- [ ] `admins/services/content_db_service.py` — `os.environ["PGVECTOR_DSN"]` → safe `.get()` with clear error + `connect_timeout=10`
- [ ] `chatbot/db/pgvector_client.py` — `connect_timeout=10` added
- [ ] `azure-pipelines-cd.yml` — smoke test extended to 270s with diagnostics (both Staging and Production stages)
- [ ] `azure-pipelines-ci.yml` — `admins/` copy already fixed (previous session)
- [ ] Azure App Settings — `PGVECTOR_DSN` confirmed set and reachable
- [ ] Azure App Settings — `AZURE_OPENAI_API_KEY` and `AZURE_OPENAI_ENDPOINT` confirmed set
- [ ] App Service Log Stream shows `Techno-AI startup complete`
- [ ] `GET /api/v1/health` returns `{"status":"ok","version":"1.0.0"}`
- [ ] `GET /api/v1/health/ready` returns `{"status":"ok","version":"1.0.0"}`
- [ ] Pipeline smoke test passes on next deploy
