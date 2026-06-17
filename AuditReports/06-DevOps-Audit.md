# 06 — DevOps Audit Report

**Project:** Techno-AI (Technossus Website V2 API 1.0)  
**Audit Date:** June 8, 2026  
**Auditor Role:** DevOps / Platform Engineering Lead  
**Audit Scope:** CI/CD pipelines, containerization, deployment strategy, monitoring, infrastructure-as-code, environment management, artifact management  
**DevOps Score: 6.8 / 10**

---

## Executive Summary

The DevOps pipeline is one of the stronger aspects of the project. The CI pipeline (`azure-pipelines-ci.yml`) implements a well-structured two-stage approach: **Validate** (parallel lint + test jobs) → **Package** (zip artifact for App Service). The CD pipeline (`azure-pipelines-cd.yml`) deploys via zip-deploy to Azure App Service with a post-deployment health check smoke test. The pipeline caching strategy (pip wheels, ruff cache, `.python_packages`) is thoughtful and reduces build times. The `BUILD_INFO.txt` stamp provides traceability.

However, several gaps reduce production confidence. There is **no staging environment** — code deploys directly to production from `main` and `develop` branches. The CD pipeline has **no rollback automation** — a failed deployment requires manual intervention. There is no infrastructure-as-code (Bicep/Terraform) for Azure resources, no secret scanning in CI, and no SAST/DAST tooling. The Docker configuration is used only for local development; production deploys via zip to App Service. The monitoring stack (Prometheus/Grafana) exists in docker-compose but has no documented alerting rules.

---

## Production Readiness Score

| Category | Score (/10) | Evidence | Rationale |
|---|---|---|---|
| CI Pipeline Quality | 8 | Parallel lint + test; caching; coverage; torch version pinning | Well-structured; missing SAST/secret scanning |
| CD Pipeline Quality | 6 | Auto-deploy on CI success; smoke test; app settings management | No staging env; no rollback; no blue-green |
| Containerization | 6 | Slim base; health check; docker-compose for local dev | Not used in prod; multi-stage build missing |
| Environment Management | 5 | .env file; some env vars in compose; app settings in CD | No staging; prod/dev not clearly separated |
| Monitoring & Alerting | 5 | Prometheus + Grafana in compose; basic metrics | No alerting rules; no dashboards committed |
| Infrastructure-as-Code | 2 | None — Azure resources managed manually | No Bicep/Terraform; manual resource provisioning |
| Secret Management | 4 | .env.example; app settings in pipeline | Hardcoded secrets in code (see Security Audit) |
| Artifact Management | 7 | Zip artifact with BUILD_INFO.txt; pipeline caching | Good traceability; artifact size optimization |
| **Overall** | **6.8** | | Strong CI; significant CD and IaC gaps |

---

## Files Reviewed

| # | File Path | DevOps Domain |
|---|---|---|
| 1 | `azure-pipelines-ci.yml` | CI Pipeline |
| 2 | `azure-pipelines-cd.yml` | CD Pipeline |
| 3 | `docker/Dockerfile.chatbot` | Container Build |
| 4 | `docker/nginx.conf` | Reverse Proxy |
| 5 | `docker/prometheus.yml` | Monitoring Config |
| 6 | `docker-compose.yml` | Local Development |
| 7 | `docker-compose.prod.yml` | Production Compose |
| 8 | `startup.sh` | App Service Startup |
| 9 | `requirements.txt` | Full Dependencies |
| 10 | `requirements-api.txt` | API Dependencies |
| 11 | `requirements-dev.txt` | Dev Dependencies |
| 12 | `pyproject.toml` | Project Config |
| 13 | `.env.example` | Environment Template |

---

## DevOps Findings

---

### Finding DEVOPS-001: No Staging Environment — Direct Deploy to Production

**File Details**
- **File Name:** azure-pipelines-cd.yml
- **Full File Path:** `azure-pipelines-cd.yml`
- **Module / Component:** CD Pipeline
- **Line Number(s):** 19-22 (trigger branches), 50-55 (deployment environment)

