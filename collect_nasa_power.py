"""Collect daily NASA POWER climate data for a registered, verified location."""
from __future__ import annotations

import argparse
import csv
import json
import math
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from agrovex_pipeline.errors import SourceAccessError
from agrovex_pipeline.registry import load_location as load_registered_location

ROOT = Path(__file__).resolve().parent
LOCATION_FILE = ROOT / "metadata" / "locations.csv"
SOURCE_REGISTRY_FILE = ROOT / "metadata" / "source_registry.csv"
VARIABLE_DICTIONARY_FILE = ROOT / "metadata" / "variable_dictionary.csv"
MANIFEST_FILE = ROOT / "metadata" / "collection_manifest.csv"
COVERAGE_FILE = ROOT / "metadata" / "source_coverage.csv"
SOURCE_ID = "nasa_power_daily"
ENDPOINT = "https://power.larc.nasa.gov/api/temporal/daily/point"
REQUESTED_PARAMETERS = ("T2M", "T2M_MAX", "T2M_MIN", "PRECTOTCORR")
CLIMATE_FIELDS = (
    "location_id",
    "observation_date",
    "variable",
    "value",
    "original_parameter",
    "original_unit",
    "standardized_unit",
    "temporal_resolution",
    "source_name",
    "source_product",
    "spatial_resolution",
    "quality_flag",
    "collection_timestamp_utc",
)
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


def _read_registry(path: Path, key: str) -> dict[str, dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    result = {}
    for row in rows:
        value = row.get(key, "").strip()
        if not value or value in result:
            raise ValueError(f"{path} contains a missing or duplicate {key}: {value!r}")
        result[value] = row
    return result


def load_location(location_id: str) -> dict[str, str]:
    return load_registered_location(location_id, LOCATION_FILE, require_verified=True)


def load_source() -> dict[str, str]:
    source = _read_registry(SOURCE_REGISTRY_FILE, "source_id").get(SOURCE_ID)
    if source is None or source.get("status") not in {"verified_poc", "live_verified"}:
        raise ValueError(f"Source is not approved for collection: {SOURCE_ID}")
    return source


def load_variable_dictionary() -> dict[str, dict[str, str]]:
    with VARIABLE_DICTIONARY_FILE.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    by_alias: dict[str, dict[str, str]] = {}
    for row in rows:
        if SOURCE_ID not in row.get("source_ids", "").split(";"):
            continue
        for alias in row.get("source_aliases", "").split(";"):
            alias = alias.strip()
            if alias:
                if alias in by_alias:
                    raise ValueError(f"Duplicate source alias in variable dictionary: {alias}")
                by_alias[alias] = row
    missing = set(REQUESTED_PARAMETERS) - set(by_alias)
    if missing:
        raise ValueError("Variable dictionary is missing NASA POWER aliases: " + ", ".join(sorted(missing)))
    return by_alias


def _utc_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _expected_dates(start: date, end: date) -> list[str]:
    return [
        (start + timedelta(days=offset)).isoformat()
        for offset in range((end - start).days + 1)
    ]


def _validate_value(value: float, variable: dict[str, str], parameter: str, date_text: str) -> None:
    for rule in variable["validation_rules"].split(";"):
        if rule == "finite" and not math.isfinite(value):
            raise ValueError(f"Non-finite value for {parameter} on {date_text}")
        if rule.startswith("range="):
            minimum, maximum = (float(bound) for bound in rule.removeprefix("range=").split(":"))
            if not minimum <= value <= maximum:
                raise ValueError(
                    f"Value for {parameter} on {date_text} is outside [{minimum}, {maximum}]: {value}"
                )
        if rule.startswith("minimum="):
            minimum = float(rule.removeprefix("minimum="))
            if value < minimum:
                raise ValueError(
                    f"Value for {parameter} on {date_text} is below {minimum}: {value}"
                )


def normalize_response(
    payload: dict[str, Any],
    location: dict[str, str],
    source: dict[str, str],
    start: date,
    end: date,
    collected_at: str,
) -> tuple[list[dict[str, Any]], int, int]:
    try:
        parameters = payload["properties"]["parameter"]
        parameter_metadata = payload["parameters"]
        fill_value = payload["header"]["fill_value"]
    except (KeyError, TypeError) as exc:
        raise ValueError("NASA POWER response is missing expected metadata or parameter data") from exc

    dictionary = load_variable_dictionary()
    dates = _expected_dates(start, end)
    rows: list[dict[str, Any]] = []
    missing_count = 0
    expected_count = len(dates) * len(REQUESTED_PARAMETERS)

    for parameter in REQUESTED_PARAMETERS:
        if parameter not in parameters or parameter not in parameter_metadata:
            raise ValueError(f"NASA POWER response omitted requested parameter: {parameter}")
        variable = dictionary[parameter]
        original_unit = str(parameter_metadata[parameter].get("units", "")).strip()
        expected_unit = variable["original_unit"].strip()
        if not original_unit or original_unit.casefold() != expected_unit.casefold():
            raise ValueError(
                f"Unexpected unit for {parameter}: got {original_unit!r}, expected {expected_unit!r}"
            )
        values = parameters[parameter]
        for date_text in dates:
            raw_value = values.get(date_text.replace("-", ""))
            value: float | None
            quality_flag = "valid"
            if raw_value is None or raw_value == fill_value:
                value = None
                quality_flag = "missing_source_value"
                missing_count += 1
            else:
                try:
                    value = float(raw_value)
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"Non-numeric NASA POWER value for {parameter} on {date_text}") from exc
                if not math.isfinite(value):
                    value = None
                    quality_flag = "missing_non_finite_value"
                    missing_count += 1
                elif variable["conversion_formula"] != "identity":
                    raise ValueError(
                        f"Unsupported conversion formula for {parameter}: {variable['conversion_formula']}"
                    )
                else:
                    _validate_value(value, variable, parameter, date_text)

            rows.append({
                "location_id": location["location_id"],
                "observation_date": date_text,
                "variable": variable["canonical_variable"],
                "value": "" if value is None else value,
                "original_parameter": parameter,
                "original_unit": original_unit,
                "standardized_unit": variable["standardized_unit"],
                "temporal_resolution": variable["temporal_resolution"],
                "source_name": source["source_name"],
                "source_product": "NASA POWER Daily Point API; community=AG; time-standard=LST",
                "spatial_resolution": source["spatial_resolution"],
                "quality_flag": quality_flag,
                "collection_timestamp_utc": collected_at,
            })

    if len(rows) != expected_count:
        raise ValueError(f"Expected {expected_count} climate rows, created {len(rows)}")
    return rows, expected_count, missing_count


