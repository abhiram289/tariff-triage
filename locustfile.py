"""
Locust Load Testing Suite (Requirement D6, A7).
Simulates concurrent Grievance Officers submitting disputes and polling status until completion.
Uses stub mode to measure service throughput, queue capacity, and p95 latency.
"""

import random
import json
import time
from locust import HttpUser, task, between

# Sample disputes across categories
SAMPLE_DISPUTES = [
    {
        "consumer_id": "LOCUST-DOM-01",
        "connection_type": "domestic",
        "sanctioned_load_kw": 2.5,
        "billed_category": "LT-2(a)",
        "description": "Domestic connection with single tailoring machine in one room."
    },
    {
        "consumer_id": "LOCUST-VIOL-02",
        "connection_type": "domestic",
        "sanctioned_load_kw": 12.0,
        "billed_category": "LT-2(a)",
        "description": "Commercial boutique with 6 industrial sewing machines and 4 non-resident workers."
    },
    {
        "consumer_id": "LOCUST-MED-03",
        "connection_type": "domestic",
        "sanctioned_load_kw": 3.0,
        "billed_category": "LT-2(a)",
        "description": "Resident doctor running evening consultation chamber from ground floor."
    },
    {
        "consumer_id": "LOCUST-AGRI-04",
        "connection_type": "agricultural",
        "sanctioned_load_kw": 5.0,
        "billed_category": "LT-4",
        "description": "Agricultural pump set with line extension to farmhouse."
    },
    {
        "consumer_id": "LOCUST-ERR-05",
        "connection_type": "domestic",
        "sanctioned_load_kw": 2.0,
        "billed_category": "LT-3",
        "description": "Pure residential dwelling mistakenly billed commercial tariff."
    }
]


class DisputeTriageUser(HttpUser):
    # Think time between user actions: 0.5 to 1.5 seconds
    wait_time = between(0.5, 1.5)

    @task(4)
    def submit_and_poll_dispute(self):
        """Measures complete run from submission to final result (D6)."""
        payload = random.choice(SAMPLE_DISPUTES)
        start_time = time.time()

        # Step 1: Submit dispute
        with self.client.post(
            "/api/v1/dispute/submit",
            json=payload,
            name="/api/v1/dispute/submit",
            catch_response=True
        ) as response:
            if response.status_code not in [200, 202]:
                response.failure(f"Submit failed with status {response.status_code}")
                return

            ack = response.json()
            run_id = ack.get("run_id")
            status_url = ack.get("status_url", f"/api/v1/dispute/status/{run_id}")

        # Step 2: Poll status endpoint until completed
        max_poll_time = 30.0  # 30 second timeout
        poll_interval = 0.2
        poll_start = time.time()

        while time.time() - poll_start < max_poll_time:
            with self.client.get(
                status_url,
                name="/api/v1/dispute/status/[id]",
                catch_response=True
            ) as poll_res:
                if poll_res.status_code != 200:
                    poll_res.failure(f"Poll returned {poll_res.status_code}")
                    break

                res_json = poll_res.json()
                if res_json.get("status") in ["completed", "failed"]:
                    total_duration = time.time() - start_time
                    # Log end-to-end custom event
                    self.environment.events.request.fire(
                        request_type="END_TO_END",
                        name="e2e_dispute_run",
                        response_time=total_duration * 1000,
                        response_length=len(poll_res.content),
                        exception=None,
                        context=None
                    )
                    break

            time.sleep(poll_interval)

    @task(1)
    def check_health_and_metrics(self):
        """Simulate monitoring / status checks."""
        self.client.get("/health", name="/health")
        self.client.get("/metrics", name="/metrics")
