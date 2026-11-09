"""
Prometheus Metrics & Observability (Requirement F8, A6, D5).
Collects latency histograms, tool counters, routing distributions, and container metrics.
"""

from prometheus_client import (
    Counter,
    Histogram,
    Gauge,
    generate_latest,
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    REGISTRY
)

# Request Metrics (D5, D6)
REQUEST_COUNT = Counter(
    "tariff_triage_http_requests_total",
    "Total HTTP requests handled by the triage service",
    ["method", "endpoint", "status_code"]
)

REQUEST_LATENCY = Histogram(
    "tariff_triage_request_latency_seconds",
    "End-to-end HTTP request latency in seconds",
    ["endpoint"],
    buckets=[0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 15.0, 30.0]
)

# Agent-level Metrics (A6)
AGENT_STEP_LATENCY = Histogram(
    "tariff_triage_agent_step_latency_seconds",
    "Execution latency per individual agent step",
    ["agent_name", "action"],
    buckets=[0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 5.0]
)

AGENT_TOOL_CALLS = Counter(
    "tariff_triage_agent_tool_calls_total",
    "Total tool invocations per agent",
    ["agent_name", "tool_name"]
)

AGENT_TASK_SUCCESS = Counter(
    "tariff_triage_agent_task_success_total",
    "Agent task outcomes",
    ["status"]
)

DISPUTE_ROUTING_COUNT = Counter(
    "tariff_triage_routing_decisions_total",
    "Count of routing decisions rendered by the triage engine",
    ["decision"]
)

QUARANTINED_REQUESTS = Counter(
    "tariff_triage_quarantined_total",
    "Total submissions rejected and quarantined at ingestion boundary",
    ["reason"]
)

CIRCUIT_BREAKER_STATE = Gauge(
    "tariff_triage_circuit_breaker_state",
    "Current circuit breaker status (0=closed, 1=open, 2=half_open)",
    ["provider"]
)

ACTIVE_RUNS_GAUGE = Gauge(
    "tariff_triage_active_runs",
    "Number of currently processing dispute triage runs"
)


def get_metrics_payload() -> tuple[bytes, str]:
    """Generates Prometheus scrapable metrics payload."""
    return generate_latest(REGISTRY), CONTENT_TYPE_LATEST
