"""Record grounded analytical checks and end-to-end request latency."""

from argparse import ArgumentParser
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from math import ceil, isclose
from pathlib import Path
from platform import python_version, system
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.datasets import get_storage_root
from app.config import Settings, settings
from app.core.llm.factory import get_llm_provider
from app.core.llm.groq_provider import GroqProvider
from app.database.base import Base
from app.database.session import get_db
from app.main import app
from app.services.ai_tasks import AITasks, get_ai_tasks
from tests.test_natural_analytics import CASES, FIXTURES


@dataclass(frozen=True)
class Case:
    question: str
    operation: str
    metric: str
    values: list
    labels: list
    observations: list
    dataset: str = "Climate"
    clarification_fragment: str = ""
    followup: bool = False


QUESTIONS = [
    *(Case(*case) for case in CASES),
    Case("What is the total revenue?", "aggregate", "revenue", [350], [], [3], "Sales"),
    Case("Which region has the highest total revenue?", "group_aggregate", "revenue", [150], ["North"], [1], "Sales"),
    Case("How many distinct regions?", "aggregate", "region", [3], [], [3], "Sales"),
    Case("Show the top 2 countries by average rainfall", "group_aggregate", "Rainfall_mm", [80, 35], ["Cedar", "Boreal"], [4, 4]),
    Case("Now compare their rainfall", "group_aggregate", "Rainfall_mm", [35, 80], ["Boreal", "Cedar"], [4, 4], followup=True),
    Case("What is the drought rate?", "clarify", "", [], [], [], "Severity only", "continuous severity"),
    Case("Forecast drought in 2030", "clarify", "", [], [], [], "Severity only"),
    Case("Show the top 10", "clarify", "", [], [], []),
    Case("Compare their drought index", "clarify", "", [], [], [], "Severity only"),
]


@contextmanager
def isolated_client():
    with TemporaryDirectory(prefix="insightforge-eval-") as temporary:
        root = Path(temporary)
        engine = create_engine("sqlite:///" + (root / "evaluation.db").as_posix(), connect_args={"check_same_thread": False})
        Base.metadata.create_all(engine)
        storage = root / "storage"

        def database():
            with Session(engine) as db:
                yield db

        provider = GroqProvider(Settings(_env_file=None, groq_api_key=""))
        tasks = AITasks(provider)
        try:
            with (
                patch.object(settings, "storage_dir", storage),
                patch.object(settings, "auth_allow_registration", True),
                patch("app.main.initialize_database"),
                patch.dict(app.dependency_overrides, {
                    get_db: database,
                    get_storage_root: lambda: storage,
                    get_llm_provider: lambda: provider,
                    get_ai_tasks: lambda: tasks,
                }),
                TestClient(app) as client,
            ):
                yield client
        finally:
            engine.dispose()


def same_numbers(actual: list, expected: list) -> bool:
    return len(actual) == len(expected) and all(
        isinstance(value, (int, float)) and isclose(value, target, rel_tol=1e-8, abs_tol=1e-8)
        for value, target in zip(actual, expected)
    )


def chart_matches(case: Case, result: dict) -> bool:
    chart = result.get("chart")
    if not chart or chart.get("data") != result.get("chart_data") or not chart.get("config", {}).get("responsive"):
        return False
    kind = chart["kind"]
    trace = chart["data"][0]
    if case.operation == "correlation":
        rainfall = [10, 20, 30, 40, 20, 30, 40, 50, 30, 40, 50, 200]
        yields = [1, 2, 3, 4, 2, 3, 4, 5, 3, 4, 5, 20]
        x, y = (rainfall, yields) if case.metric == "Rainfall_mm" else (yields, rainfall)
        return kind == "scatter" and trace["x"] == x[:10] and trace["y"] == y[:10]
    if case.operation == "aggregate":
        return kind == "indicator" and same_numbers([trace["value"]], case.values)
    if case.operation == "outliers":
        return kind == "scatter" and trace["x"] == [11] and same_numbers(trace["y"], case.values)
    if case.operation == "distribution":
        return kind == "histogram" and same_numbers(trace["y"], case.values) and len(trace["x"]) == 4
    if case.operation == "time_series":
        return kind == "time_series" and trace["x"] == case.labels and same_numbers(trace["y"], case.values)
    labels, values = (trace["y"], trace["x"]) if kind == "horizontal_bar" else (trace["x"], trace["y"])
    return kind in {"bar", "horizontal_bar"} and labels == case.labels and same_numbers(values, case.values)


