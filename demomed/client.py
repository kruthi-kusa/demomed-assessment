"""HTTP client for the DemoMed API: retries, pagination, response validation."""

import logging
import random
import time
from typing import Any, Callable

import requests

log = logging.getLogger(__name__)

BASE_URL = "https://assessment.ksensetech.com/api"
PAGE_SIZE = 20  # API maximum: fewer requests means fewer rate limits
MAX_PAGES = 100  # guard against pagination that never ends
RETRYABLE_STATUSES = {429, 500, 502, 503, 504}


class ApiError(Exception):
    """The API could not give us a trustworthy answer."""


class DemoMedClient:
    def __init__(
        self,
        api_key: str,
        base_url: str = BASE_URL,
        *,
        session: requests.Session | None = None,
        max_attempts: int = 8,
        base_delay: float = 1.0,
        max_delay: float = 60.0,
        timeout: float = 15.0,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self._session = session or requests.Session()
        self._headers = {"x-api-key": api_key}
        self._base_url = base_url.rstrip("/")
        self._max_attempts = max_attempts
        self._base_delay = base_delay
        self._max_delay = max_delay
        self._timeout = timeout
        self._sleep = sleep

    def fetch_all_patients(self) -> list[dict[str, Any]]:
        """Fetch every page, or raise. Never returns a silently partial list."""
        patients: dict[str, dict[str, Any]] = {}
        expected_total: int | None = None
        total_pages: int | None = None

        for page in range(1, MAX_PAGES + 1):
            # An empty page is only believable if we don't know more are due.
            more_expected = page == 1 or (
                total_pages is not None and page <= total_pages
            )
            rows, info = self._fetch_page(page, allow_empty=not more_expected)
            expected_total = _as_int(info.get("total")) or expected_total
            total_pages = _as_int(info.get("totalPages")) or total_pages

            for row in rows:
                patient_id = row["patient_id"]
                if patient_id in patients and patients[patient_id] != row:
                    log.warning("Conflicting duplicate %s; keeping first", patient_id)
                patients.setdefault(patient_id, row)

            if total_pages is not None:
                done = page >= total_pages
            else:
                # Without a page count, trust hasNext=false or an empty page.
                done = info.get("hasNext") is False or not rows
            if done:
                break
        else:
            raise ApiError(f"Pagination did not end after {MAX_PAGES} pages")

        if expected_total is None:
            log.warning("API never reported a total; completeness is unverified")
        elif len(patients) != expected_total:
            raise ApiError(
                f"Got {len(patients)} unique patients, API reported {expected_total}"
            )
        return list(patients.values())

    def submit(self, alerts: dict[str, list[str]]) -> dict[str, Any]:
        """Submit once. Attempts are limited, so an ambiguous failure (5xx or a
        dropped connection) is raised, not retried: it may have been counted.
        A 429 means the request was turned away, so that one is safe to retry.
        """
        response = self._request(
            "POST", "/submit-assessment", retry_statuses={429},
            retry_connection=False, json=alerts,
        )
        try:
            return response.json()
        except ValueError as error:
            raise ApiError("Submitted, but the response was not JSON") from error

    def _fetch_page(self, page: int, *, allow_empty: bool):
        def validate(response: requests.Response):
            return _parse_page(response.json(), allow_empty=allow_empty)

        return self._request(
            "GET", "/patients", validate=validate,
            params={"page": page, "limit": PAGE_SIZE},
        )

    def _request(
        self,
        method: str,
        path: str,
        *,
        retry_statuses: set[int] = RETRYABLE_STATUSES,
        retry_connection: bool = True,
        validate: Callable[[requests.Response], Any] | None = None,
        **kwargs: Any,
    ) -> Any:
        problem = ""
        for attempt in range(1, self._max_attempts + 1):
            retry_after = None
            try:
                response = self._session.request(
                    method, self._base_url + path,
                    headers=self._headers, timeout=self._timeout, **kwargs,
                )
            except (requests.ConnectionError, requests.Timeout) as error:
                problem = type(error).__name__
                if not retry_connection:
                    raise ApiError(f"{method} {path}: {problem}") from error
            else:
                if response.ok:
                    if validate is None:
                        return response
                    try:
                        return validate(response)
                    except ValueError as error:  # includes JSON decode errors
                        problem = f"unusable response ({error})"
                else:
                    problem = f"HTTP {response.status_code}"
                    if response.status_code not in retry_statuses:
                        raise ApiError(f"{method} {path}: {problem}")
                    retry_after = _as_int(response.headers.get("Retry-After"))

            if attempt < self._max_attempts:
                delay = self._delay(attempt, retry_after)
                log.info("%s %s: %s; retrying in %.1fs", method, path, problem, delay)
                self._sleep(delay)
        raise ApiError(
            f"{method} {path}: gave up after {self._max_attempts} attempts: {problem}"
        )

    def _delay(self, attempt: int, retry_after: int | None) -> float:
        """Exponential backoff with jitter, never shorter than Retry-After."""
        backoff = self._base_delay * 2 ** (attempt - 1) * random.uniform(0.5, 1.0)
        return min(max(backoff, retry_after or 0), self._max_delay)


def _parse_page(body: Any, *, allow_empty: bool):
    """Return (rows, pagination) or raise ValueError so the page is refetched.

    The documented envelope is {"data": [...]}. The brief warns about "different
    formats" without listing them, so {"patients": [...]} and a bare list are
    accepted too. Anything else is an error, never an empty page.
    """
    info: Any = {}
    if isinstance(body, list):
        rows = body
    elif isinstance(body, dict):
        rows = body.get("data", body.get("patients"))
        info = body.get("pagination")
    else:
        rows = None
    if not isinstance(rows, list):
        raise ValueError("no patient list in body")
    if not rows and not allow_empty:
        raise ValueError("empty page where patients were expected")
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("patient record is not an object")
        patient_id = row.get("patient_id")
        if not isinstance(patient_id, str) or not patient_id.strip():
            raise ValueError("patient record has no patient_id")
    return rows, info if isinstance(info, dict) else {}


def _as_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