**Current Assessment**
- **Severity:** **High**
- **Category:** Deployment Safety / Environment Management
- **Current Implementation:** The CD pipeline triggers automatically when CI succeeds on `main` or `develop` and deploys directly to the production App Service (`technossus-website-bot-api`). There is:
  - No staging environment for pre-production validation
  - No deployment slot (Azure App Service deployment slots enable zero-downtime swaps)
  - No integration test stage between CI and production deploy
  - Both `main` and `develop` branches deploy to the same production environment
  - The environment `APIV3-Production` has no approval gates configured (in the pipeline)
- **Risk Description:** Untested code reaches production immediately after merge. Bugs discovered post-deployment require a new commit + full pipeline cycle to fix. `develop` branch changes go directly to production.
- **Business Impact:** Production outages from untested changes; no safe validation step.
- **Production Impact:** Any merge to main/develop immediately affects live users.

**Recommendation**
- **Suggested Fix:**
  1. Create a staging App Service or use Azure App Service deployment slots.
  2. Add a staging deployment stage before production with automated integration tests.
  3. Deploy `develop` to staging only; `main` to production.
  4. Add manual approval gate before production deployment.
- **Expected Benefit:** Pre-production validation; safe rollback via slot swap.
- **Implementation Complexity:** Medium
- **Risk of Change:** Low

**Code Review**

Existing Code:
```yaml
# azure-pipelines-cd.yml — single production deployment
resources:
  pipelines:
    - pipeline: ci
      source: "Technossus-WebsiteV2-API1.0 - CI"
      trigger:
        branches:
          include:
            - main
            - develop  # develop also deploys to production!

stages:
  - stage: Deploy
    jobs:
      - deployment: deploy_app
        environment: APIV3-Production  # No staging stage
```

Recommended Code:
```yaml
stages:
  - stage: DeployStaging
    displayName: "Deploy to Staging"
    jobs:
      - deployment: deploy_staging
        environment: APIV3-Staging
        strategy:
          runOnce:
            deploy:
              steps:
                - task: AzureWebApp@1
                  inputs:
                    appName: "$(appName)"
                    deployToSlotOrASE: true
                    slotName: "staging"
                    # ... same deploy config ...

      - job: integration_tests
        dependsOn: deploy_staging
        steps:
          - script: |
              pytest tests/integration/ --base-url https://$(appName)-staging.azurewebsites.net

  - stage: DeployProduction
    displayName: "Deploy to Production"
    dependsOn: DeployStaging
    condition: and(succeeded(), eq(variables['Build.SourceBranch'], 'refs/heads/main'))
    jobs:
      - deployment: deploy_prod
        environment: APIV3-Production  # Manual approval gate configured in Azure DevOps
        strategy:
          runOnce:
            deploy:
              steps:
                - task: AzureAppServiceManage@0
                  inputs:
                    action: "Swap Slots"
                    sourceSlot: "staging"
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None — additive pipeline stage.
- **Migration Requirements:** Create staging App Service slot; configure environment approval gates.
- **Rollback Strategy:** Swap slots back to previous version.

**Validation**
- **Unit Testing Approach:** Pipeline YAML validation.
- **Integration Testing Approach:** End-to-end deployment to staging; verify smoke tests pass.
- **Security Validation:** Staging has same security config as production.
- **Performance Validation:** N/A.
- **Production Verification Steps:** Verify slot swap is atomic and zero-downtime.

---

### Finding DEVOPS-002: No Automated Rollback Mechanism

**File Details**
- **File Name:** azure-pipelines-cd.yml
- **Full File Path:** `azure-pipelines-cd.yml`
- **Module / Component:** CD Pipeline
- **Line Number(s):** 100-125 (deploy + smoke test)

**Current Assessment**
- **Severity:** High
- **Category:** Deployment Safety / Recovery
- **Current Implementation:** The CD pipeline deploys via `zipDeploy` and then runs a health check smoke test. If the smoke test fails:
  - The pipeline reports failure
  - No rollback is attempted
  - The broken deployment remains live
  - Manual intervention is required to redeploy the previous version
  
  The `runOnce` strategy has no `on: failure: rollBack:` configured.
- **Risk Description:** Failed deployments leave broken code in production. Recovery time depends on engineer availability to manually trigger a previous build.
- **Business Impact:** Extended outage duration; requires manual intervention.
- **Production Impact:** Broken deployment stays live until manually fixed.

**Recommendation**
- **Suggested Fix:**
  1. Use deployment slots with swap — failed smoke test → no swap → staging has bad code but production is unaffected.
  2. Alternatively, add a rollback task that redeploys the previous artifact on smoke test failure.
- **Expected Benefit:** Automatic recovery from failed deployments.
- **Implementation Complexity:** Medium (slots) to Low (rollback task).
- **Risk of Change:** Low

**Code Review**

Existing Code:
```yaml
# No rollback handling
- task: AzureCLI@2
  displayName: "Smoke test /health"
  inputs:
    inlineScript: |
      # ... health check ...
      echo "Health check failed against $URL"; exit 1
      # Pipeline fails, but broken deploy remains live
