from typing import Any

from app.config import Settings
from app.domain import MLDiagnosis


DECISION_VERSION = "2026-11-28-warning-mismatch"
SAFETY_CRITICAL = {"F02", "F03", "F06", "F07", "F10", "F14"}
SEVERITY = {
    "F01": 2, "F02": 3, "F03": 3, "F04": 2, "F05": 2,
    "F06": 3, "F07": 3, "F08": 2, "F09": 2, "F10": 3,
    "F11": 1, "F12": 2, "F13": 2, "F14": 3,
}
DIESEL_ONLY_MARKERS = ("дизель",)
PETROL_ONLY_MARKERS = ("бензин", "зажиган", "карбюратор")


def validate_consistency(ml: MLDiagnosis) -> list[str]:
    problems = []
    if ml.status == "normal":
        if ml.anomaly_type is not None or ml.anomaly_title is not None:
            problems.append("NORMAL_WITH_ANOMALY")
        if ml.anomaly_score is None or ml.confidence is None:
            problems.append("NORMAL_MISSING_SCORES")
    elif ml.status == "anomaly":
        if not ml.anomaly_type or not ml.anomaly_title:
            problems.append("ANOMALY_MISSING_TYPE")
        if ml.anomaly_score is None or ml.confidence is None:
            problems.append("ANOMALY_MISSING_SCORES")
    elif ml.status == "check_failed":
        if any(v is not None for v in (ml.anomaly_type, ml.anomaly_title, ml.anomaly_score, ml.confidence)):
            problems.append("CHECK_FAILED_WITH_DIAGNOSIS")
    return problems


def engine_fault_mismatch(vehicle: dict[str, Any] | None, ml: MLDiagnosis) -> dict[str, Any] | None:
    """Return details when the ML fault type cannot belong to this engine."""
    if not vehicle or not ml.anomaly_type:
        return None
    fuel = str(vehicle.get("fuel") or "").strip().lower()
    title = str(ml.anomaly_title or "").strip().lower()
    # The official data carries fuel as "дизель" or "бензин"; the fallback covers
    # incomplete mock responses where only the code is present.
    title = title or {
        "F08": "дизельная топливоподача",
        "F12": "зажигание",
        "F13": "подача бензина",
    }.get(ml.anomaly_type, "")
    expected = None
    if fuel == "бензин" and any(marker in title for marker in DIESEL_ONLY_MARKERS):
        expected = "дизель"
    elif fuel == "дизель" and any(marker in title for marker in PETROL_ONLY_MARKERS):
        expected = "бензин"
    if expected is None:
        return None
    return {
        "vehicle_fuel": fuel,
        "fault_code": ml.anomaly_type,
        "fault_title": ml.anomaly_title or title,
        "expected_fuel": expected,
        "message": (
            f"Тип неисправности «{ml.anomaly_title or title}» не подходит двигателю "
            f"на {fuel}. Это ошибка модели, а не диагноз."
        ),
    }


def decide(
    ml: MLDiagnosis,
    settings: Settings,
    vehicle: dict[str, Any] | None = None,
) -> dict[str, Any]:
    problems = validate_consistency(ml)
    if problems:
        return _decision("DATA_INCONSISTENT", True, False, False, problems)
    mismatch = engine_fault_mismatch(vehicle, ml)
    if mismatch:
        return _decision(
            "MODEL_DATA_MISMATCH", True, False, False,
            ["FAULT_NOT_APPLICABLE_TO_ENGINE"], mismatch=mismatch,
        )
    if ml.status == "check_failed" or ml.signal_quality == "bad":
        return _decision(
            "RECORDING_FAILED", True, False, False,
            ["CHECK_FAILED" if ml.status == "check_failed" else "SIGNAL_QUALITY_BAD"],
        )

    confidence = ml.confidence if ml.confidence is not None else 0.0
    if ml.status == "normal":
        if ml.signal_quality == "warning":
            return _decision("UNCERTAIN", True, False, False, ["SIGNAL_QUALITY_WARNING"])
        if confidence < settings.confidence_hypothesis_min:
            return _decision(
                "INSUFFICIENT_CONFIDENCE", True, False, False, ["CONFIDENCE_BELOW_0_50"],
            )
        return _decision("NORMAL", False, False, False, ["NO_ACOUSTIC_ANOMALY"])

    if confidence < settings.confidence_hypothesis_min:
        return _decision(
            "INSUFFICIENT_CONFIDENCE", True, False, False, ["CONFIDENCE_BELOW_0_50"],
        )

    requires_ack = (
        ml.signal_quality == "warning"
        or confidence < settings.confidence_confident_min
    )
    can_ticket = confidence >= settings.ticket_confidence_min
    reasons = ["PROBABLE_NOT_CONFIRMED"]
    if ml.signal_quality == "warning":
        reasons.append("SIGNAL_QUALITY_WARNING")
    if confidence < settings.confidence_confident_min:
        reasons.append("CONFIDENCE_BELOW_0_70")
    return _decision(
        "WARNING_ANOMALY" if requires_ack else "PROBABLE_ANOMALY",
        False,
        True,
        can_ticket,
        reasons,
        requires_warning_ack=requires_ack,
    )


def _decision(
    state: str,
    remeasure: bool,
    can_describe: bool,
    can_ticket: bool,
    reasons: list[str],
    requires_warning_ack: bool = False,
    mismatch: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "state": state,
        "remeasure_required": remeasure,
        "can_describe_defect": can_describe,
        "can_create_ticket": can_ticket,
        "requires_warning_ack": requires_warning_ack,
        "reason_codes": reasons,
        "engine_fault_mismatch": mismatch,
    }


def calculate_priority(ml: MLDiagnosis) -> tuple[str, list[str], int]:
    code = ml.anomaly_type or ""
    score = ml.anomaly_score or 0.0
    confidence = ml.confidence or 0.0
    severity = SEVERITY.get(code, 1)
    acoustic = 2 if score >= 0.85 else 1 if score >= 0.60 else 0
    certainty = 1 if confidence >= 0.90 else 0
    total = severity + acoustic + certainty
    urgency = "high" if total >= 5 else "medium" if total >= 3 else "low"
    if code in SAFETY_CRITICAL:
        urgency = "high"

    reasons = [f"Базовая критичность узла {code}: {severity}/3"]
    reasons.append(
        f"anomaly_score={score:.2f}: +" + str(acoustic) +
        (" (выраженное отклонение)" if acoustic == 2 else "")
    )
    reasons.append(f"confidence={confidence:.2f}: +{certainty}")
    if code in SAFETY_CRITICAL:
        reasons.append("Узел отнесён к безопасности или риску тяжёлого повреждения: не ниже high")
    reasons.append("Это приоритет обслуживания, не прогноз отказа; выпуск в рейс решает специалист")
    return urgency, reasons, total
