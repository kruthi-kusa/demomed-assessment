# DemoMed patient risk scoring

Fetches patients from the DemoMed assessment API, scores each one for blood
pressure, temperature and age, and produces three alert lists: high risk, fever
and data quality issues.

## Run it

Needs Python 3.10+.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env                  
set -a; source .env; set +a

python -m pytest              # no network or key needed
python -m demomed analyze     # read-only: prints every score, saves output/report.json
python -m demomed submit      # shows the saved report, asks, then uses 1 of 3 attempts
```

## Structure

| File | Job |
| --- | --- |
| `demomed/scoring.py` | Parsing and scoring rules. Pure functions, no I/O. |
| `demomed/client.py` | Retries, pagination, response validation, submission. |
| `demomed/__main__.py` | The `analyze` and `submit` commands. |
| `tests/fake_api.py` | Local HTTP server that fails on a script. |

## Decisions

**Never report on partial data.** A missing page would silently drop patients
from the alerts. Unusable pages are refetched, and the run fails if the number of
unique patients doesn't match the total the API reports. If the API never reports
a total, the run continues with a warning.

**Fetch twice by default.** The brief says fields are occasionally missing. If
that varies between requests, a single fetch could flag the wrong patients. No
report is saved unless both fetches produce the same lists.

**Submission is cautious.** `submit` sends the exact report that was reviewed. It
retries a 429, but not a 5xx or dropped connection, since either may already have
used an attempt.

**One definition of invalid.** A parser returns `None` for a bad value. That one
result gives both the 0 score and the data quality flag.

### Where the brief was ambiguous

| Case | Choice |
| --- | --- |
| Numeric strings, such as `"45"` | Valid. The brief only rules out non-numeric strings. |
| `"150/"` | Scores 0, although 150 alone would be Stage 2, as the brief specifies. |
| 99.55°F, between two bands | Normal. Fever starts at exactly 99.6. |
| Negative age, zero or negative BP or temperature | Invalid. |
| Implausible but numeric, such as age 200 | Accepted. The brief gives no limits. |
| Unlisted response formats | Accepts `data`, `patients` or a bare list. Anything else is refetched. |

## How I verified this

**Automated tests** cover every scoring boundary, mixed blood pressure stages,
all the invalid examples from the brief, pagination, 429 and 5xx retries,
malformed responses, and submission safety. The client tests use a real local
HTTP server.

**Testing the tests.** 25 deliberate bugs were introduced one at a time, such as
`>=` changed to `>`, the total check removed, and 429 no longer retried. The
suite caught all 25.

**Checked by hand**

- TODO: patients whose scores you worked out yourself and compared with `analyze`
- TODO: whether the data quality list matches the odd values in the printed table
- TODO: what the live API did (retries seen, response formats, whether fetches agreed)
- TODO: submission result

**What I would test next**

- Replay recorded live responses, so the tests use the API's real odd formats.
- Check plausibility limits with a domain expert, such as a temperature entered in Celsius.
- Property-based tests for the parsers.

## AI usage

**Tool:** Claude (Anthropic). It wrote the code, the tests and a draft of this
README from the assessment brief, and ran the deliberate-bug check above.

**What it got wrong:** in the first version, if `analyze` failed partway through a
fetch, the report from an earlier run stayed on disk, and `submit` would have
sent it. All 110 tests passed at that point. The AI found the problem while
re-reading its own code. It added a test that reproduced the bug, then changed
`analyze` to delete the old report before fetching.

TODO: what you reviewed, questioned or changed yourself.
