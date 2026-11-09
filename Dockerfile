# Multi-stage production container for Electricity Tariff Dispute Triage Service
FROM python:3.11-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app

# Install minimal system dependencies for health checks and compilation
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    gcc \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application source code and corpus
COPY src/ /app/src/
COPY data/ /app/data/
COPY run_server.py /app/run_server.py
COPY .env.example /app/.env.example

# Create directories for data and quarantine audit logs
RUN mkdir -p /app/data/quarantine /app/data/index /app/data/cache

EXPOSE 8085

HEALTHCHECK --interval=10s --timeout=5s --start-period=5s --retries=3 \
    CMD curl -f http://localhost:8085/health || exit 1

CMD ["python", "run_server.py"]