def explanation_matches(case: Case, result: dict) -> bool:
    answer, definition = result.get("answer", ""), result.get("metric_definition", "")
    rows = result.get("results", [])
    if not answer or not definition or not rows:
        return False
    if case.operation == "distribution":
        return case.metric in answer and "12 values" in answer and "contains 11" in answer and "Equal-width" in definition
    if case.operation == "correlation":
        return ("Pearson" in answer and "12 paired rows" in answer and " is 1 " in answer
                and "Correlation does not establish causation." in result.get("limitations", [])
                and "The scatter chart shows only the returned subset of paired rows." in result.get("limitations", []))
    if case.operation == "outliers":
        return ("1 potential outliers" in answer and case.metric in answer
                and ("IQR" in definition or "population standard deviations" in definition))
    if case.operation == "missingness":
        return case.labels[0] in answer and "missing values" in answer and "all matching rows" in definition
    first_value = format(case.values[0], ".8g")
    if result["plan"]["aggregation"] == "percentage":
        if "valid non-missing" not in definition or "multiplied by 100" not in definition:
            return False
    return first_value in answer and (not case.labels or str(case.labels[0]) in answer)


def inspect(case: Case, result: dict) -> dict[str, bool | None]:
    plan = result.get("plan") or {}
    if case.operation == "clarify":
        return {
            "Operation": result.get("status") == "needs_clarification",
            "Columns": None, "Numbers": None, "Chart": None, "Explanation": None,
            "Unsupported": (
                result.get("status") == "needs_clarification" and not result.get("results")
                and not result.get("chart") and bool(result.get("answer"))
                and case.clarification_fragment in result["answer"]
            ),
        }
    rows = result.get("results", [])
    value_field = {"missingness": "missing_percentage", "distribution": "count", "correlation": "correlation"}.get(case.operation, "value")
    count_field = "paired_rows" if case.operation == "correlation" else "observations"
    groups = [row.get("column") if case.operation == "missingness" else (row.get("groups") or [None])[0] for row in rows]
    numeric = same_numbers([row.get(value_field) for row in rows], case.values)
    return {
        "Operation": result.get("status") == "completed" and plan.get("operation") == case.operation,
        "Columns": plan.get("metric") == case.metric and (not case.labels or groups == case.labels),
        "Numbers": numeric and (not case.observations or [row.get(count_field) for row in rows] == case.observations),
        "Chart": chart_matches(case, result) if result.get("chart") else False,
        "Explanation": explanation_matches(case, result),
        "Unsupported": None,
    }


