"""Run configured collectors for one registered location."""
from __future__ import annotations

import importlib
import json
import uuid
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from agrovex_pipeline.errors import SourceAccessError
from agrovex_pipeline.registry import ROOT, load_location, load_sources


CONFIG_FILE = ROOT / "metadata" / "pipeline_config.json"
PIPELINE_RUNS_FILE = ROOT / "metadata" / "pipeline_runs.jsonl"


def _load_config(path: Path = CONFIG_FILE) -> dict[str, Any]:
    with path.open(encoding="utf-8") as stream:
        return json.load(stream)


def _load_collector(specification: str):
    module_name, separator, function_name = specification.partition(":")
    if not separator:
        raise ValueError(f"Invalid collector configuration: {specification!r}")
    module = importlib.import_module(module_name)
    collector = getattr(module, function_name, None)
    if not callable(collector):
        raise ValueError(f"Configured collector is not callable: {specification}")
    return collector


def _skipped_status(source: dict[str, str]) -> tuple[str, str]:
    if source.get("tier") == "tier_3" or "manual import" in source.get("access_method", "").casefold():
        return "manual_import_required", "No automated collector is configured; import a validated canonical CSV."
    return "skipped", f"No implemented collector is configured (registry status: {source.get('status', 'unknown')})."


def run_pipeline(
    *,
    location_id: str,
    source_name: str,
    start_date: date,
    end_date: date,
    root: Path = ROOT,
    dry_run: bool = False,
) -> dict[str, Any]:
    if end_date < start_date:
        raise ValueError("end-date must be on or after start-date")
    started_at = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    location = load_location(location_id, root / "metadata" / "locations.csv", require_verified=True)
    with (root / "metadata" / "pipeline_config.json").open(encoding="utf-8") as stream:
        config = json.load(stream)
    sources = load_sources(root / "metadata" / "source_registry.csv")
    aliases = config.get("source_aliases", {})
    excluded = set(config.get("excluded_from_collection", []))
    collectors = config.get("collector_modules", {})

    canonical_name = aliases.get(source_name, source_name)
    if canonical_name != "all" and canonical_name not in sources:
        raise ValueError(f"Unknown source: {source_name}")
    if canonical_name == "all":
        selected_ids = [
            source_id for source_id in sources
            if source_id not in excluded and sources[source_id].get("tier") != "location_reference"
        ]
    else:
        selected_ids = [canonical_name]

    run_id = str(uuid.uuid4())
    outcomes: list[dict[str, Any]] = []
    for selected_id in selected_ids:
        source = sources[selected_id]
        if source.get("status", "").casefold() in {"blocked", "requires_verification"}:
            outcomes.append({
                "source_id": selected_id,
                "status": "skipped",
                "message": source.get("known_limitations_or_outages", "Source is blocked by its registry status."),
            })
            continue
        if selected_id not in collectors:
            status, message = _skipped_status(source)
            outcomes.append({"source_id": selected_id, "status": status, "message": message})
            continue
        if dry_run:
            outcomes.append({
                "source_id": selected_id,
                "status": "would_run",
                "message": "Configured collector is available; dry run made no request.",
            })
            continue
        try:
            collector = _load_collector(collectors[selected_id])
            result = collector(location_id, start_date, end_date)
            validation_status = result.get("validation_status")
            if validation_status == "passed_no_coverage" or (
                validation_status in {"passed", "passed_partial", "passed_with_missing"}
                and result.get("record_count") == 0
            ):
                status = "unavailable_data"
            elif validation_status == "passed":
                status = "succeeded"
            elif validation_status in {"passed_partial", "passed_with_missing"}:
                status = "partial"
            else:
                status = "failed"
            outcomes.append({
                "source_id": selected_id,
                "status": status,
                "message": validation_status or "collector returned no validation status",
                "collector_run_id": result.get("run_id", ""),
                "manifest": result,
            })
        except SourceAccessError as exc:
            outcomes.append({
                "source_id": selected_id,
                "status": "access_failure",
                "message": str(exc),
            })
        except Exception as exc:
            outcomes.append({
                "source_id": selected_id,
                "status": "failed",
                "message": f"{type(exc).__name__}: {exc}",
            })

    if any(item["status"] == "failed" for item in outcomes):
        overall = "failed"
    elif any(item["status"] in {
        "skipped", "manual_import_required", "partial", "unavailable_data", "access_failure",
    } for item in outcomes):
        overall = "completed_with_skips_or_warnings"
    else:
        overall = "succeeded"
    summary = {
        "pipeline_run_id": run_id,
        "location_id": location_id,
        "country": location["country"],
        "country_code_iso3": location["country_code_iso3"],
        "requested_date_range": f"{start_date.isoformat()}/{end_date.isoformat()}",
        "started_at_utc": started_at,
        "status": "dry_run" if dry_run else overall,
        "dry_run": dry_run,
        "sources": outcomes,
    }
    if dry_run:
        return summary
    run_log = root / "metadata" / "pipeline_runs.jsonl"
    run_log.parent.mkdir(parents=True, exist_ok=True)
    with run_log.open("a", encoding="utf-8", newline="") as stream:
        stream.write(json.dumps(summary, ensure_ascii=False) + "\n")
    return summary


def run_pipeline_many(
    *,
    location_ids: list[str],
    source_names: list[str],
    start_date: date,
    end_date: date,
    root: Path = ROOT,
    dry_run: bool = False,
) -> dict[str, Any]:
    if not location_ids:
        raise ValueError("At least one registered location ID is required")
    if not source_names:
        raise ValueError("At least one source name is required")
    if len(set(location_ids)) != len(location_ids):
        raise ValueError("Location IDs must be unique in a collection run")
    if len(set(source_names)) != len(source_names):
        raise ValueError("Source names must be unique in a collection run")
    if "all" in source_names and len(source_names) != 1:
        raise ValueError("'all' cannot be combined with individual source names")
    for location_id in location_ids:
        load_location(location_id, root / "metadata" / "locations.csv", require_verified=True)
    config = _load_config(root / "metadata" / "pipeline_config.json")
    sources = load_sources(root / "metadata" / "source_registry.csv")
    aliases = config.get("source_aliases", {})
    canonical_source_names = []
    for source_name in source_names:
        canonical_name = aliases.get(source_name, source_name)
        if canonical_name != "all" and canonical_name not in sources:
            raise ValueError(f"Unknown source: {source_name}")
        canonical_source_names.append(canonical_name)
    if len(set(canonical_source_names)) != len(canonical_source_names):
        raise ValueError("Source names must not resolve to duplicate collectors")

    runs = []
    for location_id in location_ids:
        for source_name in source_names:
            runs.append(run_pipeline(
                location_id=location_id,
                source_name=source_name,
                start_date=start_date,
                end_date=end_date,
                root=root,
                dry_run=dry_run,
            ))
    statuses = {run["status"] for run in runs}
    if dry_run:
        overall = "dry_run"
    elif "failed" in statuses:
        overall = "failed"
    elif "completed_with_skips_or_warnings" in statuses:
        overall = "completed_with_skips_or_warnings"
    else:
        overall = "succeeded"
    return {
        "status": overall,
        "dry_run": dry_run,
        "started_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "location_ids": location_ids,
        "source_names": source_names,
        "runs": runs,
    }


__all__ = ["run_pipeline", "run_pipeline_many"]
