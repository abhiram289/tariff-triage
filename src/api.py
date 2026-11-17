import uuid
import time
from typing import Dict, Any, List, Optional
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response, status, BackgroundTasks
from fastapi.responses import JSONResponse, HTMLResponse, FileResponse
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles

from src.contracts.schemas import (
    DisputeSubmissionRequest,
    SubmissionAckResponse,
    TriageResult,
    RunStatus,
    RoutingDecision,
    QuarantineRecord,
    FeedbackRequest,
)
from src.ingestion.quarantine import quarantine_manager
from src.config import settings
from src.caching import cache_manager, rate_limiter
from src.observability.metrics import (
    REQUEST_COUNT,
    REQUEST_LATENCY,
    AGENT_STEP_LATENCY,
    AGENT_TOOL_CALLS,
    AGENT_TASK_SUCCESS,
    DISPUTE_ROUTING_COUNT,
    QUARANTINED_REQUESTS,
    CIRCUIT_BREAKER_STATE,
    ACTIVE_RUNS_GAUGE,
    get_metrics_payload,
)
from src.observability.logging import logger
from src.agents.circuit_breaker import circuit_breaker, CircuitState

app = FastAPI(
    title="Electricity Tariff & Dispute Triage Service",
    description="Multi-Agent Regulatory Triage for State Electricity Discoms (PESU Mini Project 11)",
    version="1.0.0"
)

# Mount static assets for web UI
STATIC_DIR = Path(__file__).parent / "static"
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# Execution store for runs
RUNS_DATABASE: Dict[str, TriageResult] = {}
FEEDBACK_DATABASE: List[FeedbackRequest] = []


class ObservabilityAndRateLimitMiddleware:
    """
    Pure ASGI middleware providing:
    1. Distributed Correlation ID propagation (D5)
    2. Client Rate Limiting with HTTP 429 backoff (D7)
    3. Prometheus latency and request metrics (F8, D5)
    """
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        start_time = time.time()
        path = scope.get("path", "")
        method = scope.get("method", "GET")
        client = scope.get("client")
        client_ip = client[0] if client else "127.0.0.1"

        headers = dict(scope.get("headers", []))
        correlation_id = headers.get(b"x-correlation-id", b"").decode("latin1")
        if not correlation_id:
            correlation_id = f"corr-{uuid.uuid4().hex[:8]}"

        if path not in ["/health", "/metrics", "/redesigned_style.css", "/"]:
            allowed, retry_after = rate_limiter.is_allowed(client_ip)
            if not allowed:
                REQUEST_COUNT.labels(method=method, endpoint=path, status_code="429").inc()
                import json
                body = json.dumps({
                    "error": "Rate limit exceeded",
                    "message": f"Client exceeded rate limit of {settings.RATE_LIMIT_PER_MINUTE} requests/minute. Try again in {retry_after} seconds.",
                    "retry_after_seconds": retry_after,
                    "correlation_id": correlation_id
                }).encode("utf-8")
                await send({
                    "type": "http.response.start",
                    "status": 429,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"retry-after", str(retry_after).encode("latin1")),
                        (b"x-correlation-id", correlation_id.encode("latin1"))
                    ]
                })
                await send({"type": "http.response.body", "body": body})
                return

        status_code = [200]
        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                status_code[0] = message["status"]
                headers_list = list(message.get("headers", []))
                headers_list.append((b"x-correlation-id", correlation_id.encode("latin1")))
                message["headers"] = headers_list
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            latency = time.time() - start_time
            REQUEST_COUNT.labels(method=method, endpoint=path, status_code=str(status_code[0])).inc()
            REQUEST_LATENCY.labels(endpoint=path).observe(latency)


app.add_middleware(ObservabilityAndRateLimitMiddleware)


@app.get("/", response_class=HTMLResponse)
def serve_web_client():
    """Serves the user-editable HTML file from src/static/index.html."""
    html_file = STATIC_DIR / "index.html"
    if html_file.exists():
        return html_file.read_text(encoding="utf-8")
    return "<h1>index.html not found in src/static/</h1>"


