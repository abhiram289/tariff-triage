# Operations Runbook: Common Failure Modes & Recovery
**Requirement:** D8 (Runbook for two most likely failure modes)  
**System:** Electricity Tariff & Billing Dispute Triage Service  
**Target Environment:** Local Docker Compose / Python 3.11 Microservice

---

## Failure Mode 1: Task Queue Backlog / Worker Container Failure

### 1. Symptoms
* Submissions return HTTP 202 (`queued`), but polling `/api/v1/dispute/status/{run_id}` repeatedly remains in `queued` status past the declared SLO (> 15 seconds).
* Prometheus metric `tariff_triage_active_runs` continuously rises without dropping.
* Web client displays `"Run queued..."` indicator and eventually reaches client timeout.

### 2. Confirmation
Run the following diagnostics:
```powershell
# Step 1: Check Redis connectivity and queue size
docker compose exec redis redis-cli ping
docker compose exec redis redis-cli info memory

# Step 2: Check worker container status and logs
docker compose ps agent-worker
docker compose logs --tail=50 agent-worker

# Step 3: Check Prometheus metric for active runs
curl -s http://localhost:8085/metrics | Select-String "tariff_triage_active_runs"
```

### 3. Recovery Procedure
1. **Scale Workers:** Scale the reasoning worker pool to process pending disputes in parallel:
   ```powershell
   docker compose up --scale agent-worker=3 -d
   ```
2. **Restart Unresponsive Worker:** If an individual worker crashed due to unhandled OOM or process hang:
   ```powershell
   docker compose restart agent-worker
   ```
3. **Verify Restoration:** Confirm that `tariff_triage_active_runs` drains to 0:
   ```powershell
   curl -s http://localhost:8085/health
   ```

---

## Failure Mode 2: External LLM Provider Outage / Circuit Breaker Tripped

### 1. Symptoms
* API responses immediately route to `escalate-to-human` with justification: `"Circuit breaker is OPEN. Provider unavailable."`
* Prometheus gauge `tariff_triage_circuit_breaker_state` transitions from `0` (Closed) to `1` (Open).
* Health check endpoint `/health` returns `"circuit_breaker_state": "open"`.

### 2. Confirmation
Run the following diagnostic checks:
```powershell
# Step 1: Query service health
curl -s http://localhost:8085/health

# Step 2: Inspect application logs for circuit breaker trip
docker compose logs --tail=100 api | Select-String "Circuit breaker"

# Step 3: Verify current circuit breaker Prometheus gauge
curl -s http://localhost:8085/metrics | Select-String "tariff_triage_circuit_breaker_state"
```

### 3. Recovery Procedure
1. **Automatic Half-Open Probe:** The built-in circuit breaker resets automatically after 30 seconds (`CIRCUIT_BREAKER_RESET_TIMEOUT_SEC = 30.0`). Once the provider recovers, the next dispute submission transitions the state back to `0` (Closed).
2. **Switch to Secondary Provider:** If Gemini is experiencing an extended outage, switch to the Groq or OpenAI provider in `.env`:
   ```env
   LLM_PROVIDER=groq
   GROQ_API_KEY=<your-groq-key>
   ```
   Restart the service to reload configuration:
   ```powershell
   docker compose restart api agent-worker
   ```
3. **Emergency LLM Stub Mode:** If all external providers are offline during an evaluation or load test, enable deterministic stub mode:
   ```env
   USE_LLM_STUB=true
   LLM_STUB_DELAY_SEC=0.8
   ```
   Deterministic grounded statutory reasoning continues to resolve Section 4.1 difficult cases without external API dependencies.