```

Recommended Code:
```yaml
- task: AzureCLI@2
  displayName: "Smoke test /health"
  inputs:
    inlineScript: |
      # ... health check ...
      echo "Health check failed — initiating rollback"
      exit 1

- task: AzureAppServiceManage@0
  displayName: "Rollback on failure"
  condition: failed()
  inputs:
    azureSubscription: "$(azureServiceConnection)"
    action: "Swap Slots"
    WebAppName: "$(appName)"
    ResourceGroupName: "$(resourceGroup)"
    SourceSlot: "staging"
    # Swaps back to previous production version
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None.
- **Migration Requirements:** Requires deployment slot setup (DEVOPS-001).
- **Rollback Strategy:** This IS the rollback strategy.

**Validation**
- **Unit Testing Approach:** Simulate failed smoke test; verify rollback triggers.
- **Integration Testing Approach:** Deploy intentionally broken version; verify auto-rollback.
- **Security Validation:** N/A.
- **Performance Validation:** Slot swap takes <5 seconds.
- **Production Verification Steps:** Monitor deployment success/failure rate.

---

### Finding DEVOPS-003: No Infrastructure-as-Code (IaC)

**File Details**
- **File Name:** N/A — no IaC files exist
- **Full File Path:** N/A
- **Module / Component:** Infrastructure
- **Line Number(s):** N/A

**Current Assessment**
- **Severity:** High
- **Category:** Infrastructure Management / Reproducibility
- **Current Implementation:** Azure resources are managed manually through the Azure Portal or CLI. There are no Bicep, Terraform, or ARM template files in the repository for:
  - App Service Plan + App Service
  - Azure PostgreSQL Flexible Server (+ pgvector extension)
  - Azure Cache for Redis (if used in production)
  - Azure Key Vault (not currently used)
  - Networking / VNET configuration
  - Monitoring / Application Insights
  
  The only infrastructure references are in the CD pipeline (`appName`, `resourceGroup`) and docker-compose files (local only).
- **Risk Description:** Infrastructure cannot be reproducibly created; disaster recovery requires manual recreation; no version control for infrastructure changes; environment drift.
- **Business Impact:** Extended recovery time; inability to replicate production for testing; audit compliance gaps.
- **Production Impact:** Manual infrastructure management; no disaster recovery automation.

**Recommendation**
- **Suggested Fix:** Create Bicep templates for all Azure resources. Store in an `infra/` directory. Add infrastructure deployment to the CD pipeline.
- **Expected Benefit:** Reproducible infrastructure; disaster recovery; environment parity.
- **Implementation Complexity:** Medium
- **Risk of Change:** Low — additive.

**Code Review**

Existing Code:
```
# No IaC files exist in the repository
```