@app.get("/redesigned_style.css")
def serve_redesigned_css():
    """Serves redesigned_style.css directly at root path."""
    css_file = STATIC_DIR / "redesigned_style.css"
    if css_file.exists():
        return FileResponse(css_file, media_type="text/css")
    return Response(status_code=404)


@app.get("/metrics")
def get_prometheus_metrics():
    """Prometheus scrapable metrics endpoint (Requirement F8, D5)."""
    state_val = 0 if circuit_breaker.state == CircuitState.CLOSED else (1 if circuit_breaker.state == CircuitState.OPEN else 2)
    CIRCUIT_BREAKER_STATE.labels(provider=settings.LLM_PROVIDER).set(state_val)

    payload, content_type = get_metrics_payload()
    return Response(content=payload, media_type=content_type)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """
    Ingestion boundary validation failure handler (F2, D1).
    Quarantines rejected records with field-level errors; prevents agent run from starting.
    """
    correlation_id = f"corr-{uuid.uuid4().hex[:8]}"
    if request:
        try:
            if hasattr(request, "state") and hasattr(request.state, "correlation_id"):
                correlation_id = request.state.correlation_id
            elif hasattr(request, "headers"):
                correlation_id = request.headers.get("X-Correlation-ID", correlation_id)
        except Exception:
            pass
    client_ip = request.client.host if request and request.client else "unknown"

    try:
        raw_body = await request.json()
    except Exception:
        raw_body = {"raw_text": (await request.body()).decode("utf-8", errors="ignore")}

    errors = exc.errors()
    sanitized_errors = []
    for err in errors:
        sanitized_errors.append({
            "loc": [str(x) for x in err.get("loc", [])],
            "msg": str(err.get("msg", "")),
            "type": str(err.get("type", ""))
        })

    quarantined = quarantine_manager.quarantine(
        raw_payload=raw_body,
        validation_errors=sanitized_errors,
        correlation_id=correlation_id,
        client_ip=client_ip
    )

    QUARANTINED_REQUESTS.labels(reason="validation_error").inc()
    logger.warning(
        f"Quarantined invalid dispute submission: {quarantined.quarantine_id}",
        extra={"correlation_id": correlation_id, "service": settings.SERVICE_NAME}
    )

    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={
            "status": "quarantined",
            "message": "Dispute rejected at ingestion boundary due to validation errors. Quarantined for review.",
            "quarantine_id": quarantined.quarantine_id,
            "correlation_id": correlation_id,
            "errors": [
                {
                    "field": " -> ".join([str(loc) for loc in err.get("loc", [])]),
                    "issue": err.get("msg"),
                    "type": err.get("type")
                } for err in sanitized_errors
            ]
        }
    )


@app.post("/api/disputes")
def submit_dispute_alias(dispute: DisputeSubmissionRequest, request: Request, background_tasks: BackgroundTasks):
    """Alias for /api/v1/dispute/submit matching project spec."""
    ack = submit_dispute(dispute, request, background_tasks)
    return {"run_id": ack.run_id, "status": ack.status}


@app.get("/api/runs/{run_id}")
def get_run_status_alias(run_id: str):
    """Alias for /api/v1/dispute/status/{run_id} formatted for the web UI."""
    if run_id not in RUNS_DATABASE:
        raise HTTPException(status_code=404, detail=f"Run ID '{run_id}' not found")
    res = RUNS_DATABASE[run_id]

    formatted_citations = [
        {
            "doc": c.document_name,
            "clause_id": c.section_or_clause,
            "page": c.page_number or 1,
            "quote": c.quoted_text
        } for c in res.citations
    ]

    return {
        "run_id": res.run_id,
        "status": res.status.value,
        "e2e_latency_s": res.wall_clock_latency_sec,
        "result": {
            "route": res.routing_decision.value,
            "verified": res.verification_passed,
            "tariff_category": res.predicted_tariff_category,
            "basis": res.routing_justification,
            "escalation_reason": res.human_escalation_reason,
            "citations": formatted_citations,
            "prompt_version": res.prompt_version
        }
    }


