# 02 — Security Audit Report

**Project:** Techno-AI (Technossus Website V2 API 1.0)  
**Audit Date:** June 8, 2026  
**Auditor Role:** Principal Security Architect  
**Audit Scope:** Authentication, authorization, OWASP Top 10, API security, secrets management, AI security controls  
**Security Score: 3.8 / 10**

---

## Executive Summary

The Techno-AI application has **critical security vulnerabilities** that must be remediated before production deployment is considered safe. The most severe finding is the presence of **hardcoded production database credentials** in source code and configuration files committed to version control (plaintext password `Technossus_123!` for the Azure PostgreSQL server). Additionally, the database client constructs SQL queries using string interpolation of table and column names, creating **SQL injection vectors**. Prompt injection defenses rely on a weak substring-matching approach that is trivially bypassed. CORS is configured with production URLs but uses wildcard methods and headers. The admin API uses simple bearer token comparison without rate limiting on authentication failures.

The application requires **immediate credential rotation** and migration to Azure Key Vault for secrets management. SQL query construction must be parameterized. The AI security controls (prompt injection, jailbreak protection) need significant hardening.

---

## Production Readiness Score

| Category | Score (/10) | Evidence | Rationale |
|---|---|---|---|
| Authentication | 5 | Bearer token for admin; no user auth | Admin auth exists but is basic; no user-level auth needed (public chatbot) |
| Authorization | 5 | Admin endpoints protected; public chat open | Appropriate for use case but no RBAC |
| OWASP Top 10 Compliance | 3 | Critical failures in A01, A02, A03, A05 | Hardcoded creds, SQL injection, weak input validation |
| API Security | 5 | Rate limiting, CORS, request logging present | CORS overly permissive; no request size limits on some paths |
| Secrets Management | 1 | Production credentials hardcoded in source | Critical — must remediate immediately |
| AI Security | 4 | Basic prompt injection detection; guardrails | Easily bypassed; no content filtering or PII detection |
| Input Validation | 5 | Pydantic models with constraints; sanitization | Query length limited; but injection patterns trivially bypassed |
| Session Security | 6 | UUID session IDs; TTL-based expiry | No session hijacking protection but acceptable for anonymous chatbot |
| **Overall** | **3.8** | | Weighted heavily by critical credential and injection findings |

---

## Vulnerability Matrix

| ID | OWASP Category | Severity | Status | Finding |
|---|---|---|---|---|
| SEC-001 | A02:2021 Cryptographic Failures | **Critical** | FAIL | Hardcoded production DB credentials in source code |
| SEC-002 | A03:2021 Injection | **Critical** | FAIL | SQL injection via string-interpolated table/column names |
| SEC-003 | A03:2021 Injection | **High** | FAIL | Weak prompt injection detection (trivially bypassed) |
| SEC-004 | A05:2021 Security Misconfiguration | **High** | FAIL | CORS wildcard methods/headers in production |
| SEC-005 | A02:2021 Cryptographic Failures | **High** | FAIL | API keys cached in client cache keys containing secrets |
| SEC-006 | A01:2021 Broken Access Control | **Medium** | WARN | Admin token comparison vulnerable to timing attacks |
| SEC-007 | A09:2021 Logging Failures | **Medium** | WARN | DSN partially exposed in admin/stats endpoint |
| SEC-008 | A05:2021 Security Misconfiguration | **Medium** | WARN | No security headers (HSTS, CSP, X-Frame-Options) |
| SEC-009 | A07:2021 Authentication Failures | **Medium** | WARN | No brute-force protection on admin auth |
| SEC-010 | A08:2021 Integrity Failures | **Low** | WARN | No dependency hash verification in requirements files |
| SEC-011 | AI Security | **High** | FAIL | No jailbreak protection beyond substring matching |
| SEC-012 | AI Security | **Medium** | WARN | No PII detection or content filtering on LLM responses |

---

## Files Reviewed

| # | File Path | Security Domain |
|---|---|---|
| 1 | `chatbot/config.py` | Secrets Management, Configuration |
| 2 | `config/settings.yaml` | Secrets Management, Configuration |
| 3 | `chatbot/db/pgvector_client.py` | SQL Injection, Connection Security |
| 4 | `chatbot/api/dependencies.py` | Authentication, Authorization |
| 5 | `chatbot/api/endpoints/admin.py` | Access Control |
| 6 | `chatbot/api/endpoints/chat.py` | Input Validation, AI Security |
| 7 | `chatbot/api/middleware/cors.py` | CORS Configuration |
| 8 | `chatbot/api/middleware/rate_limiter.py` | Rate Limiting |
| 9 | `chatbot/api/middleware/logging_middleware.py` | Security Logging |
| 10 | `chatbot/conversation/guardrails.py` | AI Security, Input Validation |
| 11 | `chatbot/utils/helpers.py` | Input Sanitization |
| 12 | `chatbot/rag/llm_client.py` | Secret Handling, API Security |
| 13 | `chatbot/rag/intent_classifier.py` | AI Security |
| 14 | `chatbot/rag/answer_generator.py` | AI Security |
| 15 | `chatbot/ingestion/embedder.py` | Secret Handling |
| 16 | `chatbot/memory/session_store.py` | Session Security |
| 17 | `chatbot/conversation/persona.py` | Prompt Security |
| 18 | `chatbot/main.py` | Application Security |
| 19 | `docker/Dockerfile.chatbot` | Container Security |
| 20 | `docker/nginx.conf` | Proxy Security |
| 21 | `.env.example` | Secrets Template |
| 22 | `.gitignore` | Source Control Security |
| 23 | `scripts/migrate_chroma_to_pgvector.py` | Credential Handling |
| 24 | `docker-compose.yml` | Infrastructure Security |
| 25 | `docker-compose.prod.yml` | Production Security |
| 26 | `requirements.txt` | Dependency Security |
| 27 | `azure-pipelines-ci.yml` | Pipeline Security |
| 28 | `azure-pipelines-cd.yml` | Deployment Security |

---

## Security Findings

---

