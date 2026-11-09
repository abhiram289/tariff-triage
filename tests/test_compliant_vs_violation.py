from fastapi import BackgroundTasks
from src.contracts.schemas import DisputeSubmissionRequest
from src.api import submit_dispute, get_run_status

def test_compliant_vs_violation():
    print("\n" + "=" * 65)
    print("TEST: Compliant Case vs Commercial Violation Case")
    print("=" * 65)

    # 1. Compliant Case
    p_comp = {
        "consumer_id": "BESCOM-DOM-01",
        "connection_type": "domestic",
        "sanctioned_load_kw": 2.5,
        "billed_category": "LT-2(a)",
        "description": "I have a domestic connection and reside in the house. I operate a single tailoring machine from one room for local neighborhood orders."
    }
    req_comp = DisputeSubmissionRequest(**p_comp)
    ack_comp = submit_dispute(req_comp, None, BackgroundTasks())
    assert ack_comp.run_id is not None
    st_comp = get_run_status(ack_comp.run_id)

    print("\n[+] SCENARIO 1: COMPLIANT TAILORING (Schedule LT-1 Exemption)")
    print(f"    - Route: {st_comp.routing_decision.value}")
    print(f"    - Predicted Category: {st_comp.predicted_tariff_category}")
    print(f"    - Justification: {st_comp.routing_justification}")
    print("    - Citations:")
    for c in st_comp.citations:
        print(f"      * [{c.document_name} | {c.section_or_clause} | P.{c.page_number}]: \"{c.quoted_text}\"")

    assert st_comp.routing_decision.value == "bill-stands-with-reason"
    assert st_comp.predicted_tariff_category == "LT-1"
    assert len(st_comp.citations) == 2

    # 2. Violation Case
    p_viol = {
        "consumer_id": "BESCOM-VIOL-02",
        "connection_type": "domestic",
        "sanctioned_load_kw": 12.0,
        "billed_category": "LT-2(a)",
        "description": "Domestic residential connection. Operating a commercial tailoring boutique with 6 industrial sewing machines and 4 non-resident workers."
    }
    req_viol = DisputeSubmissionRequest(**p_viol)
    ack_viol = submit_dispute(req_viol, None, BackgroundTasks())
    assert ack_viol.run_id is not None
    st_viol = get_run_status(ack_viol.run_id)

    print("\n[+] SCENARIO 2: TAILORING VIOLATION (Commercial/MSME Load Exceedance)")
    print(f"    - Route: {st_viol.routing_decision.value}")
    print(f"    - Predicted Category: {st_viol.predicted_tariff_category}")
    print(f"    - Justification: {st_viol.routing_justification}")
    assert st_viol.routing_decision.value == "site-inspection-required"
    assert st_viol.predicted_tariff_category == "LT-5"
    assert len(st_viol.citations) >= 2
