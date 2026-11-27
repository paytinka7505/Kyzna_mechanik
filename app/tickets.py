"""Rules that separate repair work from inspection-only procedures."""
REPAIR_MARKERS = (
    "замен", "отрегулир", "промы", "очист", "снят", "установ", "разобра",
    "собра", "затян", "подтян", "протян", "отремонт", "восстанов", "устран",
    "долить", "заправ", "прокач",
)


def has_repair_action(operations: list[str]) -> bool:
    text = " ".join(operations).lower()
    return any(marker in text for marker in REPAIR_MARKERS)