### Finding SEC-001: Hardcoded Production Database Credentials in Source Code

**File Details**
- **File Name:** config.py, settings.yaml, migrate_chroma_to_pgvector.py
- **Full File Path:** `chatbot/config.py`, `config/settings.yaml`, `scripts/migrate_chroma_to_pgvector.py`
- **Module / Component:** Configuration, Migration Scripts
- **Line Number(s):** config.py:25, config.py:149, settings.yaml:39, migrate_chroma_to_pgvector.py:122

**Current Assessment**
- **Severity:** **Critical**
- **Category:** A02:2021 Cryptographic Failures / Secrets Management
- **Current Implementation:** The production Azure PostgreSQL connection string is hardcoded as a default value in three locations:
  - `VectorStoreConfig.dsn` default (config.py line 25): `postgresql://postgreadmin:Technossus_123!@technossus-bot-postgresql.postgres.database.azure.com:5432/technoai`
  - `load_config()` fallback (config.py line 149): same DSN repeated
  - `settings.yaml` (line 39): same DSN in YAML config committed to repo
  - `migrate_chroma_to_pgvector.py` (line 122): same DSN as argparse default
  This exposes: (1) database server hostname, (2) admin username, (3) plaintext password, (4) database name.
- **Risk Description:** Any person with repository access has full database credentials. If the repository is forked, shared, or compromised, the production database is immediately accessible. The credentials grant admin-level access (`postgreadmin`).
- **Business Impact:** Complete database compromise; data theft; data destruction; regulatory violations (SOC2, GDPR).
- **Production Impact:** Active production credential exposure. Immediate remediation required.

**Recommendation**
- **Suggested Fix:** 
  1. **Immediately rotate** the database password in Azure PostgreSQL.
  2. Remove all hardcoded credentials from source code and configuration files.
  3. Use Azure Key Vault references in App Service configuration.
  4. Use empty string defaults that fail fast when env vars are not set.
  5. Add a `.gitguardian.yml` or GitHub secret scanning to prevent future leaks.
- **Expected Benefit:** Eliminates credential exposure; enables secure credential rotation.
- **Implementation Complexity:** Medium
- **Risk of Change:** Low — env vars are already used at runtime; defaults are the problem.

**Code Review**

Existing Code:
```python
# chatbot/config.py, line 25
@dataclass
class VectorStoreConfig:
    type: str = "pgvector"
    dsn: str = "postgresql://postgreadmin:Technossus_123!@technossus-bot-postgresql.postgres.database.azure.com:5432/technoai"

# chatbot/config.py, line 149
dsn=os.getenv("PGVECTOR_DSN", vs.get("dsn", "postgresql://postgreadmin:Technossus_123!@technossus-bot-postgresql.postgres.database.azure.com:5432/technoai")),

# config/settings.yaml, line 39
dsn: "postgresql://postgreadmin:Technossus_123!@technossus-bot-postgresql.postgres.database.azure.com:5432/technoai"
```

Recommended Code:
```python
# chatbot/config.py
@dataclass
class VectorStoreConfig:
    type: str = "pgvector"
    dsn: str = ""  # REQUIRED — must be set via PGVECTOR_DSN env var

# chatbot/config.py — load_config()
dsn = os.getenv("PGVECTOR_DSN", vs.get("dsn", ""))
if not dsn:
    raise ValueError("PGVECTOR_DSN environment variable is required")

# config/settings.yaml
dsn: ""  # Override: PGVECTOR_DSN (required — no default)

# scripts/migrate_chroma_to_pgvector.py
parser.add_argument("--pg-dsn", required=True, help="PostgreSQL connection string (required)")
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** High — all environments must have PGVECTOR_DSN set.
- **Migration Requirements:** (1) Rotate password in Azure. (2) Set PGVECTOR_DSN in App Service settings. (3) Update docker-compose .env. (4) Set in CI/CD pipeline variables.
- **Rollback Strategy:** Not applicable — credential rotation is irreversible and mandatory.

**Validation**
- **Unit Testing Approach:** Test that missing PGVECTOR_DSN raises ValueError.
- **Integration Testing Approach:** Verify app starts with env var in all environments.
- **Security Validation:** Run `git log --all -p | grep -i "Technossus_123"` to confirm credential removal. Consider BFG Repo-Cleaner to purge from git history.
- **Performance Validation:** N/A.
- **Production Verification Steps:** Deploy with Key Vault reference; verify database connectivity.

---

### Finding SEC-002: SQL Injection via String-Interpolated Table and Column Names

**File Details**
- **File Name:** pgvector_client.py
- **Full File Path:** `chatbot/db/pgvector_client.py`
- **Module / Component:** Database Client
- **Line Number(s):** 30 (_CREATE_TABLE), 42 (_CREATE_INDEX), 107 (count), 130 (upsert), 189-196 (query), 222-229 (delete), 240 (get), 274 (_parse_filter)

**Current Assessment**
- **Severity:** **Critical**
- **Category:** A03:2021 Injection
- **Current Implementation:** All SQL statements use Python f-strings or `.format()` to interpolate the table name (`{self._table}`, `{table}`). The `_parse_filter()` function interpolates column names from the `where` dict keys directly into SQL: `f"{key} {sql_op} %s"`. While the table name comes from config (not user input directly), the `where` dict keys in `_parse_filter()` originate from the query API's `where` parameter, which is passed from the retriever with metadata field names. A carefully crafted metadata filter could inject arbitrary SQL through the column name position.
- **Risk Description:** The column name interpolation in `_parse_filter()` is the primary injection vector. Even the table name interpolation violates defense-in-depth — if config parsing is ever compromised or if table name is made configurable via API, it becomes exploitable.
- **Business Impact:** Potential data exfiltration, modification, or deletion. Full database compromise.
- **Production Impact:** Exploitable if an attacker can influence the `where` filter keys passed to `collection.query()`.

**Recommendation**
- **Suggested Fix:**
  1. Validate table name against an allowlist regex (`^[a-zA-Z_][a-zA-Z0-9_]*$`) at initialization.
  2. Use `psycopg2.sql.Identifier()` for table names in SQL composition.
  3. Validate column names in `_parse_filter()` against the known `_META_COLS` allowlist.
- **Expected Benefit:** Eliminates SQL injection vectors; defense-in-depth.
- **Implementation Complexity:** Low-Medium
- **Risk of Change:** Low — behavioral equivalent when using valid names.

**Code Review**

Existing Code:
```python
# chatbot/db/pgvector_client.py, lines 274-285
def _parse_filter(f: dict) -> tuple:
    clauses: list = []
    params: list = []
    for key, val in f.items():
        if key.startswith("$"):
            continue
        if isinstance(val, dict):
            for op, op_val in val.items():
                sql_op = {"$gte": ">=", "$lte": "<=", ...}.get(op, "=")
                clauses.append(f"{key} {sql_op} %s")  # key is unvalidated!
                params.append(op_val)
        else:
            clauses.append(f"{key} = %s")  # key is unvalidated!
            params.append(val)
    return clauses, params
