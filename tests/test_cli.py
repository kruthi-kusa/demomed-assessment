import json

import pytest

from demomed.__main__ import main

from .fake_api import FakeApi, make_patients


@pytest.fixture
def run(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DEMOMED_API_KEY", "test-key")

    def _run(api, *args, answer="no"):
        monkeypatch.setenv("DEMOMED_BASE_URL", api.url)
        monkeypatch.setattr("builtins.input", lambda _: answer)
        return main(list(args))

    return _run


def test_submit_sends_the_reviewed_report_only_after_yes(run, tmp_path):
    patients = make_patients(3)
    patients[0].update(blood_pressure="150/", temperature=100)
    patients[1].update(blood_pressure="150/95")
    with FakeApi(patients) as api:
        assert run(api, "submit") == 1  # nothing analyzed yet
        assert run(api, "analyze") == 0
        saved = json.loads((tmp_path / "output/report.json").read_text())
        assert saved == {
            "high_risk_patients": ["DEMO002"],
            "fever_patients": ["DEMO001"],
            "data_quality_issues": ["DEMO001"],
        }
        assert run(api, "submit", answer="y") == 1
        assert api.submissions == []
        assert run(api, "submit", answer="yes") == 0
        assert api.submissions == [saved]


def test_disagreeing_fetches_leave_no_report(run, tmp_path, capsys):
    with FakeApi(make_patients(3)) as api:
        assert run(api, "analyze") == 0
        original = api.page_response

        def drop_age_on_last_fetch(page, limit, fault):
            if len(api.pages) == 4:
                api.patients = [dict(api.patients[0], age=None), *api.patients[1:]]
            return original(page, limit, fault)

        api.page_response = drop_age_on_last_fetch
        assert run(api, "analyze") == 1
    assert "data_quality_issues: DEMO001" in capsys.readouterr().out
    assert not (tmp_path / "output/report.json").exists()


def test_missing_key_is_a_clear_error(monkeypatch, capsys):
    monkeypatch.delenv("DEMOMED_API_KEY", raising=False)
    assert main(["analyze"]) == 2
    assert "DEMOMED_API_KEY" in capsys.readouterr().err


def test_failed_fetch_does_not_leave_an_old_report_to_submit(run, tmp_path):
    with FakeApi(make_patients(3)) as api:
        assert run(api, "analyze") == 0
        api.faults = {len(api.pages): 401}
        assert run(api, "analyze") == 1
    assert not (tmp_path / "output/report.json").exists()
