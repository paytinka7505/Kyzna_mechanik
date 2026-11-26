from typing import Any

from app.config import Settings
from app.domain import MLDiagnosis


SAFETY_CRITICAL = {"F02", "F03", "F06", "F07", "F10", "F14"}
SEVERITY = {
    "F01": 2, "F02": 3, "F03": 3, "F04": 2, "F05": 2,
    "F06": 3, "F07": 3, "F08": 2, "F09": 2, "F10": 3,
    "F11": 1, "F12": 2, "F13": 2, "F14": 3,
}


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


def decide(ml: MLDiagnosis, settings: Settings) -> dict[str, Any]:
    problems = validate_consistency(ml)
    if problems:
        return _decision("DATA_INCONSISTENT", True, False, False, problems)
    if ml.status == "check_failed" or ml.signal_quality == "bad":
        return _decision(
            "RECORDING_FAILED", True, False, False,
            ["CHECK_FAILED" if ml.status == "check_failed" else "SIGNAL_QUALITY_BAD"],
        )

    confidence = ml.confidence if ml.confidence is not None else 0.0
    if ml.signal_quality == "warning":
        return _decision("UNCERTAIN", True, False, False, ["SIGNAL_QUALITY_WARNING"])
    if confidence < settings.confidence_hypothesis_min:
        return _decision(
            "INSUFFICIENT_CONFIDENCE", True, False, False, ["CONFIDENCE_BELOW_0_50"],
        )
    if confidence < settings.confidence_confident_min:
        return _decision("UNCERTAIN", True, False, False, ["CONFIDENCE_BELOW_0_70"])
    if ml.status == "normal":
        return _decision("NORMAL", False, False, False, ["NO_ACOUSTIC_ANOMALY"])

    can_ticket = (
        ml.signal_quality == "good"
        and confidence >= settings.ticket_confidence_min
    )
    return _decision(
        "PROBABLE_ANOMALY", False, True, can_ticket,
        ["PROBABLE_NOT_CONFIRMED", "CONFIDENCE_AND_QUALITY_OK"],
    )


def _decision(
    state: str,
    remeasure: bool,
    can_describe: bool,
    can_ticket: bool,
    reasons: list[str],
) -> dict[str, Any]:
    return {
        "state": state,
        "remeasure_required": remeasure,
        "can_describe_defect": can_describe,
        "can_create_ticket": can_ticket,
        "reason_codes": reasons,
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