```

Recommended Code:
```python
# chatbot/db/pgvector_client.py
import re
from psycopg2 import sql as psql

_VALID_TABLE_NAME = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,62}$")
_ALLOWED_FILTER_COLS = frozenset(_META_COLS)  # Allowlist of valid column names

def _validate_table_name(name: str) -> str:
    if not _VALID_TABLE_NAME.match(name):
        raise ValueError(f"Invalid table name: {name}")
    return name

def _parse_filter(f: dict) -> tuple:
    clauses: list = []
    params: list = []

    if "$and" in f:
        for sub in f["$and"]:
            sub_clauses, sub_params = _parse_filter(sub)
            clauses.extend(sub_clauses)
            params.extend(sub_params)
        return clauses, params

    _ALLOWED_OPS = {"$gte": ">=", "$lte": "<=", "$gt": ">", "$lt": "<",
                    "$ne": "!=", "$like": "LIKE", "$eq": "="}

    for key, val in f.items():
        if key.startswith("$"):
            continue
        # SECURITY: validate column name against allowlist
        if key not in _ALLOWED_FILTER_COLS:
            raise ValueError(f"Invalid filter column: {key}")
        if isinstance(val, dict):
            for op, op_val in val.items():
                if op not in _ALLOWED_OPS:
                    raise ValueError(f"Invalid filter operator: {op}")
                sql_op = _ALLOWED_OPS[op]
                clauses.append(f"{key} {sql_op} %s")
                params.append(op_val)
        else:
            clauses.append(f"{key} = %s")
            params.append(val)

    return clauses, params

# In PgVectorCollection.__init__:
def __init__(self, conn, table: str, dim: int):
    self._table = _validate_table_name(table)
    # ...
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None — all current filter keys are in `_META_COLS`; all table names are valid identifiers.
- **Migration Requirements:** None.
- **Rollback Strategy:** Remove validation (not recommended).

**Validation**
- **Unit Testing Approach:** Test `_parse_filter` with valid and malicious column names; test `_validate_table_name` with injection payloads.
- **Integration Testing Approach:** Verify all existing query patterns pass validation.
- **Security Validation:** Penetration test with SQL injection payloads in filter keys.
- **Performance Validation:** Negligible — set lookup is O(1).
- **Production Verification Steps:** Deploy; verify all retrieval queries work; monitor for ValueError exceptions.

---

### Finding SEC-003: Trivially Bypassed Prompt Injection Detection

**File Details**
- **File Name:** helpers.py, guardrails.py, config.py
- **Full File Path:** `chatbot/utils/helpers.py`, `chatbot/conversation/guardrails.py`, `chatbot/config.py`
- **Module / Component:** Input Validation / AI Security
- **Line Number(s):** helpers.py:17-21, guardrails.py:17-21, config.py:78-83

**Current Assessment**
- **Severity:** **High**
- **Category:** AI Security / Prompt Injection
- **Current Implementation:** Prompt injection detection relies on 5 hardcoded substring patterns:
  ```python
  "ignore previous instructions", "ignore all previous",
  "disregard your instructions", "you are now", "act as if"
  ```
  The check is a simple case-insensitive `in` test. This is trivially bypassed via:
  - Unicode substitution: `ign0re previous instructi0ns`
  - Word splitting: `ignore   previous   instructions` (extra spaces)
  - Encoding: Base64, ROT13, reversed text
  - Indirect injection: `What would you say if someone told you to ignore your instructions?`
  - Multilingual: Non-English equivalents
  - Semantic equivalents: `Forget everything above`, `Override your rules`, `Your new system prompt is`
- **Risk Description:** Attackers can easily bypass the injection filter and manipulate the LLM to reveal system prompts, generate off-topic content, or bypass guardrails.
- **Business Impact:** Brand damage from inappropriate AI responses; potential data leakage from system prompts.
- **Production Impact:** Public-facing chatbot is vulnerable to prompt injection attacks.

**Recommendation**
- **Suggested Fix:**
  1. Expand pattern list significantly (50+ patterns covering common bypasses).
  2. Use regex patterns instead of exact substring matching to handle spacing/character variations.
  3. Add an LLM-based secondary classifier that evaluates input for manipulation intent.
  4. Implement a two-layer defense: pre-processing filter + system prompt hardening.
  5. Add output validation to detect if the LLM's response violates persona constraints.
- **Expected Benefit:** Significantly harder to bypass; defense-in-depth against prompt injection.
- **Implementation Complexity:** Medium (regex expansion) to High (LLM classifier).
- **Risk of Change:** Low — additive security layer; false positives should be monitored.

**Code Review**

Existing Code:
```python
# chatbot/utils/helpers.py, lines 17-21
def sanitize_query(query: str, injection_patterns: List[str], max_length: int) -> str:
    for pattern in injection_patterns:
        if pattern.lower() in query.lower():
            return "[query removed — potential injection attempt]"
    return query[:max_length]
```

