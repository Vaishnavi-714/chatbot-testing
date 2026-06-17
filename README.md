# Techno-AI — Conversational Assistant for Technossus

RAG-based chatbot that crawls technossus.com, builds a vector knowledge base, and answers questions using locally-hosted Ollama models.

## Architecture

- **Crawler** (`crawler/`) — Full site graph traversal, parent-child document relationships
- **Chatbot** (`chatbot/`) — FastAPI + PostgreSQL/pgvector + Ollama RAG pipeline with session memory
- **Session Memory** — Sliding 5-turn window per session, stored in Redis
- **API Docs** — Swagger UI at `http://localhost:8000/docs`

---

## Local Setup (No Docker)

### Prerequisites

Install these before starting:

| Tool | Version | Install |
|------|---------|---------|
| Python | 3.11+ | [python.org](https://python.org) |
| Node | 20+ | [nodejs.org](https://nodejs.org) |
| Ollama | latest | [ollama.ai](https://ollama.ai) |
| PostgreSQL | 16+ with pgvector | see below |
| Redis | 7+ | see below |

**Install PostgreSQL + pgvector (macOS):**
```bash
brew install postgresql@16
brew services start postgresql@16
# Install pgvector extension
brew install pgvector

# Create database and user
psql postgres -c "CREATE USER technoai WITH PASSWORD 'technoai';"
psql postgres -c "CREATE DATABASE technoai OWNER technoai;"
psql technoai -c "CREATE EXTENSION IF NOT EXISTS vector;"
```

**Install PostgreSQL + pgvector (Linux):**
```bash
sudo apt install postgresql-16 postgresql-16-pgvector
sudo systemctl enable --now postgresql

sudo -u postgres psql -c "CREATE USER technoai WITH PASSWORD 'technoai';"
sudo -u postgres psql -c "CREATE DATABASE technoai OWNER technoai;"
sudo -u postgres psql technoai -c "CREATE EXTENSION IF NOT EXISTS vector;"
```

**Verify pgvector:**
```bash
psql postgresql://technoai:technoai@localhost:5432/technoai -c "SELECT extversion FROM pg_extension WHERE extname='vector';"
# Should return a version row (e.g., 0.7.0)
```

**Install Redis locally (macOS):**
```bash
brew install redis
brew services start redis
redis-cli ping              # should return: PONG
```

**Install Redis locally (Linux):**
```bash
sudo apt install redis-server
sudo systemctl enable --now redis-server
redis-cli ping              # should return: PONG
```

---

### Step 1 — Clone and configure environment

```bash
cp .env.example .env
```

Open `.env` and set at minimum:
```env
PGVECTOR_DSN=postgresql://technoai:technoai@localhost:5432/technoai
MEMORY_BACKEND=redis
REDIS_URL=redis://localhost:6379
ADMIN_API_TOKEN=choose-a-secret-token
```

All other values have working defaults for local use.

---

### Step 2 — Install Python dependencies

```bash
pip install -r requirements.txt
playwright install chromium
```

---

### Step 3 — Pull Ollama models

Make sure Ollama is running (`ollama serve` if not already), then:

```bash
ollama pull llama3
ollama pull nomic-embed-text
```

Verify:
```bash
ollama list
# Should show: llama3, nomic-embed-text
```

---

### Step 4 — Run the crawler

```bash
bash scripts/run_crawler.sh
```

This crawls technossus.com and writes three files to `data/crawled/`:

| File | Description |
|------|-------------|
| `pages.jsonl` | Individual page documents with `parent_url` |
| `page_graph.jsonl` | Parent → child edge records |
| `pages_enriched.jsonl` | Parent docs with `child_context[]` attached (used by ingestion) |

---

### Step 5 — Ingest into pgvector

```bash
bash scripts/run_ingest.sh full
```

This reads `pages_enriched.jsonl`, chunks it into parent/child/summary chunks, embeds with `nomic-embed-text`, and indexes into PostgreSQL via pgvector.

**Migrating from ChromaDB (existing data):**

If you have existing vectors in ChromaDB and want to migrate without re-embedding:

```bash
python scripts/migrate_chroma_to_pgvector.py \
    --chroma-dir data/vectorstore \
    --chroma-collection technossus_kb \
    --pg-dsn "postgresql://technoai:technoai@localhost:5432/technoai" \
    --table chunks \
    --dim 768
```

Verify the migration:
```bash
psql postgresql://technoai:technoai@localhost:5432/technoai \
    -c "SELECT COUNT(*) FROM chunks;"
# Should match ChromaDB count
```

---

### Step 6 — Start the backend

```bash
bash scripts/run_server.sh
```

- API: `http://localhost:8000`
- Swagger docs: `http://localhost:8000/docs`
- Prometheus metrics: `http://localhost:8000/metrics`

---

### Step 7 — Start the frontend

```bash
cd frontend
npm install
npm run dev
```

- Frontend: `http://localhost:5173`

Open the page and click the chat bubble (bottom-right) to start chatting.

---

### Verify everything is working

```bash
# Health check
curl http://localhost:8000/api/v1/health

# Detailed component health (checks pgvector, Ollama, Redis)
curl http://localhost:8000/api/v1/health/detailed

# Test a chat message
curl -X POST http://localhost:8000/api/v1/chat \
  -H "Content-Type: application/json" \
  -d '{"query": "What services does Technossus offer?"}'
```

---

## Running All Services (checklist)

Before starting the backend, make sure these are all up:

- [ ] `psql postgresql://technoai:technoai@localhost:5432/technoai -c "SELECT COUNT(*) FROM chunks;"` → returns a row count
- [ ] `redis-cli ping` → PONG
- [ ] `ollama list` → shows llama3 and nomic-embed-text
- [ ] `data/crawled/pages_enriched.jsonl` exists (crawler ran)
- [ ] `chunks` table in PostgreSQL is non-empty (ingest ran)

---

## Configuration

All values live in `config/settings.yaml` and can be overridden via `.env`. No hardcoded values in source code.

| Env Var | Description | Local default |
|---------|-------------|---------------|
| `CRAWLER_BASE_URL` | Website to crawl | `https://technossus.com` |
| `OLLAMA_URL` | Ollama server | `http://localhost:11434` |
| `ANSWER_MODEL` | LLM for answers | `llama3` |
| `EMBEDDING_MODEL` | Embedding model | `nomic-embed-text` |
| `PGVECTOR_DSN` | PostgreSQL connection string | `postgresql://technoai:technoai@localhost:5432/technoai` |
| `PGVECTOR_TABLE` | Table name for chunks | `chunks` |
| `MEMORY_BACKEND` | Session store | `redis` |
| `REDIS_URL` | Redis connection | `redis://localhost:6379` |
| `ADMIN_API_TOKEN` | Admin endpoint token | *(set in .env)* |
| `API_PORT` | Backend port | `8000` |

---

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| POST | `/api/v1/chat` | Main chat endpoint |
| GET | `/api/v1/health` | Liveness check |
| GET | `/api/v1/health/detailed` | Component health (pgvector, Ollama, Redis) |
| GET | `/api/v1/session/{id}/history` | Get last 5 turns for a session |
| DELETE | `/api/v1/session/{id}` | Clear session memory |
| POST | `/api/v1/admin/ingest` | Trigger re-ingestion (requires token) |
| GET | `/metrics` | Prometheus metrics |

---

## Docker Setup

The `docker-compose.yml` runs the full stack including PostgreSQL with pgvector:

```bash
docker compose up -d
```

Services started:

| Container | Port | Purpose |
|-----------|------|---------|
| `technoai-postgres` | 5432 | PostgreSQL 16 + pgvector |
| `technoai-redis` | 6379 | Session memory |
| `technoai-ollama` | 11434 | LLM inference |
| `technoai-chatbot` | 8000 | FastAPI backend |
| `technoai-frontend` | 80 | React frontend |
| `technoai-prometheus` | 9090 | Metrics |
| `technoai-grafana` | 3001 | Dashboards |

The chatbot service connects to PostgreSQL using `PGVECTOR_DSN=postgresql://technoai:technoai@postgres:5432/technoai`. The `chunks` table and `vector` extension are created automatically on first startup.

**Index tuning after full re-ingestion:**
```sql
-- Run in psql after a full re-ingest for optimal recall
DROP INDEX IF EXISTS chunks_embedding_idx;
CREATE INDEX chunks_embedding_idx ON chunks
    USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100);
```

---

## Running Tests

```bash
PYTHONPATH=. python3 -m pytest chatbot/tests/ crawler/tests/ -v
```

---

## Session Memory

Each user session stores up to the last 5 Q&A turns in Redis (TTL: 30 minutes). History is injected into:

- **Intent classification** — resolves follow-up queries ("tell me more about that")
- **Answer generation** — maintains conversational continuity
- **Next-question generation** — avoids suggesting already-asked questions

If Redis becomes unavailable mid-session, the system degrades gracefully: the current request proceeds with no history, and no error is shown to the user.
