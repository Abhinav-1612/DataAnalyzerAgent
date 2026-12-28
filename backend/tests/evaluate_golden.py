"""Evaluate the checked-in synthetic insurance fixture through the authenticated API."""

from argparse import ArgumentParser
from collections import defaultdict
from datetime import datetime, timezone
import json
from math import ceil
from pathlib import Path
from platform import python_version, system
from secrets import token_hex
from statistics import median
from time import perf_counter

from tests.evaluate_analytics import FIXTURES, isolated_client, same_numbers


def _chart(case: dict, result: dict) -> bool:
    expected = case["chart"]
    figure = result.get("chart")
    if expected is None:
        return figure is None and not result.get("chart_data")
    if (not figure or figure["kind"] != expected["kind"]
            or not figure.get("config", {}).get("responsive")
            or figure["data"] != result.get("chart_data") or len(figure["data"]) != 1):
        return False
    trace = figure["data"][0]
    value_field = {"indicator": "value", "pie": "values", "horizontal_bar": "x"}.get(figure["kind"], "y")
    values = trace.get(value_field)
    if figure["kind"] == "indicator":
        values = [values]
    label_field = {"pie": "labels", "donut": "labels", "horizontal_bar": "y", "bar": "x"}.get(figure["kind"])
    if label_field and "groups" in case and trace.get(label_field) != [str(group) for group in case["groups"]]:
        return False
    return isinstance(values, list) and same_numbers(values, expected["values"])


def _checks(case: dict, result: dict) -> dict[str, bool]:
    plan = result.get("plan") or {}
    rows = result.get("results", [])
    checks = {"Response status": result.get("status") == case.get("status", "completed")}
    for key, label in [("operation", "Operation"), ("metric", "Metric column"), ("aggregation", "Aggregation")]:
        if key in case:
            checks[label] = plan.get(key) == case[key]
    if "kind" in case:
        checks["Result kind"] = result.get("result_kind") == case["kind"]
    if "expected_answer" in case:
        checks["Answer"] = result.get("answer") == case["expected_answer"]
    if "summary_columns" in case:
        by_column = {row["column"]: row for row in rows}
        checks["Summary statistics"] = all(
            same_numbers([by_column.get(name, {}).get(key) for key in expected], list(expected.values()))
            for name, expected in case["summary_columns"].items()
        )
    if "version" in case:
        checks["Dataset version"] = result.get("dataset_version") == case["version"]
    if "groups" in case:
        groups = [row.get("column") if case.get("kind") == "column_list" or case.get("operation") == "missingness"
                  else (row.get("groups") or [None])[0] for row in rows]
        checks["Labels and order"] = groups == case["groups"]
    if "values" in case:
        field = "missing_percentage" if case.get("operation") == "missingness" else "value"
        checks["Numerical values"] = same_numbers([row.get(field) for row in rows], case["values"])
        checks["Independent validation"] = (result.get("validation") or {}).get("passed") is True
        checks["Answer and definition"] = bool(result.get("answer") and result.get("metric_definition"))
    for key, field in [("observations", "observations"), ("denominators", "denominator")]:
        if key in case:
            checks[key.capitalize()] = [row.get(field) for row in rows] == case[key]
    if "no_rows" in case:
        checks["Safe clarification"] = not rows and result.get("validation") is None and bool(result.get("answer"))
    if "chart_note_contains" in case:
        checks["Fallback explanation"] = case["chart_note_contains"] in (result.get("chart_note") or "")
    checks["Chart"] = _chart(case, result)
    return checks


def _profile_checks(client, url, expected: dict, *, prefix: str) -> dict[str, bool]:
    response = client.get(url + "/profile")
    response.raise_for_status()
    profile = response.json()["profile"]
    return {f"{prefix} {key}": profile.get(key) == value for key, value in expected.items()}