def _request_url(location: dict[str, str], start: date, end: date) -> str:
    query = urllib.parse.urlencode({
        "parameters": ",".join(REQUESTED_PARAMETERS),
        "community": "AG",
        "longitude": location["longitude"],
        "latitude": location["latitude"],
        "start": start.strftime("%Y%m%d"),
        "end": end.strftime("%Y%m%d"),
        "format": "JSON",
        "time-standard": "LST",
    })
    return f"{ENDPOINT}?{query}"


def _append_manifest(record: dict[str, Any]) -> None:
    MANIFEST_FILE.parent.mkdir(parents=True, exist_ok=True)
    needs_header = not MANIFEST_FILE.exists() or MANIFEST_FILE.stat().st_size == 0
    with MANIFEST_FILE.open("a", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=MANIFEST_FIELDS)
        if needs_header:
            writer.writeheader()
        writer.writerow(record)


def _update_coverage(
    location_id: str,
    source_id: str,
    status: str,
    checked_at: str,
    reference_period: str,
    detail: str,
    run_id: str,
) -> None:
    allowed = {
        "available",
        "partially_available",
        "not_available",
        "access_failure",
        "not_applicable",
        "requires_manual_import",
        "requires_verification",
    }
    if status not in allowed:
        raise ValueError(f"Invalid source coverage status: {status}")
    COVERAGE_FILE.parent.mkdir(parents=True, exist_ok=True)
    if COVERAGE_FILE.is_file():
        with COVERAGE_FILE.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            if reader.fieldnames != list(COVERAGE_FIELDS):
                raise ValueError(f"Unexpected source coverage schema in {COVERAGE_FILE}")
            rows = list(reader)
    else:
        rows = []

    record = {
        "location_id": location_id,
        "source_id": source_id,
        "coverage_status": status,
        "last_checked_timestamp_utc": checked_at,
        "reference_period": reference_period,
        "coverage_detail": detail,
        "run_id": run_id,
    }
    existing_index = next(
        (
            index
            for index, row in enumerate(rows)
            if row["location_id"] == location_id and row["source_id"] == source_id
        ),
        None,
    )
    if existing_index is None:
        rows.append(record)
    else:
        rows[existing_index] = record

    with COVERAGE_FILE.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=COVERAGE_FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def _initialize_location_coverage(location_id: str, checked_at: str) -> None:
    sources = _read_registry(SOURCE_REGISTRY_FILE, "source_id")
    if COVERAGE_FILE.is_file():
        with COVERAGE_FILE.open(encoding="utf-8-sig", newline="") as stream:
            existing = {
                (row["location_id"], row["source_id"])
                for row in csv.DictReader(stream)
            }
    else:
        existing = set()

    for source_id, source in sources.items():
        if (location_id, source_id) in existing:
            continue
        status = (
            "requires_manual_import"
            if source["tier"] == "tier_3" and source["status"] == "pending_assessment"
            else "requires_verification"
        )
        _update_coverage(
            location_id,
            source_id,
            status,
            checked_at,
            "",
            "No location-specific data collection has been completed for this source.",
            "",
        )


