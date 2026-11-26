def test_mock_ticket_id_may_repeat_after_restart_but_draft_is_unique(storage):
    payload = {
        "vehicle_id": "А002АА777", "session_id": "S-02-01", "anomaly_type": "F09",
        "conclusion": "test", "urgency": "high", "operations": ["inspect"],
        "spare_parts": [], "references": [{"manual": "manual", "pdf_page": 1}],
    }
    first = storage.create_draft("one", payload, [], 15)
    second = storage.create_draft("two", payload, [], 15)
    storage.save_ticket(first["draft_id"], "TKT-0001", payload)
    storage.save_ticket(second["draft_id"], "TKT-0001", payload)
    assert storage.ticket_by_draft(first["draft_id"])["draft_id"] == first["draft_id"]
    assert storage.ticket_by_draft(second["draft_id"])["draft_id"] == second["draft_id"]
    assert len(storage.all_tickets()) == 2
