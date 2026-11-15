"""Validate and preserve canonical CSVs imported from verified manual downloads."""
from __future__ import annotations

import csv
import json
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agrovex_pipeline.persistence import append_manifest, upsert_coverage
from agrovex_pipeline.quality import load_schemas, validate_records
from agrovex_pipeline.registry import ROOT, load_location, load_sources


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def import_canonical_csv(
    *,
    source_file: Path,
    category: str,
    source_id: str,
    location_id: str,
    root: Path = ROOT,
) -> dict[str, Any]:
    source_file = Path(source_file).resolve()
    if not source_file.is_file():
        raise FileNotFoundError(f"Import file does not exist: {source_file}")
    schemas = load_schemas(root / "metadata" / "canonical_schemas.json")
    if category not in schemas:
        raise ValueError(f"Unsupported canonical category: {category}")
    config_path = root / "metadata" / "pipeline_config.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    if category not in config.get("manual_import_categories", []):
        raise ValueError(f"Manual import is not enabled for category: {category}")
    source = load_sources(root / "metadata" / "source_registry.csv").get(source_id)
    if source is None:
        raise ValueError(f"Unknown source_id: {source_id}")
    location = load_location(location_id, root / "metadata" / "locations.csv", require_verified=False)
    if location.get("status", "").casefold() != "active":
        raise ValueError(f"Location is not active: {location_id}")

    run_id = str(uuid.uuid4())
    collected_at = _timestamp()
    safe_location = "".join(character if character.isalnum() or character in "-_" else "_" for character in location_id)
    raw_path = root / "data" / "raw" / "manual_imports" / f"{run_id}_{source_file.name}"
    processed_path = root / "data" / "processed" / category / f"{run_id}_{safe_location}.csv"
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source_file, raw_path)
    manifest = {
        "run_id": run_id,
        "location_id": location_id,
        "source_id": source_id,
        "requested_variables": category,
        "requested_date_range": "",
        "collection_timestamp_utc": collected_at,
        "response_status": "import_received",
        "raw_file_path": raw_path.relative_to(root).as_posix(),
        "processed_file_path": "",
        "record_count": 0,
        "missing_record_count": 0,
        "validation_status": "failed",
        "error_message": "",
    }

    try:
        with source_file.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            fields = tuple(reader.fieldnames or ())
            required_fields = tuple(schemas[category])
            if not fields:
                raise ValueError("CSV has no header row")
            missing_fields = set(required_fields) - set(fields)
            if missing_fields:
                raise ValueError("Missing canonical columns: " + ", ".join(sorted(missing_fields)))
            records = list(reader)
        if "source_name" in schemas[category]:
            mismatched = [
                index for index, record in enumerate(records, start=2)
                if record.get("source_name", "").strip() != source["source_name"].strip()
            ]
            if mismatched:
                raise ValueError(
                    f"Rows {mismatched[:5]} source_name does not match registered source {source_id}"
                )
        if "location_id" in schemas[category]:
            mismatched = [
                index for index, record in enumerate(records, start=2)
                if record.get("location_id", "").strip() != location_id
            ]
            if mismatched:
                raise ValueError(f"Rows {mismatched[:5]} location_id does not match {location_id}")
        if "country" in schemas[category]:
            mismatched = [
                index for index, record in enumerate(records, start=2)
                if record.get("country", "").strip().casefold() != location["country"].casefold()
            ]
            if mismatched:
                raise ValueError(f"Rows {mismatched[:5]} country does not match location {location_id}")
        if "country_code_iso3" in schemas[category]:
            mismatched = [
                index for index, record in enumerate(records, start=2)
                if record.get("country_code_iso3", "").strip()
                and record.get("country_code_iso3", "").strip().upper() != location["country_code_iso3"]
            ]
            if mismatched:
                raise ValueError(
                    f"Rows {mismatched[:5]} country_code_iso3 does not match location {location_id}"
                )
        missing_record_count = validate_records(category, records, schemas)
        processed_path.parent.mkdir(parents=True, exist_ok=True)
        with processed_path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=schemas[category])
            writer.writeheader()
            writer.writerows({field: record.get(field, "") for field in schemas[category]} for record in records)
    except (OSError, UnicodeError, csv.Error, ValueError) as exc:
        manifest.update({
            "response_status": "import_validation_failed",
            "error_message": str(exc),
        })
        append_manifest(manifest, root / "metadata" / "collection_manifest.csv")
        upsert_coverage({
            "location_id": location_id,
            "source_id": source_id,
            "coverage_status": "requires_verification",
            "last_checked_timestamp_utc": collected_at,
            "reference_period": "",
            "coverage_detail": f"Manual {category} import failed validation: {exc}",
            "run_id": run_id,
        }, root / "metadata" / "source_coverage.csv")
        raise ValueError(f"Manual import failed validation: {exc}") from exc

    provenance_verified = source.get("status", "").casefold() in {"live_verified", "verified_poc"}
    validation_status = "passed_with_missing" if missing_record_count else "passed"
    coverage_status = "partially_available" if missing_record_count else "available"
    error_message = (
        f"{missing_record_count} records contain missing values; blanks were preserved"
        if missing_record_count else ""
    )
    if not provenance_verified:
        coverage_status = "requires_verification"
        warning = f"Source registry status is {source.get('status')}; provenance/access review is incomplete."
        error_message = f"{error_message}; {warning}" if error_message else warning
    manifest.update({
        "response_status": "import_validated",
        "processed_file_path": processed_path.relative_to(root).as_posix(),
        "record_count": len(records),
        "missing_record_count": missing_record_count,
        "validation_status": validation_status,
        "error_message": error_message,
    })
    append_manifest(manifest, root / "metadata" / "collection_manifest.csv")
    upsert_coverage({
        "location_id": location_id,
        "source_id": source_id,
        "coverage_status": coverage_status,
        "last_checked_timestamp_utc": collected_at,
        "reference_period": "",
        "coverage_detail": (
            f"Manual {category} CSV import; {len(records)} canonical rows; "
            f"{missing_record_count} rows with missing values; {validation_status}; "
            f"provenance_verified={provenance_verified}"
        ),
        "run_id": run_id,
    }, root / "metadata" / "source_coverage.csv")
    return manifest