def measure(fixtures: dict):
    outcomes = []
    preparation = {}
    with isolated_client() as client:
        credentials = {"email": f"golden-{token_hex(8)}@example.test", "password": token_hex(20)}
        registration = client.post("/api/auth/register?transport=bearer", json=credentials)
        registration.raise_for_status()
        client.headers["Authorization"] = "Bearer " + registration.json()["access_token"]
        source = (FIXTURES / "golden_insurance.csv").read_bytes()
        upload = client.post("/api/datasets/upload", files={"file": ("golden_insurance.csv", source)})
        upload.raise_for_status()
        url = "/api/datasets/" + upload.json()["dataset_id"]
        preparation.update(_profile_checks(client, url, fixtures["profile"], prefix="Uploaded"))
        previous = {}
        for case in fixtures["cases"]:
            if case.get("version") == 2 and not any(key.startswith("Cleaned ") for key in preparation):
                cleaning = {"operations": [{"action": "remove_duplicates"}]}
                preview = client.post(url + "/cleaning/preview", json=cleaning)
                preview.raise_for_status()
                approved = client.post(url + "/cleaning/apply", json={
                    **cleaning, "approved": True, "preview_token": preview.json()["preview_token"],
                })
                approved.raise_for_status()
                preparation["Cleaned version"] = approved.json()["version"] == 2
                preparation.update(_profile_checks(client, url, fixtures["cleaned_profile"], prefix="Cleaned"))
            payload = {"question": case["question"], "use_ai": False}
            if "visualization" in case:
                payload["visualization"] = case["visualization"]
            if "conversation_from" in case:
                payload["conversation_id"] = previous.get(case["conversation_from"])
            started = perf_counter()
            response = client.post(url + "/analytics", json=payload)
            elapsed = (perf_counter() - started) * 1000
            if response.is_success:
                result = response.json()
                previous[case["id"]] = result.get("conversation_id")
                checks = _checks(case, result)
                if "conversation_from" in case:
                    checks["Conversation reused"] = bool(payload["conversation_id"]) and result.get("conversation_id") == payload["conversation_id"]
                status = result["status"]
                answer = result.get("answer", "")
            else:
                checks = {"Response status": False}
                status = f"HTTP {response.status_code}"
                answer = ""
            outcomes.append((case, status, elapsed, checks, answer))
    return preparation, outcomes


def report(preparation: dict, outcomes: list) -> str:
    dimensions = defaultdict(list)
    for _, _, _, checks, _ in outcomes:
        for name, passed in checks.items():
            dimensions[name].append(passed)
    complete = sum(all(checks.values()) for _, _, _, checks, _ in outcomes)
    latency = sorted(elapsed for _, _, elapsed, _, _ in outcomes)
    lines = [
        "# Golden insurance evaluation", "",
        f"Recorded {datetime.now(timezone.utc).date().isoformat()} on {system()} with Python {python_version()}.", "",
        "The synthetic CSV and expected answers are checked into the repository. The run used an isolated SQLite API via FastAPI TestClient with Groq disabled. Each latency includes authentication, planning, calculation, chart generation, and validation for one API request. Upload and cleaning requests are excluded from latency.", "",
        "| Metric | Result |", "| --- | --- |",
        f"| Cases with all expected checks passing | {complete}/{len(outcomes)} ({100 * complete / len(outcomes):.1f}%) |",
        f"| Upload and cleaning checks | {sum(preparation.values())}/{len(preparation)} |",
        f"| Median latency | {median(latency):.1f} ms |",
        f"| p95 latency, nearest rank | {latency[ceil(.95 * len(latency)) - 1]:.1f} ms |",
    ]
    lines.extend(f"| {name} | {sum(checks)}/{len(checks)} |" for name, checks in dimensions.items())
    lines.extend(["", "## Per-case results", "", "| Case | API status | Failed checks | ms |", "| --- | --- | --- | --- |"])
    for case, status, elapsed, checks, _ in outcomes:
        failed = ", ".join(key for key, passed in checks.items() if not passed) or "—"
        lines.append(f"| {case['id']} | {status} | {failed} | {elapsed:.1f} |")
    failures = [case["id"] + " — " + answer for case, _, _, checks, answer in outcomes if not all(checks.values())]
    failures += [name for name, passed in preparation.items() if not passed]
    if failures:
        lines.extend(["", "## Failed responses or preparation checks", "", *("- " + item for item in failures)])
    return "\n".join([*lines, ""])


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    fixtures = json.loads((FIXTURES / "golden_insurance_cases.json").read_text(encoding="utf-8"))
    preparation, outcomes = measure(fixtures)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(report(preparation, outcomes), encoding="utf-8", newline="\n")
    failures = sum(not all(checks.values()) for _, _, _, checks, _ in outcomes)
    print(f"Golden evaluation recorded {len(outcomes)} cases. {failures} failed a check.")
    return int(bool(failures or not all(preparation.values())))


if __name__ == "__main__":
    raise SystemExit(main())