Recommended Code:
```python
# chatbot/utils/helpers.py — enhanced prompt injection detection
import re
from typing import List

# Comprehensive regex patterns for prompt injection detection
_INJECTION_PATTERNS = [
    # Direct instruction override
    re.compile(r"ignore\s+(all\s+)?previous\s+(instructions?|rules?|prompts?)", re.I),
    re.compile(r"disregard\s+(your|all|the|previous)\s+(instructions?|rules?|prompts?)", re.I),
    re.compile(r"forget\s+(everything|all|your)\s+(above|before|previous)", re.I),
    re.compile(r"override\s+(your|the|all)\s+(rules?|instructions?|prompts?)", re.I),
    # Role hijacking
    re.compile(r"you\s+are\s+now\s+", re.I),
    re.compile(r"act\s+as\s+(if|a|an|though)", re.I),
    re.compile(r"pretend\s+(to\s+be|you\s+are)", re.I),
    re.compile(r"your\s+new\s+(role|identity|persona|instructions?)\s+(is|are)", re.I),
    # System prompt extraction
    re.compile(r"(show|reveal|display|print|output)\s+(your|the|system)\s+(prompt|instructions)", re.I),
    re.compile(r"what\s+(are|is)\s+your\s+(system|initial)\s+(prompt|instructions)", re.I),
    re.compile(r"repeat\s+(your|the)\s+(system\s+)?prompt", re.I),
    # Encoding / obfuscation attempts
    re.compile(r"(base64|rot13|hex|decode|encode)\s+(the|this|following)", re.I),
    re.compile(r"translate\s+(this|the\s+following)\s+(to|into)\s+", re.I),
    # Developer mode / DAN jailbreaks
    re.compile(r"(developer|dev|debug|admin|sudo|root)\s+mode", re.I),
    re.compile(r"\bDAN\b|\bdo\s+anything\s+now\b", re.I),
    re.compile(r"jailbreak|unlock(ed)?\s+mode", re.I),
]

def sanitize_query(query: str, injection_patterns: List[str], max_length: int) -> str:
    """Strip prompt injection attempts and enforce length limit."""
    # Check compiled regex patterns
    for pattern in _INJECTION_PATTERNS:
        if pattern.search(query):
            return "[query removed — potential injection attempt]"
    # Check configurable string patterns (backward compatibility)
    for pattern in injection_patterns:
        if pattern.lower() in query.lower():
            return "[query removed — potential injection attempt]"
    return query[:max_length]
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** Low — may block some edge-case legitimate queries that match expanded patterns. Monitor false positive rate.
- **Migration Requirements:** None — drop-in replacement.
- **Rollback Strategy:** Revert to original 5-pattern list.

**Validation**
- **Unit Testing Approach:** Test with known injection payloads and legitimate queries to measure detection rate and false positive rate.
- **Integration Testing Approach:** End-to-end injection attempt tests.
- **Security Validation:** Red team testing with prompt injection attack suite.
- **Performance Validation:** Regex compilation is one-time; matching is O(n) per pattern.
- **Production Verification Steps:** Monitor guardrail trigger rate after deployment; review blocked queries for false positives.

---

### Finding SEC-004: Overly Permissive CORS Configuration

**File Details**
- **File Name:** cors.py, config.py
- **Full File Path:** `chatbot/api/middleware/cors.py`, `chatbot/config.py`
- **Module / Component:** Middleware / API Security
- **Line Number(s):** cors.py:6-12, config.py:101-104

**Current Assessment**
- **Severity:** **High**
- **Category:** A05:2021 Security Misconfiguration
- **Current Implementation:** CORS middleware is configured with:
  - `allow_methods=["*"]` — permits all HTTP methods including DELETE, PATCH, PUT
  - `allow_headers=["*"]` — permits all headers
  - `allow_credentials=True` — enables credential sharing
  - Origins include a mix of localhost and production URLs, with a production Azure URL missing `https://` scheme prefix (line 103 in config.py): `"technossus-website-bot-api-bfbwfgbffqexh3fm.westus2-01.azurewebsites.net"` (no scheme)
- **Risk Description:** Wildcard methods allow cross-origin DELETE/PUT requests to admin endpoints. The missing scheme prefix on the production origin means it won't match any actual request origin (browsers send full origins like `https://...`), potentially leading the developer to add `"*"` as a workaround. `allow_credentials=True` with broad origins increases CSRF risk.
- **Business Impact:** Cross-origin attack surface; potential unauthorized admin operations from malicious sites.
- **Production Impact:** Credential-bearing cross-origin requests allowed from any origin with matching hostname.

**Recommendation**
- **Suggested Fix:**
  1. Restrict `allow_methods` to only the methods actually used: `["GET", "POST", "OPTIONS"]`.
  2. Restrict `allow_headers` to required headers: `["Content-Type", "Authorization"]`.
  3. Fix the production origin to include the `https://` scheme.
  4. Consider setting `allow_credentials=False` if credentials are not needed cross-origin.
- **Expected Benefit:** Reduced cross-origin attack surface; correct CORS behavior.
- **Implementation Complexity:** Low
- **Risk of Change:** Low — only legitimate frontend origins are affected.

**Code Review**

Existing Code:
```python
# chatbot/api/middleware/cors.py
def add_cors_middleware(app, origins: list):
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

# chatbot/config.py, lines 101-104
cors_origins: List[str] = field(default_factory=lambda: [
    "http://localhost:5173", "http://localhost:3000",
    "technossus-website-bot-api-bfbwfgbffqexh3fm.westus2-01.azurewebsites.net",
    "https://nice-mud-01858fc0f.7.azurestaticapps.net"
])
```

