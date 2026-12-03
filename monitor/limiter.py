from dataclasses import dataclass


@dataclass(frozen=True)
class LimitResult:
    sample: int
    next_divisor: int


def apply_gain_and_limit(total: int, gain_divisor: int) -> LimitResult:
    magnitude = abs(total) // gain_divisor
    direction = -1 if total < 0 else 1
    if magnitude > 100:
        return LimitResult(direction * 100, 2)
    return LimitResult(direction * magnitude, 1)
