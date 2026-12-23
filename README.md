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
| Numeric strings, such as `"45"` | Valid. The brief only rules out non-numeric strings. |
| `"150/"` | Scores 0, although 150 alone would be Stage 2, as the brief specifies. |
| 99.55°F, between two bands | Normal. Fever starts at exactly 99.6. |
| Negative age, zero or negative BP or temperature | Invalid. |
| Implausible but numeric, such as age 200 | Accepted. The brief gives no limits. |
| Unlisted response formats | Accepts `data`, `patients` or a bare list. Anything else is refetched. |

I compared these patients from the live run with the rules in the brief
(points are BP + temperature + age):

| Patient | BP, temp, age | Score | Point checked |
| DEMO001 | 120/80, 98.6, 45 | 2+0+1 = 3 | Diastolic 80 is Stage 1 |
| DEMO021 | 125/80, 101.5, 35 | 2+2+0 = 4 | Just reaches high risk |
| DEMO023 | 150/, 99.7, 54 | 0+1+1 = 2 | Incomplete BP, still a fever |
| DEMO037 | 120/78, 104.1, 39 | 1+2+0 = 3 | Age just under 40 |
| DEMO043 | 156/94, 99, fifty-three | 3+0+0 = 3 | Written-out age is invalid |

Edge cases tried in the automated tests:
- Blood pressure on each side of every stage, and mixed stages such as 118/95.
- Temperatures 99.5, 99.6, 100.9 and 101.0, and ages 39, 40, 65 and 66.
- Bad values: `150/`, `/90`, `N/A`, `TEMP_ERROR`, `fifty-three`, empty and null.
- API failures: 429, 500, 503, non-JSON replies, empty pages and a wrong key.

All 111 tests pass. The live run recovered from a 503 and several 429s, returned
47 patients, and two fetches agreed: 20 high risk, 9 fever, 8 data quality.

What I would test next:
- Save real API responses and replay them in tests.
- Confirm sensible limits for values such as age 200 or a Celsius temperature.
- Add property-based tests for the parsers.

Save real API responses and replay them in tests.
Ask someone clinical about sensible limits, such as a temperature in Celsius.
Add property-based tests for the parsers.
AI usage

I used Claude (Anthropic). It wrote the code, the tests and the first draft of this README from the brief, and helped me set up and run the project.

Something it got wrong: in its first version, a failed analyze left the previous report on disk, so submit could have sent old results. All 110 tests at the time still passed. Claude caught it on rereading the code, added a test, and made analyze delete the old report before fetching.

