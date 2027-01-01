"""Compute verified chart snapshots and publish them atomically."""

import hashlib
import json
import os
import logging
from threading import BoundedSemaphore
from pathlib import Path
from tempfile import NamedTemporaryFile

from app.services.analytics_planning import NeedsClarification
from app.services.analytics_results import summarize
from app.services.visualization import build_figure, verify_figure
from app.tools.natural_analytics import execute, prepare, verify
from app.services.visualization_planner import candidates
from app.services.semantic_storage import get_semantic_profile
from app.services.dataset_storage import dataset_artifact
from app.models import Dataset
from app.schemas.analytics import AnalyticalPlan
from sqlalchemy.orm import Session

_workers = BoundedSemaphore(2)
_logger = logging.getLogger(__name__)


def warm_gallery(bind, pk, version, root):
    try:
        with Session(bind) as db:
            dataset = db.get(Dataset, pk)
            if dataset is None or dataset.current_version != version:
                return
            reference = dataset.storage_path
            profile = get_semantic_profile(db, dataset, root)
            if profile.dataset_version != version or dataset.storage_path != reference:
                return
            path = dataset_artifact(dataset, root, reference)
            cache = root / "datasets" / dataset.dataset_id / "gallery"
            opportunities = candidates(profile,(dataset.profile_json or {}).get("columns", []))
        for candidate in opportunities:
            if not path.exists():
                return
            try:
                render(path, profile, AnalyticalPlan(**candidate["plan"]), cache)
            except ValueError:
                continue
    except Exception as error:
        _logger.warning("Gallery warmup interrupted (%s)", type(error).__name__)


def publish(path, payload):
    path.parent.mkdir(exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8") as output:
        temp = Path(output.name)
        try:
            json.dump(payload, output, ensure_ascii=False, allow_nan=False)
            output.close()
            os.replace(temp, path)
        finally:
            output.close()
            temp.unlink(missing_ok=True)


def render(path, profile, plan, cache):
    with _workers:
        return _render(path, profile, plan, cache)


def _render(path, profile, plan, cache):
    cache.mkdir(exist_ok=True)
    signature = ("gallery-3:" + json.dumps(plan.model_dump(mode="json"), sort_keys=True)).encode()
    key = hashlib.sha256(signature).hexdigest()
    target = cache / f"v{profile.dataset_version}" / f"{key}.json"
    if target.exists():
        return json.loads(target.read_text(encoding="utf-8"))
    prepared = prepare(path, profile, plan, None)
    result = execute(prepared)
    if not verify(prepared, result):
        raise NeedsClarification("The calculated result could not be independently verified.")
    figure, note = build_figure(plan, result)
    if not figure or not verify_figure(plan, result, figure):
        raise NeedsClarification("The selected columns and filters did not produce a verifiable chart.")
    summary = summarize(plan, result, figure["data"], prepared.assumptions)
    if figure["kind"] == "percent_stacked_bar":
        summary["metric_definition"] = "Each segment is its share of the complete total within its displayed group."
        # The displayed percentages use a different denominator in each group.
        segments = [(value, trace["name"], category) for trace in figure["data"]
                    for category, value in zip(trace["x"], trace["y"]) if value is not None]
        if segments:
            share, segment, category = max(segments, key=lambda item: item[0])
            summary["answer"] = (f"In {category}, {segment} accounts for {share:.1f}% of the group total. "
                                 "Each bar represents 100% of one group.")
    if plan.operation == "distribution":
        summary["limitations"].append(f"{result['observations']} finite observations out of {result['matched_rows']} matching records.")
    if plan.operation == "time_series":
        summary["limitations"].append("Only observed periods are returned. Missing periods have no measured value.")
    payload = dict(key=key, version=profile.dataset_version, dataset_id=str(profile.dataset_id), figure=figure,
                   plan=plan.model_dump(mode="json", exclude_defaults=True), explanation=summary["answer"],
                   definition=summary["metric_definition"], rows=summary["results"], matched_rows=result["matched_rows"],
                   notes=summary["limitations"] + summary["assumptions"] + ([note] if note else []))
    publish(target, payload)
    return payload
