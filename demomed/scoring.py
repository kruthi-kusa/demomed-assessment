"""Pure scoring rules. No I/O, so every rule can be tested directly.

Parsers return None for anything missing or malformed. Scorers turn None into
0 points, and the report turns None into a data quality issue, so the two can
never disagree about what "invalid" means.
"""

import math
import re
from dataclasses import dataclass
from typing import Any

FEVER_THRESHOLD = 99.6
HIGH_FEVER_THRESHOLD = 101.0
HIGH_RISK_THRESHOLD = 4

_NUMBER = re.compile(r"[+-]?\d+(\.\d+)?", re.ASCII)


def parse_number(value: Any) -> float | None:
    """Accept finite numbers and plain numeric strings ("45", " 98.6 ")."""
    if isinstance(value, bool):  # bool is an int subclass: True is not age 1
        return None
    if isinstance(value, str):
        value = value.strip()
        if not _NUMBER.fullmatch(value):
            return None
        value = float(value)
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def parse_age(value: Any) -> float | None:
    age = parse_number(value)
    return age if age is not None and age >= 0 else None


def parse_temperature(value: Any) -> float | None:
    temperature = parse_number(value)
    return temperature if temperature is not None and temperature > 0 else None


def parse_blood_pressure(value: Any) -> tuple[float, float] | None:
    """Parse "systolic/diastolic". Both halves must be valid."""
    if not isinstance(value, str):
        return None
    parts = value.split("/")
    if len(parts) != 2:
        return None
    systolic, diastolic = (parse_number(part) for part in parts)
    if systolic is None or diastolic is None or systolic <= 0 or diastolic <= 0:
        return None
    return systolic, diastolic


def score_blood_pressure(reading: tuple[float, float] | None) -> int:
    """Check the most severe stage first, so mixed readings score the higher one."""
    if reading is None:
        return 0
    systolic, diastolic = reading
    if systolic >= 140 or diastolic >= 90:
        return 3
    if systolic >= 130 or diastolic >= 80:
        return 2
    if systolic >= 120:
        return 1
    return 0


def score_temperature(temperature: float | None) -> int:
    if temperature is None or temperature < FEVER_THRESHOLD:
        return 0
    return 2 if temperature >= HIGH_FEVER_THRESHOLD else 1


def score_age(age: float | None) -> int:
    if age is None or age < 40:
        return 0
    return 2 if age > 65 else 1


@dataclass(frozen=True)
class Assessment:
    patient_id: str
    bp_score: int
    temperature_score: int
    age_score: int
    has_fever: bool
    invalid_fields: tuple[str, ...]

    @property
    def total(self) -> int:
        return self.bp_score + self.temperature_score + self.age_score

    @property
    def is_high_risk(self) -> bool:
        return self.total >= HIGH_RISK_THRESHOLD


def assess(patient: dict[str, Any]) -> Assessment:
    parsed = {
        "blood_pressure": parse_blood_pressure(patient.get("blood_pressure")),
        "temperature": parse_temperature(patient.get("temperature")),
        "age": parse_age(patient.get("age")),
    }
    temperature = parsed["temperature"]
    return Assessment(
        patient_id=patient["patient_id"],
        bp_score=score_blood_pressure(parsed["blood_pressure"]),
        temperature_score=score_temperature(temperature),
        age_score=score_age(parsed["age"]),
        has_fever=temperature is not None and temperature >= FEVER_THRESHOLD,
        invalid_fields=tuple(name for name, value in parsed.items() if value is None),
    )


def build_alerts(patients: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Return the three alert lists in the shape the submit endpoint expects."""
    results = sorted((assess(p) for p in patients), key=lambda a: a.patient_id)
    return {
        "high_risk_patients": [a.patient_id for a in results if a.is_high_risk],
        "fever_patients": [a.patient_id for a in results if a.has_fever],
        "data_quality_issues": [a.patient_id for a in results if a.invalid_fields],
    }