Recommended Code:
```bicep
// infra/main.bicep
param location string = resourceGroup().location
param appName string = 'technossus-website-bot-api'
param postgresAdminPassword string

resource appServicePlan 'Microsoft.Web/serverfarms@2022-09-01' = {
  name: '${appName}-plan'
  location: location
  kind: 'linux'
  sku: { name: 'B2', tier: 'Basic' }
  properties: { reserved: true }
}

resource webApp 'Microsoft.Web/sites@2022-09-01' = {
  name: appName
  location: location
  properties: {
    serverFarmId: appServicePlan.id
    siteConfig: {
      linuxFxVersion: 'PYTHON|3.11'
      alwaysOn: true
    }
  }
}

resource postgres 'Microsoft.DBforPostgreSQL/flexibleServers@2023-03-01-preview' = {
  name: '${appName}-pg'
  location: location
  sku: { name: 'Standard_B1ms', tier: 'Burstable' }
  properties: {
    version: '16'
    administratorLogin: 'postgreadmin'
    administratorLoginPassword: postgresAdminPassword
    storage: { storageSizeGB: 32 }
  }
}
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None — declarative; validates existing state.
- **Migration Requirements:** Import existing resources into Bicep state.
- **Rollback Strategy:** Bicep is declarative; previous state can be reapplied.

**Validation**
- **Unit Testing Approach:** `az bicep build` validation.
- **Integration Testing Approach:** Deploy to test resource group; verify resources created.
- **Security Validation:** Secrets managed via parameters/Key Vault, not hardcoded.
- **Performance Validation:** N/A.
- **Production Verification Steps:** `az deployment group what-if` to preview changes.

---

### Finding DEVOPS-004: No Secret Scanning or SAST in CI Pipeline

**File Details**
- **File Name:** azure-pipelines-ci.yml
- **Full File Path:** `azure-pipelines-ci.yml`
- **Module / Component:** CI Pipeline
- **Line Number(s):** 38-97 (Validate stage)

**Current Assessment**
- **Severity:** High
- **Category:** Security / CI Pipeline
- **Current Implementation:** The CI pipeline runs:
  - `ruff check` — linting only, not security scanning
  - `pytest` — functional tests with coverage
  
  There is no:
  - Secret scanning (detect committed API keys, passwords, DSNs)
  - SAST (Static Application Security Testing) — e.g., Bandit for Python
  - Dependency vulnerability scanning (pip-audit, safety)
  - License compliance checking
  
  Given that the Security Audit found hardcoded credentials in multiple files, a secret scanner would have caught these before merge.
- **Risk Description:** Secrets committed to the repository go undetected; vulnerable dependencies not flagged.
- **Business Impact:** Credential leakage; regulatory compliance failures; vulnerability exposure.
- **Production Impact:** Known vulnerabilities deployed to production.

**Recommendation**
- **Suggested Fix:** Add security scanning jobs to the CI pipeline:
  1. `gitleaks` or `trufflehog` for secret detection
  2. `bandit` for Python SAST
  3. `pip-audit` for dependency vulnerability scanning
- **Expected Benefit:** Automated detection of secrets and vulnerabilities before merge.
- **Implementation Complexity:** Low
- **Risk of Change:** Low — additive CI jobs.

**Code Review**

Existing Code:
```yaml
# Validate stage — only lint and test
- job: lint
  steps:
    - script: ruff check chatbot crawler
- job: test
  steps:
    - script: pytest ...
```

Recommended Code:
```yaml
# Additional security jobs in Validate stage
- job: security_scan
  displayName: "Security Scanning"
  steps:
    - checkout: self
      fetchDepth: 0  # Full history for secret scanning

    - task: UsePythonVersion@0
      inputs:
        versionSpec: "$(pythonVersion)"

    - script: |
        pip install bandit pip-audit
        # SAST scan
        bandit -r chatbot crawler -f json -o bandit-report.json || true
        # Dependency vulnerability scan
        pip-audit -r requirements.txt --format json -o pip-audit-report.json || true
      displayName: "Run Bandit + pip-audit"

    - script: |
        curl -sSfL https://github.com/gitleaks/gitleaks/releases/latest/download/gitleaks_linux_x64 -o gitleaks
        chmod +x gitleaks
        ./gitleaks detect --source . --report-path gitleaks-report.json
      displayName: "Secret scanning (gitleaks)"

    - task: PublishPipelineArtifact@1
      inputs:
        targetPath: "$(Build.SourcesDirectory)/*-report.json"
        artifact: security-reports
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None — additive CI job.
- **Migration Requirements:** None.
- **Rollback Strategy:** Remove security scanning job.

**Validation**
- **Unit Testing Approach:** Test with intentionally planted test secrets.
- **Integration Testing Approach:** Run full CI pipeline; verify reports generated.
- **Security Validation:** This IS the security validation.
- **Performance Validation:** Adds ~30-60s to CI pipeline.
- **Production Verification Steps:** Review security scan reports; fix any findings.

---

### Finding DEVOPS-005: Docker Image Not Optimized (No Multi-Stage Build)

