"""Append-only run manifests and location/source coverage updates."""
from __future__ import annotations

import csv
import os
import tempfile
from pathlib import Path
from typing import Any, Mapping


ROOT = Path(__file__).resolve().parents[1]
MANIFEST_FILE = ROOT / "metadata" / "collection_manifest.csv"
COVERAGE_FILE = ROOT / "metadata" / "source_coverage.csv"
MANIFEST_FIELDS = (
    "run_id",
    "location_id",
    "source_id",
    "requested_variables",
    "requested_date_range",
    "collection_timestamp_utc",
    "response_status",
    "raw_file_path",
    "processed_file_path",
    "record_count",
    "missing_record_count",
    "validation_status",
    "error_message",
)
COVERAGE_FIELDS = (
    "location_id",
    "source_id",
    "coverage_status",
    "last_checked_timestamp_utc",
    "reference_period",
    "coverage_detail",
    "run_id",
)
ALLOWED_COVERAGE = {
    "available",
    "partially_available",
    "not_available",
    "access_failure",
    "not_applicable",
    "requires_manual_import",
    "requires_verification",
}


def append_manifest(record: Mapping[str, Any], path: Path = MANIFEST_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.stat().st_size:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            fields = next(csv.reader(stream), [])
        if fields != list(MANIFEST_FIELDS):
            raise ValueError(f"Unexpected collection manifest schema in {path}")
    with path.open("a", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=MANIFEST_FIELDS)
        if path.stat().st_size == 0:
            writer.writeheader()
        writer.writerow({field: record.get(field, "") for field in MANIFEST_FIELDS})


def upsert_coverage(
    record: Mapping[str, Any],
    path: Path = COVERAGE_FILE,
) -> None:
    if record.get("coverage_status") not in ALLOWED_COVERAGE:
        raise ValueError(f"Invalid source coverage status: {record.get('coverage_status')!r}")
    path.parent.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, str]] = []
    if path.is_file() and path.stat().st_size:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            if reader.fieldnames != list(COVERAGE_FIELDS):
                raise ValueError(f"Unexpected source coverage schema in {path}")
            rows = list(reader)
    replacement = {field: str(record.get(field, "") or "") for field in COVERAGE_FIELDS}
    for index, row in enumerate(rows):
        if row["location_id"] == replacement["location_id"] and row["source_id"] == replacement["source_id"]:
            rows[index] = replacement
            break
    else:
        rows.append(replacement)

    fd, temporary_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=COVERAGE_FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        os.replace(temporary_name, path)
    except BaseException:
        if os.path.exists(temporary_name):
            os.unlink(temporary_name)
        raise
