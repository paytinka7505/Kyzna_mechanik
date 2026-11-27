from app.domain import MLDiagnosis
from app.policy import calculate_priority, decide, engine_fault_mismatch


def ml(status="anomaly", quality="good", confidence=0.9, score=0.8, code="F09", title="Test"):
    return MLDiagnosis(
        vehicle_id="V", session_id="S", status=status,
        anomaly_type=code if status == "anomaly" else None,
        anomaly_title=title if status == "anomaly" else None,
        anomaly_score=score if status != "check_failed" else None,
        confidence=confidence if status != "check_failed" else None,
        signal_quality=quality, description="test", model_version="test",
    )


def test_check_failed_is_hard_gate(settings):
    result = decide(ml(status="check_failed", quality="good"), settings)
    assert result["state"] == "RECORDING_FAILED"
    assert not result["can_create_ticket"]


def test_bad_quality_overrides_normal(settings):
    result = decide(ml(status="normal", quality="bad"), settings)
    assert result["state"] == "RECORDING_FAILED"
    assert not result["can_describe_defect"]


def test_warning_allows_ticket_after_explicit_ack(settings):
    result = decide(ml(quality="warning", confidence=0.95), settings)
    assert result["state"] == "WARNING_ANOMALY"
    assert result["can_create_ticket"]
    assert result["requires_warning_ack"]
    assert result["can_describe_defect"]


def test_056_requires_warning_ack_not_remeasurement(settings):
    result = decide(ml(confidence=0.56), settings)
    assert result["state"] == "WARNING_ANOMALY"
    assert result["can_create_ticket"]
    assert result["requires_warning_ack"]


def test_049_has_no_diagnosis(settings):
    result = decide(ml(confidence=0.49), settings)
    assert result["state"] == "INSUFFICIENT_CONFIDENCE"
    assert not result["can_describe_defect"]
    assert not result["can_create_ticket"]


def test_070_good_allows_ticket_without_warning(settings):
    result = decide(ml(confidence=0.70), settings)
    assert result["state"] == "PROBABLE_ANOMALY"
    assert result["can_create_ticket"]
    assert not result["requires_warning_ack"]


def test_normal_with_warning_requires_remeasurement(settings):
    result = decide(ml(status="normal", quality="warning", confidence=0.95), settings)
    assert result["state"] == "UNCERTAIN"
    assert result["remeasure_required"]
    assert not result["can_create_ticket"]


def test_petrol_engine_rejects_diesel_fault(settings):
    vehicle = {"fuel": "бензин", "engine_model": "ЗМЗ-5234.10"}
    result = decide(ml(code="F08", title="Дизельная топливоподача", confidence=0.86), settings, vehicle)
    assert result["state"] == "MODEL_DATA_MISMATCH"
    assert not result["can_describe_defect"]
    assert not result["can_create_ticket"]
    assert result["engine_fault_mismatch"]["fault_code"] == "F08"


def test_diesel_engine_rejects_petrol_faults(settings):
    vehicle = {"fuel": "дизель", "engine_model": "ЯМЗ-536"}
    for code, title in (("F12", "Зажигание"), ("F13", "Подача бензина")):
        result = decide(
            MLDiagnosis(
                vehicle_id="V", session_id="S", status="anomaly", anomaly_type=code,
                anomaly_title=title, anomaly_score=0.8, confidence=0.9,
                signal_quality="good", description="test", model_version="test",
            ),
            settings,
            vehicle,
        )
        assert result["state"] == "MODEL_DATA_MISMATCH"


def test_matching_fuel_is_not_a_mismatch():
    vehicle = {"fuel": "дизель"}
    assert engine_fault_mismatch(vehicle, ml(code="F08")) is None


def test_safety_priority_is_high():
    urgency, reasons, _ = calculate_priority(ml(code="F10", confidence=0.72, score=0.2))
    assert urgency == "high"
    assert any("безопасности" in r for r in reasons)