**File Details**
- **File Name:** Dockerfile.chatbot
- **Full File Path:** `docker/Dockerfile.chatbot`
- **Module / Component:** Container Build
- **Line Number(s):** 1-25

**Current Assessment**
- **Severity:** Medium
- **Category:** Container Optimization
- **Current Implementation:** The Dockerfile uses a single-stage build:
  - `python:3.11-slim` base (~150MB)
  - Installs `build-essential` + `curl` but doesn't remove `build-essential` after pip install (~300MB wasted)
  - `pip install --no-cache-dir` (good — no pip cache)
  - No `.dockerignore` file (may include unnecessary files like `.git/`, `data/`, docs)
  - No non-root user (runs as root)
  - `requirements.txt` includes `torch` (~2GB) — Docker image is likely 3-4GB
  - No multi-stage build to separate build dependencies from runtime
- **Risk Description:** Oversized Docker image increases build time, registry storage, and pull time. Running as root is a container security risk.
- **Business Impact:** Slower deployments; higher container registry costs.
- **Production Impact:** Docker image is for local development only; App Service uses zip deploy.

**Recommendation**
- **Suggested Fix:** Use multi-stage build; remove build tools from final image; add non-root user; create `.dockerignore`.
- **Expected Benefit:** ~60-70% smaller image; improved container security.
- **Implementation Complexity:** Low
- **Risk of Change:** Low

**Code Review**

Existing Code:
```dockerfile
FROM python:3.11-slim
WORKDIR /app
RUN apt-get update && apt-get install -y \
    build-essential curl \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# ... runs as root
```

Recommended Code:
```dockerfile
# Stage 1: Build
FROM python:3.11-slim AS builder
WORKDIR /build
RUN apt-get update && apt-get install -y build-essential && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

# Stage 2: Runtime
FROM python:3.11-slim
WORKDIR /app

RUN apt-get update && apt-get install -y curl && rm -rf /var/lib/apt/lists/*
COPY --from=builder /install /usr/local

# Non-root user
RUN adduser --disabled-password --no-create-home appuser
USER appuser

COPY chatbot/ ./chatbot/
COPY config/ ./config/
RUN mkdir -p data/vectorstore data/crawled

ENV PYTHONPATH=/app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD curl -f http://localhost:8000/api/v1/health || exit 1
CMD ["uvicorn", "chatbot.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None — same runtime behavior.
- **Migration Requirements:** Create `.dockerignore` file.
- **Rollback Strategy:** Revert to single-stage Dockerfile.

**Validation**
- **Unit Testing Approach:** Build image; verify app starts.
- **Integration Testing Approach:** Run full docker-compose stack with new image.
- **Security Validation:** Verify process runs as non-root.
- **Performance Validation:** Compare image sizes.
- **Production Verification Steps:** N/A — Docker not used in production deployment path.

---

### Finding DEVOPS-006: No Alerting Rules Configured

**File Details**
- **File Name:** prometheus.yml
- **Full File Path:** `docker/prometheus.yml`
- **Module / Component:** Monitoring
- **Line Number(s):** 1-14

**Current Assessment**
- **Severity:** Medium
- **Category:** Monitoring / Incident Response
- **Current Implementation:** Prometheus scrapes metrics from the chatbot and Redis but:
  - No alerting rules are defined (no `rules` configuration)
  - No Alertmanager is configured
  - No notification channels (Slack, email, PagerDuty)
  - No Grafana dashboards are committed (dashboard provisioning directory exists but may be empty)
  - The Redis scrape target (`redis:6379`) doesn't expose Prometheus metrics natively — a Redis exporter is needed
  
  The monitoring stack captures data but never acts on it. Issues are only discovered by user complaints.
- **Risk Description:** No automated alerting means incidents go undetected until users report them.
- **Business Impact:** Extended MTTR (Mean Time to Resolution); user-reported incidents.
- **Production Impact:** Silent failures; no proactive incident response.

**Recommendation**
- **Suggested Fix:** Add alerting rules for key metrics; configure Alertmanager with notification channels.
- **Expected Benefit:** Proactive incident detection; reduced MTTR.
- **Implementation Complexity:** Medium
- **Risk of Change:** Low

**Code Review**

Existing Code:
```yaml
# docker/prometheus.yml — no alerting rules
scrape_configs:
  - job_name: "technoai-chatbot"
    static_configs:
      - targets: ["chatbot:8000"]
