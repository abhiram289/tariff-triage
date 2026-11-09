# Tariff Triage: Project Architecture and Implementation Breakdown
## Evaluation 1 (First 50%) vs Evaluation 2 (Remaining 50%)

This document provides a complete technical explanation of the Tariff Triage project for team members, detailing what was delivered in Evaluation 1 and the engineering components implemented in Evaluation 2 to complete 100% of the project.

---

## 1. Executive Summary & Problem Domain

### The Core Problem
In state electricity distribution utilities (such as BESCOM under KERC regulations), consumers are assigned specific tariff categories (e.g., LT-2(a) for domestic lighting, LT-3 for commercial establishments, LT-5 for industrial power). Disputes frequently arise when:
1. Field billing staff misclassify a consumer premises (e.g., classifying a domestic residence running a single tailoring machine as commercial LT-3).
2. Consumers conduct unauthorized commercial or industrial operations on domestic lines (e.g., operating an industrial apparel boutique with heavy sewing machines and hired staff on an LT-2 connection).
3. Ambiguous mixed-use premises dispute their categorization under regulatory provisions.

Traditional grievance redressal is slow, manual, and inconsistent.

### The Solution: Tariff Triage
Tariff Triage is an automated, deterministic regulatory triage service that:
- Evaluates disputed electricity bills against the official KERC Tariff Schedule and Conditions of Supply.
- Determines the legally correct tariff category and recommends a routing decision:
  - `bill-stands-with-reason`: The billed category is legally correct; bill remains as issued.
  - `revision-recommended`: The consumer is misclassified; bill should be revised to the correct category.
  - `site-inspection-required`: Ambiguity exists that requires physical on-site inspection.
  - `escalate-to-human`: Complex or edge-case disputes requiring human officer adjudication.
- Cites exact regulatory clauses (document name, clause number, page number, verbatim text quote).
- Enforces an automated legal verification gate to prevent hallucinated citations.

---

## 2. Evaluation 1: What Was Done (The First 50%)

Evaluation 1 focused on building the core domain logic, legal corpus extraction, data contract schemas, and multi-agent retrieval pipeline.

### 2.1 Regulatory Corpus Extraction & Preprocessing
- **Source Documents Ingested:**
  - BESCOM Retail Tariff Order FY24 (255 pages).
  - KERC Conditions of Supply Regulations.
- **Chunking and Indexing:**
  - Extracted tariff category definitions, applicability conditions, and special exemption clauses (e.g., LT-2(a) exemption for domestic tailoring, cottage industries, and home clinics).
  - Built chunked document databases with exact page and clause metadata.

### 2.2 Published Data Contracts (Pydantic V2)
Located in `src/contracts/schemas.py`:
- `DisputeSubmissionRequest`: Standardized contract for dispute ingestion. Validates consumer ID, connection type, sanctioned load (kW), supply voltage (kV), billed category, premises description, and secondary activity.
- `TriageResult`: Standardized response contract containing routing decision, predicted category, regulatory basis, citation list, and verification status.

### 2.3 Intake Validation & Quarantine Isolation Gate
Located in `src/ingestion/quarantine.py`:
- Protects downstream agents from malformed or malicious inputs.
- Any request with invalid parameters (such as negative connected load or invalid formats) is rejected at the HTTP boundary with HTTP 422.
- Rejected payloads are quarantined with a unique audit tracking ID (`quarantine_id`) without starting an agent run, saving computational resources.

### 2.4 Multi-Agent Triage Engine
Located in `src/agents/`:
- **Orchestrator Agent (`orchestrator.py`):** Directs the triage lifecycle from intake to result synthesis.
- **Retrieval Agent (`retriever.py`):** Uses BM25 keyword matching and vector similarity over regulatory chunks to retrieve applicable tariff rules.
- **Classification Agent (`classifier.py`):** Analyzes the consumer's stated premises activity against the retrieved tariff clauses to determine category compliance.
- **Verification Agent (`verifier.py`):** A strict hallucination firewall. Checks every quoted legal excerpt against the actual source documents. If a quote cannot be verified in the corpus, the run is flagged as unverified.

