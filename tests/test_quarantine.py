import pytest
from pydantic import ValidationError
from fastapi import BackgroundTasks
from src.contracts.schemas import DisputeSubmissionRequest
from src.api import submit_dispute
from src.ingestion.quarantine import quarantine_manager


def test_valid_submission():
    payload = {
        "consumer_id": "CONS-10029",
        "disputed_tariff_category": "LT-3",
        "billing_dispute_type": "tariff_category",
        "sanctioned_load_kw": 2.0,
        "supply_voltage_kv": 0.23,
        "premises_type": "domestic",
        "premises_activity_description": "Residential home with tailoring in single room",
        "has_secondary_activity": True,
        "secondary_activity_description": "Tailoring machine used by occupant"
    }
    req = DisputeSubmissionRequest(**payload)
    ack = submit_dispute(req, None, BackgroundTasks())
    assert ack.run_id is not None
    assert ack.status.value == "queued"
    print("\n[SUCCESS] Valid submission accepted and queued.")


def test_malformed_submission_quarantined():
    initial_count = quarantine_manager.count()

    malformed_payload = {
        "consumer_id": "CONS-BAD-999",
        "disputed_tariff_category": "LT-2",
        "billing_dispute_type": "tariff_category",
        "sanctioned_load_kw": -5.0,  # Range error (must be >= 0.05)
        "supply_voltage_kv": 0.23,
        "premises_type": "domestic",
        "premises_activity_description": "Short",
        "has_secondary_activity": True,
        "secondary_activity_description": ""  # Cross-field violation
    }

    with pytest.raises(ValidationError) as exc_info:
        DisputeSubmissionRequest(**malformed_payload)

    quarantined = quarantine_manager.quarantine(
        raw_payload=malformed_payload,
        validation_errors=exc_info.value.errors(),
        correlation_id="test-corr-quar",
        client_ip="127.0.0.1"
    )

    assert quarantined.quarantine_id is not None
    assert quarantine_manager.count() == initial_count + 1
    print(f"\n[SUCCESS] Malformed submission quarantined successfully: {quarantined.quarantine_id}")