@app.get("/api/runs/{run_id}/trace")
def get_run_trace(run_id: str):
    """Detailed trace for requirement D5."""
    if run_id not in RUNS_DATABASE:
        raise HTTPException(status_code=404, detail=f"Run ID '{run_id}' not found")
    res = RUNS_DATABASE[run_id]
    return {
        "run_id": res.run_id,
        "steps": [s.model_dump() for s in res.trace_steps],
        "latency_sec": res.wall_clock_latency_sec,
        "citations": [c.model_dump() for c in res.citations],
        "verification_passed": res.verification_passed
    }


@app.get("/health")
def health_check():
    """Health check endpoint (F8, D3)."""
    return {
        "status": "healthy",
        "service": settings.SERVICE_NAME,
        "timestamp": datetime.utcnow().isoformat(),
        "quarantined_records_count": quarantine_manager.count(),
        "circuit_breaker_state": circuit_breaker.state.value,
        "runs_processed": len(RUNS_DATABASE)
    }


@app.post("/api/v1/circuit-breaker/trip")
def trip_circuit_breaker():
    """Simulates provider outage by tripping the circuit breaker (A5)."""
    for _ in range(circuit_breaker.fail_max):
        circuit_breaker.record_failure()
    state_val = 1
    CIRCUIT_BREAKER_STATE.labels(provider=settings.LLM_PROVIDER).set(state_val)
    logger.warning("Circuit breaker manually tripped for testing/demonstration")
    return {
        "status": "tripped",
        "circuit_breaker_state": circuit_breaker.state.value,
        "failure_count": circuit_breaker.failure_count,
        "message": "Circuit breaker is now OPEN. Model calls are blocked to prevent cascade failures."
    }


@app.post("/api/v1/circuit-breaker/reset")
def reset_circuit_breaker():
    """Resets the circuit breaker to CLOSED (A5)."""
    circuit_breaker.record_success()
    state_val = 0
    CIRCUIT_BREAKER_STATE.labels(provider=settings.LLM_PROVIDER).set(state_val)
    logger.info("Circuit breaker manually reset to CLOSED")
    return {
        "status": "reset",
        "circuit_breaker_state": circuit_breaker.state.value,
        "failure_count": circuit_breaker.failure_count,
        "message": "Circuit breaker is now CLOSED. Normal operations resumed."
    }