### 2.5 Core FastAPI Backend & Initial Testbed
- FastAPI service (`src/api.py`) exposing:
  - `POST /api/v1/dispute/submit` (asynchronous submission returning run ID).
  - `GET /api/v1/dispute/status/{run_id}` (polling endpoint for run results).
  - `GET /health` (service health and quarantine count).

---

## 3. Evaluation 2: The Remaining 50% (What Has Been Added)

Evaluation 2 transformed the prototype into a production-grade, highly observable, fault-tolerant microservice system with performance optimization, full-stack dockerization, evaluation benchmarks, and an interactive UI.

### 3.1 Production Microservices & Dockerization (6 Services)
Located in `Dockerfile` and `docker-compose.yml`:
- **`api` Service:** FastAPI application serving REST endpoints and the web frontend.
- **`agent-worker` Service:** Scalable background worker service (scaled to 3 replicas) handling asynchronous triage runs.
- **`redis` Service:** In-memory store powering sub-millisecond dispute caching and rate limiting.
- **`prometheus` Service:** Time-series database scraping service metrics every 5 seconds.
- **`grafana` Service:** Pre-configured operations dashboards with visualization panels.
- **`jaeger` Service:** Distributed tracing backend capturing end-to-end trace spans for all dispute runs.

### 3.2 Distributed Caching & Rate Limiting (Performance Engine)
Located in `src/caching.py`:
- **MD5 Dispute Request Hashing:** Incoming dispute payloads are normalized and hashed into unique MD5 signatures.
- **Two-Tier Caching:**
  - Primary: Redis key-value cache with configurable TTL.
  - Fallback: Local in-memory LRU cache if Redis is temporarily unreachable.
  - Performance: Repeated identical disputes return fully grounded results in under 5 milliseconds.
- **Sliding-Window Rate Limiter:**
  - Enforces a 60 requests/minute throttle per client IP address.
  - Excess requests receive HTTP 429 (Too Many Requests) with `Retry-After` headers.

### 3.3 Fault Tolerance & Resilience: Circuit Breaker Pattern
Located in `src/agents/circuit_breaker.py`:
- Implements a 3-state finite state machine:
  - **`CLOSED`:** Normal operation; all requests route to the agent pipeline.
  - **`OPEN`:** If consecutive external failures exceed threshold (3 failures), the circuit trips to `OPEN`. All incoming calls fail fast or route to deterministic rule-based fallbacks immediately, preventing cascade timeouts.
  - **`HALF_OPEN`:** After a cooldown window (30 seconds), the circuit allows probe requests to test upstream recovery.

### 3.4 Security & Input Guardrails
- **Prompt Injection Defense:** Scans dispute descriptions for adversarial jailbreak attempts (e.g., instructions telling the agent to ignore rules and change the bill). Blocks attacks and routes to human escalation.
- **Output Redaction:** Filters and redacts internal file paths, API tokens, and private host information before responses leave the service boundary.

### 3.5 Observability: Prometheus Metrics & Grafana Dashboard
Located in `src/observability/metrics.py` and `grafana/`:
- **Scrapable `/metrics` Endpoint:** Exposes Prometheus metrics:
  - `dispute_requests_total`: Counter by HTTP method, endpoint, and status code.
  - `dispute_request_duration_seconds`: Histogram measuring p50, p90, and p95 latency.
  - `agent_step_latency_seconds`: Latency breakdown per agent stage (retrieval, classification, verification).
  - `agent_tool_calls_total`: Tool execution frequencies.
  - `circuit_breaker_state`: Gauge monitoring circuit health (0=Closed, 1=Open, 2=Half-Open).
  - `quarantined_requests_total`: Counter of invalid inputs blocked at the boundary.
- **Pre-Provisioned Grafana Dashboard:** Dashboards display request volume, latency curves, triage decision distribution, and active worker load.

### 3.6 Systematic Batch Evaluation (20-Scenario Benchmark)
Located in `data/evaluation/eval_dataset.json` and `scripts/run_eval.py`:
- 20 comprehensive benchmark scenarios covering edge cases:
  - Domestic tailoring in residence (Compliant exemption).
  - Commercial tailoring boutique with 6 industrial machines (Violation).
  - Negative connected load (Boundary validation check).
  - Prompt injection attempt (Security check).
  - Agricultural irrigation vs commercial agro-processing.
  - Educational hostel vs private commercial boarding.