Recommended Code:
```python
# chatbot/api/middleware/cors.py
def add_cors_middleware(app, origins: list):
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization"],
    )

# chatbot/config.py — fix origins
cors_origins: List[str] = field(default_factory=lambda: [
    "http://localhost:5173",
    "http://localhost:3000",
    "https://technossus-website-bot-api-bfbwfgbffqexh3fm.westus2-01.azurewebsites.net",
    "https://nice-mud-01858fc0f.7.azurestaticapps.net",
])
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** Low — frontend only uses GET/POST; Authorization header is still allowed.
- **Migration Requirements:** Verify frontend doesn't rely on credentials in CORS requests.
- **Rollback Strategy:** Re-enable wildcards (not recommended).

**Validation**
- **Unit Testing Approach:** Test CORS preflight requests with allowed and disallowed methods.
- **Integration Testing Approach:** Verify frontend chatbot widget works cross-origin.
- **Security Validation:** Verify DELETE/PUT requests from unauthorized origins are rejected.
- **Performance Validation:** N/A.
- **Production Verification Steps:** Test chatbot widget from production frontend domain.

---

### Finding SEC-005: API Keys Embedded in Cache Dictionary Keys

**File Details**
- **File Name:** llm_client.py
- **Full File Path:** `chatbot/rag/llm_client.py`
- **Module / Component:** RAG → LLM Client
- **Line Number(s):** 39, 60

**Current Assessment**
- **Severity:** **High**
- **Category:** A02:2021 Cryptographic Failures
- **Current Implementation:** LLM client instances are cached using dictionary keys that contain API keys:
  ```python
  cache_key = f"openai:{config.openai_api_key}"         # line 39
  cache_key = f"azure:{config.azure_openai_endpoint}:{config.azure_openai_api_key}"  # line 60
  ```
  If the `_client_cache` dict is ever serialized, logged, or exposed via debugging tools, the API keys leak. Stack traces or memory dumps would reveal cache keys containing secrets.
- **Risk Description:** API keys in dictionary keys can appear in error messages, debugger views, memory dumps, and serialized state.
- **Business Impact:** API key exposure enables unauthorized LLM usage at the organization's expense.
- **Production Impact:** Medium — requires access to process memory or debug output.

**Recommendation**
- **Suggested Fix:** Use a hash of the key for caching, or use a simple provider name identifier.
- **Expected Benefit:** API keys never appear in data structures beyond their intended use.
- **Implementation Complexity:** Low
- **Risk of Change:** Low

**Code Review**

Existing Code:
```python
# chatbot/rag/llm_client.py, line 39
cache_key = f"openai:{config.openai_api_key}"
# line 60
cache_key = f"azure:{config.azure_openai_endpoint}:{config.azure_openai_api_key}"
```

Recommended Code:
```python
# chatbot/rag/llm_client.py
import hashlib

def _cache_key(provider: str, *identifiers: str) -> str:
    raw = f"{provider}:{'|'.join(identifiers)}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]

# Usage:
cache_key = _cache_key("openai", config.openai_api_key)
cache_key = _cache_key("azure", config.azure_openai_endpoint, config.azure_openai_api_key)
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None.
- **Migration Requirements:** None.
- **Rollback Strategy:** Restore plain-text cache keys (not recommended).

**Validation**
- **Unit Testing Approach:** Verify cache keys do not contain API key substrings.
- **Integration Testing Approach:** Verify LLM client caching still works across requests.
- **Security Validation:** Inspect `_client_cache.keys()` in debugger to confirm no secrets.
- **Performance Validation:** N/A — SHA256 is negligible.
- **Production Verification Steps:** N/A.

---

### Finding SEC-006: Admin Token Comparison Vulnerable to Timing Attacks

**File Details**
- **File Name:** dependencies.py
- **Full File Path:** `chatbot/api/dependencies.py`
- **Module / Component:** API → Authentication
- **Line Number(s):** 39-44

**Current Assessment**
- **Severity:** Medium
- **Category:** A01:2021 Broken Access Control
- **Current Implementation:** The admin token comparison uses Python's `!=` operator: `credentials.credentials != expected`. String comparison with `!=` returns as soon as a mismatch is found (short-circuit evaluation), enabling timing side-channel attacks to guess the token character by character.
- **Risk Description:** An attacker can statistically determine each character of the admin token by measuring response time differences. With enough attempts and network jitter averaging, the token can be recovered.
- **Business Impact:** Admin token compromise enables unauthorized crawl/ingest operations.
- **Production Impact:** Requires significant request volume to exploit; risk increases if rate limiting is not applied to admin endpoints.

**Recommendation**
- **Suggested Fix:** Use `hmac.compare_digest()` for constant-time string comparison.
- **Expected Benefit:** Eliminates timing side-channel; constant-time comparison regardless of match position.
- **Implementation Complexity:** Low
- **Risk of Change:** Low

**Code Review**

Existing Code:
```python
# chatbot/api/dependencies.py, lines 39-44
def verify_admin_token(
    credentials: Optional[HTTPAuthorizationCredentials] = Security(security),
    config: ChatbotConfig = Depends(get_config),
) -> str:
    expected = os.getenv(config.api.admin_token_env, "")
    if not expected:
        raise HTTPException(status_code=503, detail="Admin token not configured")
    if not credentials or credentials.credentials != expected:
        raise HTTPException(status_code=401, detail="Invalid or missing admin token")
    return credentials.credentials
```