```

Recommended Code:
```yaml
# docker/prometheus.yml — with alerting
global:
  scrape_interval: 15s
  evaluation_interval: 15s

rule_files:
  - "/etc/prometheus/alert_rules.yml"

alerting:
  alertmanagers:
    - static_configs:
        - targets: ["alertmanager:9093"]

# docker/alert_rules.yml
groups:
  - name: technoai
    rules:
      - alert: HighLatency
        expr: histogram_quantile(0.95, rate(chatbot_latency_seconds_bucket[5m])) > 3
        for: 5m
        labels: { severity: warning }
        annotations: { summary: "P95 latency exceeds 3s" }

      - alert: HighErrorRate
        expr: rate(chatbot_requests_total{status="error"}[5m]) / rate(chatbot_requests_total[5m]) > 0.05
        for: 5m
        labels: { severity: critical }
        annotations: { summary: "Error rate exceeds 5%" }

      - alert: ServiceDown
        expr: up{job="technoai-chatbot"} == 0
        for: 1m
        labels: { severity: critical }
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None — additive monitoring configuration.
- **Migration Requirements:** Deploy Alertmanager; configure notification channels.
- **Rollback Strategy:** Remove alerting configuration.

**Validation**
- **Unit Testing Approach:** Test alert rule syntax with `promtool check rules`.
- **Integration Testing Approach:** Trigger alert conditions; verify notifications.
- **Security Validation:** Ensure alert notifications don't leak sensitive data.
- **Performance Validation:** N/A.
- **Production Verification Steps:** Verify alerts fire correctly; test notification delivery.

---

### Finding DEVOPS-007: Grafana Admin Password Hardcoded in Compose

**File Details**
- **File Name:** docker-compose.yml
- **Full File Path:** `docker-compose.yml`
- **Module / Component:** Monitoring Stack
- **Line Number(s):** 92-93

**Current Assessment**
- **Severity:** Medium
- **Category:** Security / Secret Management
- **Current Implementation:** The Grafana configuration in docker-compose has:
  ```yaml
  GF_SECURITY_ADMIN_PASSWORD=admin
  GF_AUTH_ANONYMOUS_ENABLED=true
  ```
  The admin password is `admin` and anonymous access is enabled. While this is acceptable for local development, these settings could be accidentally used in production.
- **Risk Description:** If docker-compose is used in any near-production environment, Grafana is openly accessible with default credentials.
- **Business Impact:** Unauthorized access to monitoring data.
- **Production Impact:** Low if docker-compose is only for local dev; higher if used in staging.

**Recommendation**
- **Suggested Fix:** Use environment variables for Grafana credentials; disable anonymous access in non-dev environments.
- **Expected Benefit:** Secure monitoring access.
- **Implementation Complexity:** Low
- **Risk of Change:** Low

**Code Review**

Existing Code:
```yaml
environment:
  - GF_SECURITY_ADMIN_PASSWORD=admin
  - GF_AUTH_ANONYMOUS_ENABLED=true
```

Recommended Code:
```yaml
environment:
  - GF_SECURITY_ADMIN_PASSWORD=${GRAFANA_ADMIN_PASSWORD:-admin}
  - GF_AUTH_ANONYMOUS_ENABLED=${GRAFANA_ANON_ENABLED:-false}
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None — defaults maintain current behavior.
- **Migration Requirements:** Set env vars for non-dev environments.
- **Rollback Strategy:** Revert to hardcoded values.

**Validation**
- **Unit Testing Approach:** N/A.
- **Integration Testing Approach:** Verify Grafana requires authentication.
- **Security Validation:** Verify no default credentials in non-dev environments.
- **Performance Validation:** N/A.
- **Production Verification Steps:** N/A — Grafana is local-dev only.

---

### Finding DEVOPS-008: CI Test Coverage Not Enforced

**File Details**
- **File Name:** azure-pipelines-ci.yml
- **Full File Path:** `azure-pipelines-ci.yml`
- **Module / Component:** CI Pipeline
- **Line Number(s):** 110-115

**Current Assessment**
- **Severity:** Medium
- **Category:** Quality Gates
- **Current Implementation:** The CI pipeline generates code coverage reports (`--cov=chatbot --cov=crawler --cov-report=xml`) and publishes them via `PublishCodeCoverageResults@2`. However:
  - No minimum coverage threshold is enforced
  - Coverage can decrease without failing the build
  - No coverage diff on PRs (no tool like codecov or coveralls)
  - The test suite appears lightweight (5 test files in `chatbot/tests/`)
- **Risk Description:** Coverage can silently decrease; new code may be untested.
- **Business Impact:** Gradual decrease in code quality; untested code paths.
- **Production Impact:** Bugs in untested code reach production.

**Recommendation**
- **Suggested Fix:** Add `--cov-fail-under=70` (or appropriate threshold) to pytest. Consider adding a PR coverage comment via a coverage tool.
- **Expected Benefit:** Coverage cannot regress below threshold.
- **Implementation Complexity:** Low
- **Risk of Change:** Low

**Code Review**

Existing Code:
```yaml
- script: |
    pytest \
      --junitxml=TestResults/junit.xml \
      --cov=chatbot --cov=crawler \
      --cov-report=xml:TestResults/coverage.xml
