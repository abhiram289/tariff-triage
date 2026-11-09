"""
Structured Logging & Tracing with Correlation IDs (Requirement D5).
Every log line contains timestamp, service, correlation_id, run_id, and metadata.
"""

import logging
import json
import sys
from datetime import datetime
from typing import Any, Dict, Optional


class JSONFormatter(logging.Formatter):
    """Formats log records as single-line JSON objects for log aggregators."""

    def format(self, record: logging.LogRecord) -> str:
        log_data: Dict[str, Any] = {
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "service": getattr(record, "service", "tariff-triage-service"),
            "correlation_id": getattr(record, "correlation_id", "none"),
            "run_id": getattr(record, "run_id", "none")
        }

        # Include extra attributes if passed
        if hasattr(record, "step_number"):
            log_data["step_number"] = record.step_number
        if hasattr(record, "agent_name"):
            log_data["agent_name"] = record.agent_name
        if hasattr(record, "latency_sec"):
            log_data["latency_sec"] = record.latency_sec
        if hasattr(record, "cost_usd"):
            log_data["cost_usd"] = record.cost_usd

        if record.exc_info:
            log_data["exception"] = self.formatException(record.exc_info)

        return json.dumps(log_data)


def setup_structured_logger(name: str = "tariff_triage") -> logging.Logger:
    logger = logging.getLogger(name)
    logger.setLevel(logging.INFO)
    logger.propagate = False

    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JSONFormatter())
        logger.addHandler(handler)

    return logger


logger = setup_structured_logger()