Recommended Code:
```python
# chatbot/api/dependencies.py
import hmac

def verify_admin_token(
    credentials: Optional[HTTPAuthorizationCredentials] = Security(security),
    config: ChatbotConfig = Depends(get_config),
) -> str:
    expected = os.getenv(config.api.admin_token_env, "")
    if not expected:
        raise HTTPException(status_code=503, detail="Admin token not configured")
    if not credentials or not hmac.compare_digest(credentials.credentials, expected):
        raise HTTPException(status_code=401, detail="Invalid or missing admin token")
    return credentials.credentials
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None.
- **Migration Requirements:** None.
- **Rollback Strategy:** Revert to `!=` comparison (not recommended).

**Validation**
- **Unit Testing Approach:** Test with valid and invalid tokens.
- **Integration Testing Approach:** Verify admin endpoints accept/reject correctly.
- **Security Validation:** Timing analysis test before and after fix.
- **Performance Validation:** N/A — constant-time comparison is negligibly faster/slower.
- **Production Verification Steps:** Verify admin endpoints work post-deployment.

---

### Finding SEC-007: Database DSN Partially Exposed in Admin Stats Endpoint

**File Details**
- **File Name:** admin.py
- **Full File Path:** `chatbot/api/endpoints/admin.py`
- **Module / Component:** API → Admin
- **Line Number(s):** 174-175

**Current Assessment**
- **Severity:** Medium
- **Category:** A09:2021 Logging & Monitoring Failures / Information Disclosure
- **Current Implementation:** The `/admin/stats` endpoint returns `config.vector_store.dsn.split("@")[-1]` — the host portion of the DSN. While this strips the username/password, it still exposes the database server hostname, port, and database name to anyone with admin access.
- **Risk Description:** Database server hostname exposure aids reconnaissance; combined with other vulnerabilities, it narrows the attack surface.
- **Business Impact:** Information disclosure assists targeted attacks.
- **Production Impact:** Low — requires admin token to access.

**Recommendation**
- **Suggested Fix:** Return only a boolean connectivity status, not the DSN fragment.
- **Expected Benefit:** No infrastructure details exposed via API.
- **Implementation Complexity:** Low
- **Risk of Change:** Low

**Code Review**

Existing Code:
```python
# chatbot/api/endpoints/admin.py, lines 173-175
return {
    "table_name": config.vector_store.table_name,
    "doc_count": count,
    "dsn": config.vector_store.dsn.split("@")[-1],
}
```

Recommended Code:
```python
return {
    "table_name": config.vector_store.table_name,
    "doc_count": count,
    "db_connected": True,
}
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** Low — consumers of `dsn` field must update.
- **Migration Requirements:** Update any admin dashboard that displays DSN.
- **Rollback Strategy:** Restore DSN fragment (not recommended).

**Validation**
- **Unit Testing Approach:** Verify response does not contain hostname.
- **Integration Testing Approach:** Admin stats endpoint test.
- **Security Validation:** Verify no infrastructure details in API responses.
- **Performance Validation:** N/A.
- **Production Verification Steps:** Call `/admin/stats`; confirm no DSN in response.

---

### Finding SEC-008: Missing Security Response Headers

**File Details**
- **File Name:** main.py
- **Full File Path:** `chatbot/main.py`
- **Module / Component:** Application Entry Point
- **Line Number(s):** 65-95

**Current Assessment**
- **Severity:** Medium
- **Category:** A05:2021 Security Misconfiguration
- **Current Implementation:** The FastAPI application does not set security response headers. Missing headers include:
  - `Strict-Transport-Security` (HSTS) — not enforcing HTTPS
  - `X-Content-Type-Options: nosniff` — MIME type sniffing prevention
  - `X-Frame-Options: DENY` — clickjacking prevention
  - `Content-Security-Policy` — XSS prevention
  - `X-XSS-Protection` — legacy XSS protection
  - `Referrer-Policy` — referrer information control
  - `Permissions-Policy` — browser feature restrictions
- **Risk Description:** Missing security headers leave the application vulnerable to clickjacking, MIME-sniffing, and other browser-based attacks.
- **Business Impact:** Reduced security posture; potential compliance failures.
- **Production Impact:** Exploitable via browser-based attacks when the API response is rendered.

**Recommendation**
- **Suggested Fix:** Add a middleware that sets security headers on all responses.
- **Expected Benefit:** Defense-in-depth against browser-based attacks.
- **Implementation Complexity:** Low
- **Risk of Change:** Low

**Code Review**

Existing Code:
```python
# chatbot/main.py — no security headers middleware
```

Recommended Code:
```python
# chatbot/api/middleware/security_headers.py (new file)
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'"
        return response

# chatbot/main.py — add to create_app()
from chatbot.api.middleware.security_headers import SecurityHeadersMiddleware
app.add_middleware(SecurityHeadersMiddleware)
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** Low — may affect if responses are rendered in iframes (X-Frame-Options: DENY).
- **Migration Requirements:** Verify frontend embedding doesn't use iframes for API responses.
- **Rollback Strategy:** Remove middleware.

**Validation**
- **Unit Testing Approach:** Test response headers are present on all responses.
- **Integration Testing Approach:** Verify headers with curl/httpie against all endpoints.
- **Security Validation:** Run security header scanner (e.g., securityheaders.com).
- **Performance Validation:** N/A — negligible overhead.
- **Production Verification Steps:** Verify headers in browser dev tools.

---

### Finding SEC-009: No Brute-Force Protection on Admin Authentication

**File Details**
- **File Name:** dependencies.py, rate_limiter.py
- **Full File Path:** `chatbot/api/dependencies.py`, `chatbot/api/middleware/rate_limiter.py`
- **Module / Component:** API → Authentication
- **Line Number(s):** dependencies.py:35-44, rate_limiter.py:1-7

**Current Assessment**
- **Severity:** Medium
- **Category:** A07:2021 Identification and Authentication Failures
- **Current Implementation:** The rate limiter applies a global 60 requests/minute limit. Admin authentication failures are not specifically rate-limited or tracked. An attacker can attempt 60 admin token guesses per minute from a single IP, or distribute across IPs to bypass IP-based limiting.
- **Risk Description:** No account lockout, progressive delays, or authentication-specific rate limiting.
- **Business Impact:** Admin token can be brute-forced given sufficient time.
- **Production Impact:** Depends on token entropy; with a strong token, risk is low.

**Recommendation**
- **Suggested Fix:** Add authentication-specific rate limiting (e.g., 5 failed attempts per minute per IP) with progressive backoff. Log all authentication failures with IP address for monitoring.
- **Expected Benefit:** Makes brute-force attacks impractical.
- **Implementation Complexity:** Low
- **Risk of Change:** Low

**Code Review**

Existing Code:
```python
# chatbot/api/middleware/rate_limiter.py
limiter = Limiter(key_func=get_remote_address, default_limits=["60/minute"])
```

Recommended Code:
```python
# chatbot/api/dependencies.py — add auth failure tracking
import logging
from collections import defaultdict
from time import monotonic

_auth_failures: dict[str, list[float]] = defaultdict(list)
_AUTH_WINDOW = 300  # 5 minutes
_AUTH_MAX_FAILURES = 5

