from app.domain import MLDiagnosis
from app.policy import calculate_priority, decide


def ml(status="anomaly", quality="good", confidence=0.9, score=0.8, code="F09"):
    return MLDiagnosis(
        vehicle_id="V", session_id="S", status=status,
        anomaly_type=code if status == "anomaly" else None,
        anomaly_title="Test" if status == "anomaly" else None,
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


def test_warning_is_soft_gate_even_with_high_confidence(settings):
    result = decide(ml(quality="warning", confidence=0.95), settings)
    assert result["state"] == "UNCERTAIN"
    assert not result["can_create_ticket"]


def test_056_requires_remeasure(settings):
    result = decide(ml(confidence=0.56), settings)
    assert result["state"] == "UNCERTAIN"
    assert not result["can_create_ticket"]


def test_049_has_no_diagnosis(settings):
    result = decide(ml(confidence=0.49), settings)
    assert result["state"] == "INSUFFICIENT_CONFIDENCE"
    assert not result["can_describe_defect"]


def test_070_good_allows_ticket(settings):
    result = decide(ml(confidence=0.70), settings)
    assert result["state"] == "PROBABLE_ANOMALY"
    assert result["can_create_ticket"]


def test_safety_priority_is_high():
    urgency, reasons, _ = calculate_priority(ml(code="F10", confidence=0.72, score=0.2))
    assert urgency == "high"
    assert any("безопасности" in r for r in reasons)
