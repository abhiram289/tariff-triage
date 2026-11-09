# Electricity Tariff and Billing Dispute Triage Service
**Course:** UE24AM342AA5: ML System Design & AgentOps  
**Project Component:** Jackfruit (Level 3) | Mini Project 11  
**Department:** Dept of CSE (AI & ML), PES University  

A multi-agent production service that ingests electricity billing disputes, enforces strict schema and cross-field boundary validation, classifies premises activities, grounds recommendations in official KERC state regulatory orders with clause-level citations, and routes cases for utility grievance officers.

---

## 1. Quick Start

### Option A: Launch with Docker Compose (Recommended for Evaluation)
Start the entire 6-service containerized stack with a single command from a clean clone:

```powershell
docker compose up --build
```

To demonstrate horizontal scaling across multi-agent workers (Requirement A7):
```powershell
docker compose up --scale agent-worker=3
```

#### Access Service Endpoints:
* **Dispute Triage Web Client:** [http://localhost:8085](http://localhost:8085)
* **API Documentation (Swagger):** [http://localhost:8085/docs](http://localhost:8085/docs)
* **Prometheus Metrics:** [http://localhost:9090](http://localhost:9090)
* **Grafana Dashboard:** [http://localhost:3000](http://localhost:3000) (User: `admin` | Pass: `admin`)
* **Jaeger Tracing UI:** [http://localhost:16686](http://localhost:16686)

---

### Option B: Run Locally with Python Virtual Environment

```powershell
# 1. Activate virtual environment
.\.venv\Scripts\Activate.ps1

# 2. Launch FastAPI web service on port 8085
$env:PYTHONPATH="."
python run_server.py
```
Open **[http://localhost:8085](http://localhost:8085)** in your browser.

---

## 2. Master Demonstration & Automated Verification

### Run the 10-Item Evaluation Demonstration Script
Demonstrates all 10 requirements from Section 9 of the project specification sequentially:
```powershell
$env:PYTHONPATH="."
python scripts/demo_all.py
```

### Run the Pytest Test Suite
Executes unit tests covering boundary quarantine, Section 4.1 difficult cases, guardrails, and caching:
```powershell
$env:PYTHONPATH="."
pytest tests/
```

### Run the 20-Scenario Batch Evaluation (TruLens Benchmark)
Evaluates prompt versions (`v1.0.0` vs `v1.1.0`) across all 20 real-world scenarios:
```powershell
$env:PYTHONPATH="."
python scripts/run_eval.py
```
*Report generated at:* [`data/evaluation/eval_report.md`](data/evaluation/eval_report.md)

### Run the Locust Load Test & SLO Benchmark (Requirement D6, A7)
Executes concurrency sweeps against the declared p95 SLO ($\le 2.50$ seconds):
```powershell
$env:PYTHONPATH="."
python scripts/benchmark_slo.py
```
*Report generated at:* [`docs/BENCHMARK_SLO.md`](docs/BENCHMARK_SLO.md)

To launch the interactive Locust Web UI:
```powershell
locust -f locustfile.py --host http://localhost:8085
```
Open [http://localhost:8089](http://localhost:8089) to configure concurrent users and spawn rates.

---

## 3. The Difficult Case (Section 4.1 Ground Truth)

The service is tested against Section 4.1 of the KERC regulations:
> *"I have a domestic connection. I run a small tailoring shop from one room of the house. Which tariff category should I be billed under?"*

* **Case A: Compliant Domestic Tailoring (`BESCOM-DOM-01`):**
  * Occupant operates single machine in residential house ($\le 2.5$ kW).
  * **Grounding:** Tariff Order Annexure-9 Schedule LT-1 (Page 547) specifically exempts tailoring by occupant. Conditions of Supply Clause 9.08 protects mixed loads $\le 25\%$ as residential.
  * **Decision:** `bill-stands-with-reason` | Category: `LT-1`.
* **Case B: Commercial Load Violation (`BESCOM-VIOL-02`):**
  * Operating commercial boutique with 6 industrial machines and non-resident workers (12.0 kW).
  * **Grounding:** Exceeds 25% threshold under Supply Code Clause 3.1.1(c) and falls under Industrial Schedule LT-5 (Page 552).
  * **Decision:** `site-inspection-required` | Category: `LT-5`.

---

## 4. Key Deliverables & Documentation

| Deliverable | File Path | Description |
| :--- | :--- | :--- |
| **Comprehensive Engineering Report** | [`REPORT.md`](REPORT.md) | Full architectural report covering problem, agent design, decisions, SLO, and evaluation. |
| **20-Scenario Dataset** | [`data/evaluation/eval_dataset.json`](data/evaluation/eval_dataset.json) | Fixed 20-case benchmark dataset with expected outcomes and provisions. |
| **Batch Evaluation Report** | [`data/evaluation/eval_report.md`](data/evaluation/eval_report.md) | Comparative evaluation between prompt v1.0.0 and prompt v1.1.0. |
| **SLO Load Benchmark** | [`docs/BENCHMARK_SLO.md`](docs/BENCHMARK_SLO.md) | Throughput (RPS), p50, and p95 latency results across concurrency levels. |
| **Operations Runbook** | [`docs/RUNBOOK.md`](docs/RUNBOOK.md) | Symptoms, confirmation, and recovery procedures for the two most likely failure modes. |
| **Incident Log** | [`docs/INCIDENT_LOG.md`](docs/INCIDENT_LOG.md) | Real developmental failure entries (disk space mitigation and encoding fix). |
| **Environment Configuration** | [`.env.example`](.env.example) | Documented runtime configuration and secrets template. |
| **Docker Compose Stack** | [`docker-compose.yml`](docker-compose.yml) | 6-container production deployment specification. |
| **Prometheus Config** | [`prometheus/prometheus.yml`](prometheus/prometheus.yml) | Metrics scraping configuration. |
| **Grafana Dashboard** | [`grafana/dashboards/tariff_triage_dashboard.json`](grafana/dashboards/tariff_triage_dashboard.json) | Pre-configured dashboard provisioning. |

---

## 5. Architecture Summary

```
[ Web Client / Ingestion REST API (Port 8085) ]
                    │
                    ▼
[ Schema & Cross-Field Boundary Validation (F1, F2) ]
   ├─► Rejected: Quarantined to data/quarantine/ (HTTP 422)
   └─► Valid: Proceed to Triage Engine
                    │
                    ▼
[ Caching & Rate Limiting Subsystem (D7) ]
   ├─► Cache Hit: Instant Return (< 1ms)
   └─► Cache Miss: Queue Task in Redis (Port 6379)
                    │
                    ▼
[ LangGraph Multi-Agent Reasoning Cluster (A1, A2) ]
   ├─► Triage Research Agent (Corpus Semantic Search & Clause Lookup)
   └─► Citation Verifier Agent (Statutory Grounding & Routing Audit)
                    │
                    ▼
[ Observability & Telemetry Subsystem (F8, D5) ]
   ├─► Prometheus Metrics (/metrics) -> Grafana Dashboard (Port 3000)
   ├─► OpenTelemetry Distributed Tracing -> Jaeger (Port 16686)
   └─► Structured JSON Logging with Distributed Correlation IDs
```