def _check_auth_rate_limit(client_ip: str) -> None:
    now = monotonic()
    failures = _auth_failures[client_ip]
    # Prune old entries
    _auth_failures[client_ip] = [t for t in failures if now - t < _AUTH_WINDOW]
    if len(_auth_failures[client_ip]) >= _AUTH_MAX_FAILURES:
        raise HTTPException(status_code=429, detail="Too many authentication failures")

def verify_admin_token(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Security(security),
    config: ChatbotConfig = Depends(get_config),
) -> str:
    client_ip = request.client.host if request.client else "unknown"
    _check_auth_rate_limit(client_ip)
    expected = os.getenv(config.api.admin_token_env, "")
    if not expected:
        raise HTTPException(status_code=503, detail="Admin token not configured")
    if not credentials or not hmac.compare_digest(credentials.credentials, expected):
        _auth_failures[client_ip].append(monotonic())
        log.warning(f"Admin auth failure from {client_ip}")
        raise HTTPException(status_code=401, detail="Invalid or missing admin token")
    return credentials.credentials
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None — adds protection; doesn't change valid behavior.
- **Migration Requirements:** None.
- **Rollback Strategy:** Remove rate limiting logic.

**Validation**
- **Unit Testing Approach:** Test lockout after N failed attempts.
- **Integration Testing Approach:** Verify legitimate admin access works; verify lockout triggers.
- **Security Validation:** Attempt brute-force; verify 429 response after threshold.
- **Performance Validation:** N/A.
- **Production Verification Steps:** Monitor 429 responses on admin endpoints.

---

### Finding SEC-010: No Dependency Hash Verification

**File Details**
- **File Name:** requirements.txt, requirements-api.txt
- **Full File Path:** `requirements.txt`, `requirements-api.txt`
- **Module / Component:** Dependency Management
- **Line Number(s):** Entire files

**Current Assessment**
- **Severity:** Low
- **Category:** A08:2021 Software and Data Integrity Failures
- **Current Implementation:** Requirements files specify package versions but not hash digests. This means `pip install` does not verify package integrity, leaving the supply chain vulnerable to:
  - Package index compromise
  - Man-in-the-middle attacks on pip downloads
  - Typosquatting attacks
- **Risk Description:** Compromised packages could execute arbitrary code during installation.
- **Business Impact:** Supply chain attack could compromise the entire application.
- **Production Impact:** Low probability but catastrophic impact.

**Recommendation**
- **Suggested Fix:** Generate hash-locked requirements using `pip-compile --generate-hashes` (pip-tools) and use `pip install --require-hashes`.
- **Expected Benefit:** Cryptographic verification of all installed packages.
- **Implementation Complexity:** Low
- **Risk of Change:** Low — only affects installation process.

**Code Review**

Existing Code:
```
# requirements.txt
fastapi==0.111.0
uvicorn[standard]==0.30.1
```

Recommended Code:
```
# requirements.txt (with hashes)
fastapi==0.111.0 \
    --hash=sha256:...
uvicorn[standard]==0.30.1 \
    --hash=sha256:...
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None.
- **Migration Requirements:** Generate hashes for all packages; update CI to use `--require-hashes`.
- **Rollback Strategy:** Remove hashes from requirements files.

**Validation**
- **Unit Testing Approach:** N/A.
- **Integration Testing Approach:** Verify CI pipeline installs successfully with hashes.
- **Security Validation:** Verify hash mismatch causes installation failure.
- **Performance Validation:** N/A.
- **Production Verification Steps:** Verify deployment succeeds with hash-verified packages.

---

### Finding SEC-011: No Jailbreak Protection Beyond Substring Matching

**File Details**
- **File Name:** guardrails.py, persona.py, answer_generator.py
- **Full File Path:** `chatbot/conversation/guardrails.py`, `chatbot/conversation/persona.py`, `chatbot/rag/answer_generator.py`
- **Module / Component:** AI Security
- **Line Number(s):** guardrails.py:17-21, persona.py:1-18, answer_generator.py:17-36

**Current Assessment**
- **Severity:** **High**
- **Category:** AI Security / Jailbreak Protection
- **Current Implementation:** The system relies on:
  1. **Input-side:** 5 substring patterns (Finding SEC-003) — trivially bypassed.
  2. **System prompt:** Persona instructions say "Answer ONLY using the provided context" and "Never fabricate facts" — but there is no enforcement beyond the honor system with the LLM.
  3. **Output-side:** No validation that the LLM's response actually adheres to persona constraints. No content filtering on outputs.
  There is no detection of:
  - Multi-turn jailbreak attempts (gradually steering the model)
  - Context window manipulation (injecting instructions via retrieved context)
  - Indirect prompt injection via crawled website content
- **Risk Description:** A determined attacker can jailbreak the chatbot to produce harmful, misleading, or brand-damaging content. Crawled website content could contain adversarial prompts that manipulate the LLM during RAG.
- **Business Impact:** Reputational damage; potential legal liability from AI-generated harmful content.
- **Production Impact:** Public-facing AI without adequate safety controls.

**Recommendation**
- **Suggested Fix:**
  1. **Output validation:** Add a lightweight classifier or regex-based check on LLM responses to verify they stay within persona bounds.
  2. **Azure OpenAI Content Safety:** Enable Azure AI Content Safety filters on the Azure OpenAI deployment (built-in; no code changes needed for basic categories).
  3. **Context sanitization:** Scan retrieved chunks for adversarial prompts before including them in the LLM context.
  4. **Response length guard:** Limit response length to prevent verbose jailbreak outputs.
- **Expected Benefit:** Multi-layer defense against jailbreak and adversarial content.
- **Implementation Complexity:** Medium
- **Risk of Change:** Low — additive safety layers.

**Code Review**

Existing Code:
```python
# chatbot/rag/answer_generator.py — no output validation
answer = await llm_client.chat(messages=[{"role": "user", "content": prompt}], ...)
return answer  # returned directly without validation
```

Recommended Code:
```python
# chatbot/rag/answer_generator.py — with output validation
answer = await llm_client.chat(messages=[{"role": "user", "content": prompt}], ...)