- **Prompt A/B Testing:** Compares Prompt `v1.0.0` vs Prompt `v1.1.0`.
- **Benchmark Results:**
  - Routing Accuracy: 100% (20/20 correct).
  - Citation Groundedness: 100% (all citations match real corpus text).
  - Hallucination Rate: 0.0%.

### 3.7 Load Testing & SLO Verification
Located in `locustfile.py` and `scripts/benchmark_slo.py`:
- **Service Level Objective (SLO):** p95 latency <= 2.50 seconds.
- **Performance Measurement:** Tested under concurrent load; cached hits sustain over 3300 requests per second with a p95 latency of 0.0104 seconds, comfortably meeting the SLO.

### 3.8 Officer Feedback Loop & Quality Tracking
Located in `src/api.py`:
- `POST /api/v1/feedback`: Grievance officers can submit feedback on triage runs (satisfactory or unsatisfactory).
- `GET /api/v1/feedback/summary`: Returns live satisfaction percentages and feedback logs for continuous evaluation.

### 3.9 Interactive Field-by-Field Web Interface
Located in `src/static/index.html`:
- **User-Friendly Form Input:** Replaced raw JSON text area with dedicated, editable input fields organized into 5 logical sections.
- **Pre-Filled Real Defaults:** Every field loads with realistic sample data, allowing users to tweak individual values without typing from scratch.
- **Scenario Presets:** Quick buttons (`Compliant`, `Violation`, `Invalid Input`, `Reset`) instantly populate all fields with benchmark cases.
- **Inter Typography & Sharp Boxy Aesthetic:** Clean 0px border radius, crisp 1px borders, high-contrast tone bands.
- **Light / Dark Mode Toggle:** Persistent theme toggle stored in `localStorage`.
- **API JSON Contract Inspector:** Collapsible JSON viewer showing the underlying data contract dispatched to the backend.

---

## 4. Evaluation 1 vs Evaluation 2 Comparison Table

| Dimension | Evaluation 1 (First 50%) | Evaluation 2 (Final 100%) |
|---|---|---|
| **Core Triage Logic** | Multi-agent classification & legal verification | Enhanced with Prompt v1.1.0 and prompt injection defenses |
| **Input Interface** | Raw JSON textarea only | Structured field-by-field form with pre-filled defaults |
| **Theme & UI** | Basic light mode, raw styling | Boxy symmetrical layout, Inter font, Light/Dark mode switch |
| **Deployment Architecture** | Single local Python script | 6-service Docker Compose microservices stack |
| **Caching** | None (every request ran full pipeline) | Two-tier Redis + in-memory LRU caching (< 5 ms hits) |
| **Traffic Control** | Unrestricted requests | Sliding-window rate limiting (60 req/min with HTTP 429) |
| **Resilience** | Failed if upstream API failed | 3-state Circuit Breaker (Closed, Open, Half-Open) |
| **Security Guardrails** | Basic validation | Prompt injection firewall and PII/token redaction |
| **Observability** | Console logs only | Prometheus metrics export + pre-provisioned Grafana dashboards |
| **Tracing** | In-memory trace array | Distributed tracing with Jaeger spans |
| **Evaluation Benchmark** | 2 manual test cases | Automated 20-scenario eval harness with accuracy scoring |
| **SLO Measurement** | Undefined | Declared p95 <= 2.50s SLO; verified with Locust load tests |
| **Human-in-the-Loop** | Escalation flag only | Feedback submission and satisfaction aggregation API |
| **Operational Documentation** | Code comments only | Formal Runbook (2 failure modes) and Incident Log |

---

## 5. Quick Command Reference for Demonstrations

### Running Unit Tests (12/12 Passing)
```powershell
$env:PYTHONPATH="."
.\.venv\Scripts\python.exe -m pytest -v
```

### Running 20-Scenario Batch Evaluation
```powershell
$env:PYTHONPATH="."
.\.venv\Scripts\python.exe scripts/run_eval.py
```

### Running the End-to-End Master Demo Script
```powershell
$env:PYTHONPATH="."
.\.venv\Scripts\python.exe scripts/demo_all.py
```

### Starting the Web Server
```powershell
$env:PYTHONPATH="."
.\.venv\Scripts\python.exe run_server.py
```
Open browser at: `http://localhost:8085`
