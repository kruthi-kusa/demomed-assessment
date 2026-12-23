import pytest

from demomed.scoring import (
    assess, build_alerts, parse_age, parse_blood_pressure, parse_temperature,
    score_age, score_blood_pressure, score_temperature,
)


def patient(**overrides):
    healthy = {
        "patient_id": "P1", "blood_pressure": "110/70", "temperature": 98.6, "age": 30,
    }
    return healthy | overrides


@pytest.mark.parametrize("reading, points", [
    ("119/79", 0),
    ("120/79", 1), ("129/79", 1),
    ("130/79", 2), ("139/79", 2), ("119/80", 2), ("119/89", 2),
    ("140/79", 3), ("119/90", 3), ("180/120", 3),
])
def test_blood_pressure_boundaries(reading, points):
    assert score_blood_pressure(parse_blood_pressure(reading)) == points


@pytest.mark.parametrize("reading, points", [
    ("125/85", 2),  # elevated systolic, stage 1 diastolic
    ("118/95", 3),  # normal systolic, stage 2 diastolic
    ("135/92", 3),  # stage 1 systolic, stage 2 diastolic
    ("145/70", 3),  # stage 2 systolic, normal diastolic
    ("132/75", 2),  # stage 1 systolic, normal diastolic
])
def test_mixed_stages_use_the_higher_one(reading, points):
    assert score_blood_pressure(parse_blood_pressure(reading)) == points


@pytest.mark.parametrize("temperature, points, fever", [
    (98.6, 0, False), (99.5, 0, False),
    (99.6, 1, True), (100.9, 1, True),
    (101.0, 2, True), (104, 2, True),
    # The bands have gaps at one decimal place; the lower band extends upward.
    (99.55, 0, False), (100.95, 1, True),
])
def test_temperature_boundaries(temperature, points, fever):
    assert score_temperature(parse_temperature(temperature)) == points
    assert assess(patient(temperature=temperature)).has_fever is fever


@pytest.mark.parametrize("age, points", [(0, 0), (39, 0), (40, 1), (65, 1), (66, 2)])
def test_age_boundaries(age, points):
    assert score_age(parse_age(age)) == points


JUNK = [None, "", "   ", "N/A", "INVALID", True, [], {}, float("nan"), float("inf")]


@pytest.mark.parametrize("field, value", [
    *[("blood_pressure", v) for v in
      [*JUNK, "150/", "/90", "/", "150", "120/80/70", "abc/80", "120/abc", "0/0", 120]],
    *[("temperature", v) for v in [*JUNK, "TEMP_ERROR", "invalid", "98.6F", 0]],
    *[("age", v) for v in [*JUNK, "fifty-three", "unknown", -1]],
])
def test_invalid_values_score_zero_and_are_reported(field, value):
    # Other fields are healthy, so any point would have to come from the bad one.
    result = assess(patient(**{field: value}))
    assert result.total == 0
    assert result.invalid_fields == (field,)


@pytest.mark.parametrize("field", ["blood_pressure", "temperature", "age"])
def test_absent_field_is_reported(field):
    record = patient()
    del record[field]
    assert assess(record).invalid_fields == (field,)


def test_numeric_strings_are_valid():
    result = assess(patient(blood_pressure=" 142 / 88 ", temperature="101.2", age="70"))
    assert (result.total, result.invalid_fields) == (7, ())


@pytest.mark.parametrize("fields, total, high", [
    ({"blood_pressure": "140/90"}, 3, False),
    ({"blood_pressure": "140/90", "age": 40}, 4, True),
])
def test_high_risk_starts_at_four(fields, total, high):
    result = assess(patient(**fields))
    assert (result.total, result.is_high_risk) == (total, high)


def test_patient_can_be_on_every_list():
    alerts = build_alerts([
        patient(patient_id="B"),
        patient(patient_id="A", blood_pressure="150/95", temperature=102, age="unknown"),
    ])
    assert alerts == {
        "high_risk_patients": ["A"],
        "fever_patients": ["A"],
        "data_quality_issues": ["A"],
    }