def collect(location_id: str, start: date, end: date, timeout: int = 120) -> dict[str, Any]:
    if end < start:
        raise ValueError("end-date must be on or after start-date")
    if end > datetime.now(timezone.utc).date():
        raise ValueError("end-date cannot be in the future")

    location = load_location(location_id)
    source = load_source()
    run_id = str(uuid.uuid4())
    collected_at = _utc_timestamp()
    _initialize_location_coverage(location_id, collected_at)
    requested_variables = ",".join(REQUESTED_PARAMETERS)
    requested_range = f"{start.isoformat()}/{end.isoformat()}"
    raw_path = ROOT / "data" / "raw" / SOURCE_ID / f"{run_id}_{location_id}.json"
    processed_path = ROOT / "data" / "processed" / "climate" / f"{run_id}_{location_id}.csv"
    relative_raw = raw_path.relative_to(ROOT).as_posix()
    relative_processed = processed_path.relative_to(ROOT).as_posix()
    manifest = {
        "run_id": run_id,
        "location_id": location_id,
        "source_id": SOURCE_ID,
        "requested_variables": requested_variables,
        "requested_date_range": requested_range,
        "collection_timestamp_utc": collected_at,
        "response_status": "",
        "raw_file_path": "",
        "processed_file_path": "",
        "record_count": 0,
        "missing_record_count": 0,
        "validation_status": "failed",
        "error_message": "",
    }

    try:
        request = urllib.request.Request(
            _request_url(location, start, end),
            headers={"Accept": "application/json", "User-Agent": "AGROVEX/1.0 (NASA POWER data collection)"},
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            response_body = response.read().decode("utf-8")
            manifest["response_status"] = f"HTTP_{response.status}"
        raw_path.parent.mkdir(parents=True, exist_ok=True)
        raw_path.write_text(response_body, encoding="utf-8")
        manifest["raw_file_path"] = relative_raw
        payload = json.loads(response_body)
        rows, expected_count, missing_count = normalize_response(
            payload, location, source, start, end, collected_at
        )
        if len(rows) != expected_count or missing_count:
            validation_status = "passed_with_missing" if len(rows) == expected_count else "failed"
        else:
            validation_status = "passed"

        processed_path.parent.mkdir(parents=True, exist_ok=True)
        with processed_path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=CLIMATE_FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        manifest["processed_file_path"] = relative_processed
        manifest["record_count"] = len(rows)
        manifest["missing_record_count"] = missing_count
        manifest["validation_status"] = validation_status
        if missing_count:
            manifest["error_message"] = (
                f"{missing_count} of {expected_count} source values are missing; "
                "missing values are preserved as null"
            )
        elif validation_status == "failed":
            manifest["error_message"] = (
                f"Expected {expected_count} climate rows, created {len(rows)}"
            )
        _append_manifest(manifest)
        if validation_status == "failed":
            coverage_status = "requires_verification"
        elif missing_count:
            coverage_status = "partially_available"
        else:
            coverage_status = "available"
        _update_coverage(
            location_id,
            SOURCE_ID,
            coverage_status,
            collected_at,
            requested_range,
            f"HTTP 200; {len(rows)} canonical rows; {missing_count} missing values; {validation_status}",
            run_id,
        )
        return manifest
    except urllib.error.HTTPError as exc:
        manifest["response_status"] = f"HTTP_{exc.code}"
        manifest["error_message"] = str(exc)
        _append_manifest(manifest)
        _update_coverage(
            location_id,
            SOURCE_ID,
            "access_failure",
            collected_at,
            requested_range,
            f"NASA POWER returned HTTP {exc.code}: {exc.reason}",
            run_id,
        )
        raise SourceAccessError(
            SOURCE_ID,
            f"NASA POWER returned HTTP {exc.code}: {exc.reason}",
        ) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        manifest["response_status"] = "request_failed"
        manifest["error_message"] = str(exc)
        _append_manifest(manifest)
        _update_coverage(
            location_id,
            SOURCE_ID,
            "access_failure",
            collected_at,
            requested_range,
            f"NASA POWER request failed: {exc}",
            run_id,
        )
        raise SourceAccessError(SOURCE_ID, f"NASA POWER request failed: {exc}") from exc
    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        manifest["response_status"] = manifest["response_status"] or "invalid_response"
        manifest["error_message"] = str(exc)
        _append_manifest(manifest)
        _update_coverage(
            location_id,
            SOURCE_ID,
            "requires_verification",
            collected_at,
            requested_range,
            f"Response was received but could not be validated: {exc}",
            run_id,
        )
        raise RuntimeError(f"NASA POWER response validation failed: {exc}") from exc


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--location-id", required=True)
    parser.add_argument("--start-date", required=True, type=date.fromisoformat)
    parser.add_argument("--end-date", required=True, type=date.fromisoformat)
    parser.add_argument("--timeout", type=int, default=120)
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("--timeout must be a positive number of seconds")
    result = collect(args.location_id, args.start_date, args.end_date, args.timeout)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
