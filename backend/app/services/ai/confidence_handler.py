def clamp_confidence(value: float | None, *, default: float = 0.5) -> float:
    if value is None:
        return default
    return max(0.0, min(float(value), 1.0))


def needs_human_review(confidence: float, missing_count: int, validation_failed: bool = False) -> bool:
    if validation_failed:
        return True
    if confidence < 0.62:
        return True
    if missing_count >= 4:
        return True
    return False