@app.post(
    "/api/v1/dispute/submit",
    response_model=SubmissionAckResponse,
    status_code=status.HTTP_202_ACCEPTED
)
def submit_dispute(dispute: DisputeSubmissionRequest, request: Request, background_tasks: BackgroundTasks):
    """
    Accepts a billing dispute against the published data contract (F1, A4).
    Returns a run identifier immediately. Caching (D7) and metrics (A6) integrated.
    """
    correlation_id = f"corr-{uuid.uuid4().hex[:8]}"
    if request:
        try:
            if hasattr(request, "state") and hasattr(request.state, "correlation_id"):
                correlation_id = request.state.correlation_id
            elif hasattr(request, "headers"):
                correlation_id = request.headers.get("X-Correlation-ID", correlation_id)
        except Exception:
            pass
    run_id = f"run-{uuid.uuid4().hex[:10]}"

    ACTIVE_RUNS_GAUGE.inc()

    # D7: Check Cache for identical dispute submission
    raw_dict = dispute.model_dump(mode="json")
    req_hash = cache_manager.compute_hash(raw_dict)
    cached_run = cache_manager.get_run(req_hash)

    if cached_run:
        cached_result = TriageResult(**cached_run)
        cached_result.run_id = run_id
        RUNS_DATABASE[run_id] = cached_result
        ACTIVE_RUNS_GAUGE.dec()
        AGENT_TASK_SUCCESS.labels(status="cached").inc()
        DISPUTE_ROUTING_COUNT.labels(decision=cached_result.routing_decision.value).inc()

        logger.info(
            f"Returned cached triage result for dispute {dispute.consumer_id}",
            extra={"correlation_id": correlation_id, "run_id": run_id}
        )

        return SubmissionAckResponse(
            run_id=run_id,
            consumer_id=dispute.consumer_id,
            status=RunStatus.COMPLETED,
            submission_timestamp=datetime.utcnow(),
            status_url=f"/api/v1/dispute/status/{run_id}",
            correlation_id=correlation_id
        )

    # Initialize queued run
    RUNS_DATABASE[run_id] = TriageResult(
        run_id=run_id,
        consumer_id=dispute.consumer_id,
        status=RunStatus.PROCESSING,
        routing_decision=RoutingDecision.BILL_STANDS,
        routing_justification="Processing triage reasoning...",
        prompt_version=settings.PROMPT_VERSION,
        created_at=datetime.utcnow()
    )

    from src.triage_engine import process_dispute_triage
    result = process_dispute_triage(dispute, run_id=run_id, correlation_id=correlation_id)
    RUNS_DATABASE[run_id] = result
    ACTIVE_RUNS_GAUGE.dec()

    # Record metrics
    AGENT_TASK_SUCCESS.labels(status="completed").inc()
    DISPUTE_ROUTING_COUNT.labels(decision=result.routing_decision.value).inc()
    for step in result.trace_steps:
        AGENT_STEP_LATENCY.labels(agent_name=step.agent_name, action=step.action).observe(step.step_latency_sec)
        if step.tool_name:
            AGENT_TOOL_CALLS.labels(agent_name=step.agent_name, tool_name=step.tool_name).inc()

    # D7: Persist in cache for future repeated queries
    cache_manager.set_run(req_hash, result.model_dump(mode="json"))

    logger.info(
        f"Completed dispute triage for {dispute.consumer_id}. Route: {result.routing_decision.value}",
        extra={
            "correlation_id": correlation_id,
            "run_id": run_id,
            "latency_sec": result.wall_clock_latency_sec,
            "cost_usd": result.total_cost_usd or 0.0
        }
    )

    return SubmissionAckResponse(
        run_id=run_id,
        consumer_id=dispute.consumer_id,
        status=RunStatus.QUEUED,
        submission_timestamp=datetime.utcnow(),
        status_url=f"/api/v1/dispute/status/{run_id}",
        correlation_id=correlation_id
    )


@app.get("/api/v1/dispute/status/{run_id}", response_model=TriageResult)
def get_run_status(run_id: str):
    """Poll status of an asynchronous run (A4)."""
    if run_id not in RUNS_DATABASE:
        raise HTTPException(status_code=404, detail=f"Run ID '{run_id}' not found")
    return RUNS_DATABASE[run_id]


@app.get("/api/v1/quarantine", response_model=List[QuarantineRecord])
def list_quarantined_records(limit: int = 50):
    """Lists quarantined malformed submissions for audit inspection (F2, D1)."""
    return quarantine_manager.list_records(limit=limit)


@app.post("/api/v1/feedback", status_code=status.HTTP_200_OK)
def submit_feedback(feedback: FeedbackRequest):
    """Feedback endpoint allowing the grievance officer to mark a result satisfactory (L6)."""
    FEEDBACK_DATABASE.append(feedback)
    logger.info(f"Recorded officer feedback for run {feedback.run_id}: satisfactory={feedback.is_satisfactory}")
    return {
        "status": "recorded",
        "run_id": feedback.run_id,
        "message": "Feedback successfully persisted."
    }


@app.get("/api/v1/feedback/summary")
def get_feedback_summary():
    """Aggregates grievance officer feedback ratings (Requirement L6)."""
    total = len(FEEDBACK_DATABASE)
    if total == 0:
        return {
            "total_feedback_count": 0,
            "satisfactory_count": 0,
            "satisfaction_rate_percent": 100.0,
            "entries": []
        }

    satisfactory_count = sum(1 for f in FEEDBACK_DATABASE if f.is_satisfactory)
    rate = round((satisfactory_count / total) * 100, 2)

    return {
        "total_feedback_count": total,
        "satisfactory_count": satisfactory_count,
        "unsatisfactory_count": total - satisfactory_count,
        "satisfaction_rate_percent": rate,
        "entries": [f.model_dump() for f in FEEDBACK_DATABASE[-20:]]
    }
