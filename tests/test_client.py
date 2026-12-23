import pytest
import requests

from demomed.client import ApiError, DemoMedClient

from .fake_api import FakeApi, make_patients

ALERTS = {"high_risk_patients": ["A"], "fever_patients": [], "data_quality_issues": []}


def client_for(api, **kwargs):
    sleeps = []
    client = DemoMedClient("test-key", api.url, sleep=sleeps.append, **kwargs)
    return client, sleeps


def test_fetches_every_page_with_the_api_key():
    with FakeApi(make_patients(50)) as api:
        client, sleeps = client_for(api)
        assert client.fetch_all_patients() == api.patients
        assert api.pages == [1, 2, 3]
        assert set(api.keys) == {"test-key"}
        assert sleeps == []


@pytest.mark.parametrize("fault", [
    429, 500, 503, "not_json", "error_in_200", "null_data", "empty_page", "missing_id",
])
def test_bad_response_is_retried_without_losing_patients(fault):
    with FakeApi(make_patients(50), faults={1: fault}) as api:
        client, sleeps = client_for(api)
        assert client.fetch_all_patients() == api.patients
        assert api.pages == [1, 2, 2, 3]
        assert len(sleeps) == 1


@pytest.mark.parametrize("shape", ["patients_key", "bare_list", "no_pagination"])
@pytest.mark.parametrize("position", [0, 1, 2])
def test_alternative_shapes_are_accepted_on_any_page(shape, position):
    with FakeApi(make_patients(50), faults={position: shape}) as api:
        client, _ = client_for(api)
        assert client.fetch_all_patients() == api.patients


def test_no_pagination_at_all_reads_until_an_empty_page():
    faults = dict.fromkeys(range(10), "no_pagination")
    with FakeApi(make_patients(40), faults=faults) as api:
        client, _ = client_for(api)
        assert client.fetch_all_patients() == api.patients
        assert api.pages == [1, 2, 3]


def test_short_page_raises_instead_of_returning_partial_data():
    with FakeApi(make_patients(50), faults={1: "short_page"}) as api:
        client, _ = client_for(api)
        with pytest.raises(ApiError, match="49 unique patients, API reported 50"):
            client.fetch_all_patients()


def test_retry_after_is_honoured():
    with FakeApi(make_patients(5), faults={0: 429}) as api:
        client, sleeps = client_for(api)
        client.fetch_all_patients()
        assert sleeps == [7]


def test_backoff_grows_then_gives_up():
    with FakeApi(make_patients(5), faults=dict.fromkeys(range(10), 503)) as api:
        client, sleeps = client_for(api, max_attempts=4)
        with pytest.raises(ApiError, match="gave up after 4 attempts: HTTP 503"):
            client.fetch_all_patients()
        assert len(api.pages) == 4
        assert 0.5 <= sleeps[0] <= 1 <= sleeps[1] <= 2 <= sleeps[2] <= 4


def test_bad_key_fails_immediately():
    with FakeApi(make_patients(5), faults={0: 401}) as api:
        client, _ = client_for(api)
        with pytest.raises(ApiError, match="401"):
            client.fetch_all_patients()
        assert len(api.pages) == 1


class DroppedConnection:
    def __init__(self):
        self.calls = 0

    def request(self, *args, **kwargs):
        self.calls += 1
        raise requests.ConnectionError


def test_dropped_connection_is_retried_for_reads_but_not_submissions():
    session = DroppedConnection()
    client = DemoMedClient("k", session=session, max_attempts=3, sleep=lambda _: None)
    with pytest.raises(ApiError):
        client.fetch_all_patients()
    assert session.calls == 3
    with pytest.raises(ApiError):
        client.submit(ALERTS)
    assert session.calls == 4


def test_submit_retries_429_only():
    with FakeApi([], submit_statuses=[429, 200]) as api:
        client, _ = client_for(api)
        assert client.submit(ALERTS) == {"success": True}
        assert api.submissions == [ALERTS, ALERTS]


def test_submit_does_not_risk_a_second_attempt_after_a_500():
    with FakeApi([], submit_statuses=[500, 200]) as api:
        client, _ = client_for(api)
        with pytest.raises(ApiError, match="500"):
            client.submit(ALERTS)
        assert len(api.submissions) == 1