```

Recommended Code:
```yaml
- script: |
    pytest \
      --junitxml=TestResults/junit.xml \
      --cov=chatbot --cov=crawler \
      --cov-report=xml:TestResults/coverage.xml \
      --cov-report=html:TestResults/htmlcov \
      --cov-fail-under=70
  displayName: "Run pytest (min coverage 70%)"
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** Builds may fail if current coverage is <70%.
- **Migration Requirements:** Verify current coverage level; set threshold accordingly.
- **Rollback Strategy:** Remove `--cov-fail-under` parameter.

**Validation**
- **Unit Testing Approach:** Verify coverage threshold enforcement.
- **Integration Testing Approach:** Submit PR with low coverage; verify build fails.
- **Security Validation:** N/A.
- **Performance Validation:** N/A.
- **Production Verification Steps:** Monitor coverage trends over time.

---

### Finding DEVOPS-009: develop Branch Deploys to Production

**File Details**
- **File Name:** azure-pipelines-cd.yml
- **Full File Path:** `azure-pipelines-cd.yml`
- **Module / Component:** CD Pipeline
- **Line Number(s):** 19-22

**Current Assessment**
- **Severity:** High
- **Category:** Deployment Safety / Branch Strategy
- **Current Implementation:** The CD pipeline triggers on both `main` and `develop` branches, deploying both to the same production App Service. The `develop` branch is typically used for integration of in-progress features. Deploying `develop` directly to production bypasses the standard gitflow release process.
- **Risk Description:** Unfinished features or experimental code on `develop` goes directly to production.
- **Business Impact:** Users may encounter incomplete features or unstable code.
- **Production Impact:** Higher risk of production incidents from unfinished work.

**Recommendation**
- **Suggested Fix:** Only deploy `main` to production. Deploy `develop` to a staging environment.
- **Expected Benefit:** Only release-ready code reaches production.
- **Implementation Complexity:** Low
- **Risk of Change:** Low

**Code Review**

Existing Code:
```yaml
resources:
  pipelines:
    - pipeline: ci
      trigger:
        branches:
          include:
            - main
            - develop  # Also deploys to production!
```

