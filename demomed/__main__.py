"""Command line: `analyze` is read-only, `submit` spends one of three attempts."""

import argparse
import json
import logging
import os
import sys
from pathlib import Path

from .client import BASE_URL, ApiError, DemoMedClient
from .scoring import assess, build_alerts

OUTPUT = Path("output")


def analyze(client: DemoMedClient, fetches: int) -> int:
    report = OUTPUT / "report.json"
    report.unlink(missing_ok=True)  # a failed run must not leave an old report

    runs = [client.fetch_all_patients() for _ in range(fetches)]
    reports = [build_alerts(patients) for patients in runs]
    patients, alerts = runs[0], reports[0]

    print(f"{'patient':<12}{'bp':>12}{'temp':>12}{'age':>14}  score  invalid")
    for patient in sorted(patients, key=lambda p: p["patient_id"]):
        a = assess(patient)
        print(
            f"{a.patient_id:<12}"
            f"{patient.get('blood_pressure')!s:>12}"
            f"{patient.get('temperature')!s:>12}"
            f"{patient.get('age')!s:>14}"
            f"  {a.bp_score}+{a.temperature_score}+{a.age_score}={a.total}"
            f"  {', '.join(a.invalid_fields)}"
        )
    print(f"\n{len(patients)} patients")
    for name, ids in alerts.items():
        print(f"{name} ({len(ids)}): {', '.join(ids)}")

    OUTPUT.mkdir(exist_ok=True)
    (OUTPUT / "patients.json").write_text(json.dumps(patients, indent=2))
    if any(other != alerts for other in reports[1:]):
        print("\nFetches disagree, so no report was saved. Differences:")
        for name in alerts:
            sets = [set(r[name]) for r in reports]
            unstable = set.union(*sets) - set.intersection(*sets)
            if unstable:
                print(f"  {name}: {', '.join(sorted(unstable))}")
        return 1
    report.write_text(json.dumps(alerts, indent=2))
    print(f"\n{fetches} fetch(es) agree. Saved {report}")
    return 0


def submit(client: DemoMedClient) -> int:
    """Send exactly the saved report that was reviewed, never a fresh fetch."""
    report = OUTPUT / "report.json"
    if not report.exists():
        print("No saved report. Run `analyze` first.", file=sys.stderr)
        return 1
    alerts = json.loads(report.read_text())
    print(json.dumps(alerts, indent=2))
    if input("Submit this? It uses 1 of 3 attempts. Type 'yes': ").strip() != "yes":
        print("Not submitted.")
        return 1
    result = client.submit(alerts)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="demomed")
    commands = parser.add_subparsers(dest="command", required=True)
    analyze_parser = commands.add_parser("analyze", help="fetch, score, save report")
    analyze_parser.add_argument(
        "--fetches", type=int, default=2, choices=range(1, 6),
        help="full fetches that must agree before a report is saved (default 2)",
    )
    commands.add_parser("submit", help="submit the saved report")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    api_key = os.environ.get("DEMOMED_API_KEY", "").strip()
    if not api_key:
        print("Set DEMOMED_API_KEY first (see README).", file=sys.stderr)
        return 2
    client = DemoMedClient(api_key, os.environ.get("DEMOMED_BASE_URL", BASE_URL))
    try:
        return submit(client) if args.command == "submit" else analyze(
            client, args.fetches
        )
    except ApiError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