def measure(client) -> list:
    from secrets import token_hex

    credentials = {"email": f"evaluation-{token_hex(8)}@example.test", "password": token_hex(20)}
    registration = client.post("/api/auth/register?transport=bearer", json=credentials)
    registration.raise_for_status()
    client.headers["Authorization"] = "Bearer " + registration.json()["access_token"]
    files = {
        "Climate": (FIXTURES / "analytics_climate.csv").read_bytes(),
        "Sales": (FIXTURES / "sales_demo.csv").read_bytes(),
        "Severity only": b"Country,Year,Drought_Index\nA,2019,2.1\nA,2020,3\nB,2019,1.2\nB,2020,4\n",
    }
    datasets = {}
    for name, contents in files.items():
        upload = client.post("/api/datasets/upload", files={"file": (name + ".csv", contents)})
        upload.raise_for_status()
        datasets[name] = upload.json()["dataset_id"]
    outcomes = []
    conversation_id = None
    for case in QUESTIONS:
        payload = {"question": case.question, "use_ai": False}
        if case.followup:
            payload["conversation_id"] = conversation_id
        start = perf_counter()
        response = client.post(f"/api/datasets/{datasets[case.dataset]}/analytics", json=payload)
        latency = (perf_counter() - start) * 1000
        response.raise_for_status()
        result = response.json()
        if case.question == "Show the top 2 countries by average rainfall":
            conversation_id = result["conversation_id"]
        checks = inspect(case, result)
        if case.followup:
            checks["Operation"] &= bool((result.get("plan") or {}).get("use_previous_selection"))
        outcomes.append((case, latency, result["status"], checks, result.get("answer", "")))
    return outcomes


def report(outcomes: list, target: str) -> str:
    dimensions = ("Columns", "Operation", "Numbers", "Chart", "Explanation", "Unsupported")
    results = [item[3] for item in outcomes]
    failed = [(case, checks, answer) for case, _, _, checks, answer in outcomes if False in checks.values()]
    times = sorted(item[1] for item in outcomes)
    lines = [
        "# Analytical evaluation", "",
        f"Recorded {datetime.now(timezone.utc).date().isoformat()} on {system()} with Python {python_version()}.",
        f"The target was an {target}. Three synthetic datasets were tested with the deterministic planner and Groq disabled.",
        "Each latency measures a synchronous authenticated analysis request, including graph execution and validation. Registration and uploads are excluded.",
        "The first analysis on each dataset includes cold setup. Results and chart data were compared against fixture expectations. The scatter cases verify the first 10 returned points and the disclosure that the correlation uses all 12 pairs.", "",
        "| Measure | Observed |", "| --- | --- |",
    ]
    for dimension in dimensions:
        applicable = [item[dimension] for item in results if item[dimension] is not None]
        lines.append(f"| {dimension} | {sum(applicable)}/{len(applicable)} |")
    lines.extend([
        f"| Cases with any failed check | {len(failed)}/{len(outcomes)} ({100 * len(failed) / len(outcomes):.1f}%) |",
        f"| Latency median | {median(times):.1f} ms |",
        f"| Latency p95 (nearest rank) | {times[ceil(.95 * len(times)) - 1]:.1f} ms |",
        f"| Latency maximum | {times[-1]:.1f} ms |", "",
        "The explanation checks cover the requested method and outcome or group labels. This fixture run does not estimate production throughput or Groq planning quality.", "",
        "## Per-question results", "", "| # | Dataset | Question | API status | Failed checks | ms |", "| --- | --- | --- | --- | --- | --- |",
    ])
    for index, (case, latency, status, checks, _) in enumerate(outcomes, 1):
        missed = ", ".join(key for key, ok in checks.items() if ok is False) or "—"
        lines.append(f"| {index} | {case.dataset} | {case.question} | {status} | {missed} | {latency:.1f} |")
    if failed:
        lines.extend(["", "## Failed checks", ""])
        lines.extend(f"- **{case.question}** {' / '.join(key for key, ok in checks.items() if ok is False)}. API response: {answer}" for case, checks, answer in failed)
    return "\n".join([*lines, ""])


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", help="Optional URL of an isolated deployment with registration enabled.")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    target = "isolated deployed API" if args.base_url else "isolated SQLite API with FastAPI TestClient"
    with (httpx.Client(base_url=args.base_url, timeout=60) if args.base_url else isolated_client()) as client:
        outcomes = measure(client)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(report(outcomes, target), encoding="utf-8", newline="\n")
    print(f"Recorded {len(outcomes)} cases in {args.output}.")


if __name__ == "__main__":
    main()