Recommended Code:
```yaml
resources:
  pipelines:
    - pipeline: ci
      trigger:
        branches:
          include:
            - main  # Only main triggers production deploy
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** `develop` merges no longer auto-deploy.
- **Migration Requirements:** Create staging deployment for `develop`.
- **Rollback Strategy:** Re-add `develop` to trigger list.

**Validation**
- **Unit Testing Approach:** N/A.
- **Integration Testing Approach:** Verify develop push doesn't trigger production deploy.
- **Security Validation:** N/A.
- **Performance Validation:** N/A.
- **Production Verification Steps:** Verify only main branch deploys reach production.

---

### Finding DEVOPS-010: No .dockerignore File

**File Details**
- **File Name:** N/A — does not exist
- **Full File Path:** N/A
- **Module / Component:** Container Build
- **Line Number(s):** N/A

**Current Assessment**
- **Severity:** Low
- **Category:** Container Optimization / Security
- **Current Implementation:** No `.dockerignore` file exists. The Docker build context includes all files in the repository, including:
  - `.git/` directory (potentially large)
  - `data/crawled/` (crawled data files)
  - `AuditReports/` (audit reports)
  - `.env` file (if present — contains secrets!)
  - `docs/` directory
  - `__pycache__/` directories
  - Test files
  
  Without `.dockerignore`, secrets in `.env` may be embedded in Docker image layers.
- **Risk Description:** Secrets in Docker image layers; unnecessarily large build context.
- **Business Impact:** Potential secret exposure if Docker images are shared.
- **Production Impact:** Low — Docker used only for local development.

**Recommendation**
- **Suggested Fix:** Create a `.dockerignore` file.
- **Expected Benefit:** Faster Docker builds; no secrets in image layers.
- **Implementation Complexity:** Low
- **Risk of Change:** Low

**Code Review**

Recommended Code:
```
# .dockerignore
.git
.gitignore
.env
.env.*
*.md
docs/
AuditReports/
data/crawled/
data/vectorstore/
__pycache__
*.pyc
*.pyo
.pytest_cache
.ruff_cache
.mypy_cache
docker-compose*.yml
azure-pipelines*.yml
scripts/
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None.
- **Migration Requirements:** None.
- **Rollback Strategy:** Delete `.dockerignore`.

**Validation**
- **Unit Testing Approach:** Build Docker image; verify excluded files are absent.
- **Integration Testing Approach:** Run docker-compose; verify app functions correctly.
- **Security Validation:** Verify `.env` is excluded from build context.
- **Performance Validation:** Compare build context size before/after.
- **Production Verification Steps:** N/A.

---

## CI/CD Pipeline Flow

```
  ┌─────────────────────────────────────────────────────────────┐
  │                    CI Pipeline (azure-pipelines-ci.yml)      │
  │                                                             │
  │  PR / Push → ┌──────────┐    ┌───────────┐                 │
  │    main      │ Ruff     │    │ Pytest    │  ← Parallel     │
  │    develop   │ Lint     │    │ + Coverage│                  │
  │              └──────────┘    └───────────┘                  │
  │                    ↓                                        │
  │              ┌──────────────────────────┐                   │
  │              │ Package (zip artifact)    │ ← main/develop   │
  │              │ + BUILD_INFO.txt          │   only           │
  │              └──────────────────────────┘                   │
  └─────────────────────┬───────────────────────────────────────┘
                        │ Triggers on success
  ┌─────────────────────▼───────────────────────────────────────┐
  │                    CD Pipeline (azure-pipelines-cd.yml)      │
  │                                                             │
  │  ┌─────────────┐  ┌──────────────┐  ┌─────────────┐       │
  │  │ Clean stale  │→│ App settings │→│ zipDeploy    │       │
  │  │ settings     │  │ update       │  │ to App Svc   │       │
  │  └─────────────┘  └──────────────┘  └──────┬──────┘       │
  │                                            │               │
  │                                     ┌──────▼──────┐       │
  │                                     │ Smoke test   │       │
  │                                     │ /api/v1/     │       │
  │                                     │ health       │       │
  │                                     └──────────────┘       │
  │                        ⚠ No staging  ⚠ No rollback         │
  └─────────────────────────────────────────────────────────────┘
```

---

## Remediation Plan

### P0 — Immediate (this sprint)
1. **DEVOPS-009:** Remove `develop` from production deploy triggers
2. **DEVOPS-010:** Create `.dockerignore` file
3. **DEVOPS-007:** Parameterize Grafana credentials

### P1 — Urgent (next 2 weeks)
4. **DEVOPS-004:** Add secret scanning + SAST + dependency audit to CI
5. **DEVOPS-008:** Add coverage threshold enforcement
6. **DEVOPS-001:** Create staging deployment slot

### P2 — Important (next month)
7. **DEVOPS-002:** Implement automated rollback with deployment slots
8. **DEVOPS-006:** Configure alerting rules and notification channels
9. **DEVOPS-005:** Optimize Docker image with multi-stage build

### P3 — Strategic (next quarter)
10. **DEVOPS-003:** Create Bicep templates for all Azure infrastructure

---

**Report Status:** COMPLETE  
**Files Reviewed:** 13  
**Findings:** 10  
**High Severity:** 4  
**Next Audit:** 07-Reliability-Audit.md