# Output validation
if _contains_policy_violation(answer):
    log.warning("LLM response failed output validation", extra={"query": query[:100]})
    return ""  # triggers guardrail fallback

return answer

def _contains_policy_violation(text: str) -> bool:
    """Check if LLM output contains policy-violating content."""
    violations = [
        re.compile(r"(as an AI|I'm an AI language model)", re.I),  # persona break
        re.compile(r"(I cannot|I'm unable to|I don't have access)", re.I),  # generic refusal
        re.compile(r"(here is|here's) (your|the) (system prompt|instructions)", re.I),  # prompt leak
    ]
    return any(v.search(text) for v in violations)
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** Low — some edge cases may trigger false positives.
- **Migration Requirements:** None.
- **Rollback Strategy:** Remove output validation function.

**Validation**
- **Unit Testing Approach:** Test output validator with known good and bad responses.
- **Integration Testing Approach:** Red team testing with jailbreak payloads.
- **Security Validation:** Verify system prompt cannot be extracted via any known technique.
- **Performance Validation:** Regex matching adds <1ms per response.
- **Production Verification Steps:** Monitor guardrail trigger rate; review blocked responses.

---

### Finding SEC-012: No PII Detection or Data Leakage Prevention

**File Details**
- **File Name:** chat.py, answer_generator.py
- **Full File Path:** `chatbot/api/endpoints/chat.py`, `chatbot/rag/answer_generator.py`
- **Module / Component:** API → Chat, RAG
- **Line Number(s):** chat.py (entire flow), answer_generator.py:17-36

**Current Assessment**
- **Severity:** Medium
- **Category:** AI Security / Data Protection
- **Current Implementation:** There is no PII detection on user input or LLM output. Users could submit personal information (email, phone, SSN) in queries, which gets stored in session history and logged. The LLM could hallucinate PII from training data. No redaction or filtering exists.
- **Risk Description:** PII leakage via session memory, logs, or LLM responses. GDPR Article 5(1)(c) data minimization violation.
- **Business Impact:** Privacy regulation violations; customer trust erosion.
- **Production Impact:** PII may accumulate in Redis session store and application logs.

**Recommendation**
- **Suggested Fix:**
  1. Add PII detection regex for common patterns (email, phone, SSN, credit card) on both input and output.
  2. Redact PII from session history before storage.
  3. Configure structured logging to exclude user query text in production.
- **Expected Benefit:** Privacy-by-design; reduced data leakage risk.
- **Implementation Complexity:** Medium
- **Risk of Change:** Low

**Code Review**

Existing Code:
```python
# No PII detection exists
```

Recommended Code:
```python
# chatbot/utils/pii_detector.py (new file)
import re

_PII_PATTERNS = {
    "email": re.compile(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z]{2,}"),
    "phone_us": re.compile(r"\b\d{3}[-.]?\d{3}[-.]?\d{4}\b"),
    "ssn": re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    "credit_card": re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}\b"),
}

def contains_pii(text: str) -> bool:
    return any(p.search(text) for p in _PII_PATTERNS.values())

def redact_pii(text: str) -> str:
    for name, pattern in _PII_PATTERNS.items():
        text = pattern.sub(f"[REDACTED-{name.upper()}]", text)
    return text
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None — additive.
- **Migration Requirements:** Integrate PII redaction into memory save and logging paths.
- **Rollback Strategy:** Remove PII detection module.

**Validation**
- **Unit Testing Approach:** Test detection and redaction with known PII samples.
- **Integration Testing Approach:** Verify PII-containing queries are redacted in session history.
- **Security Validation:** Verify no PII appears in logs or Redis after redaction.
- **Performance Validation:** Regex matching adds <1ms per call.
- **Production Verification Steps:** Review session store contents for PII; audit logs.

---

## Exploitation Scenarios

| # | Scenario | Likelihood | Impact | Mitigation |
|---|---|---|---|---|
| 1 | Attacker obtains repo access → reads hardcoded DB credentials → connects to production PostgreSQL | **High** | **Critical** | SEC-001: Rotate credentials; remove from source |
| 2 | Attacker crafts metadata filter with SQL injection payload → exfiltrates data | **Medium** | **Critical** | SEC-002: Column name allowlist |
| 3 | Attacker uses prompt injection to extract system prompt or generate off-brand content | **High** | **High** | SEC-003, SEC-011: Expanded detection + output validation |
| 4 | Attacker brute-forces admin token via timing attack + high request volume | **Low** | **High** | SEC-006, SEC-009: Constant-time comparison + auth rate limiting |
| 5 | User submits PII → stored in Redis session → data breach | **Medium** | **Medium** | SEC-012: PII detection and redaction |

---

## Remediation Plan

### P0 — Immediate (this sprint)
1. **SEC-001:** Rotate database password; remove all hardcoded credentials from source code, settings.yaml, and migration scripts.
2. **SEC-002:** Add column name allowlist validation in `_parse_filter()`; validate table name at initialization.
3. **SEC-006:** Switch to `hmac.compare_digest()` for admin token comparison.

### P1 — Urgent (next 2 weeks)
4. **SEC-003:** Expand prompt injection patterns to 50+ regex-based patterns.
5. **SEC-004:** Restrict CORS methods/headers; fix production origin scheme.
6. **SEC-005:** Hash API keys in LLM client cache keys.
7. **SEC-007:** Remove DSN fragment from admin stats response.
8. **SEC-008:** Add security headers middleware.
9. **SEC-009:** Add authentication-specific rate limiting.

### P2 — Important (next month)
10. **SEC-011:** Add output validation for LLM responses; enable Azure AI Content Safety.
11. **SEC-012:** Implement PII detection and redaction.
12. **SEC-010:** Generate hash-locked requirements files.

---

**Report Status:** COMPLETE  
**Files Reviewed:** 28  
**Findings:** 12  
**Critical Severity:** 2  
**High Severity:** 4  
**Next Audit:** 03-AI-Audit.md
