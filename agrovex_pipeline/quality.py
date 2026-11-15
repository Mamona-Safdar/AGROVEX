"""Canonical record validation and cross-source compatibility checks."""
from __future__ import annotations

import csv
import json
import math
import re
from datetime import date
from pathlib import Path
from typing import Any, Mapping, Sequence

import pycountry


ROOT = Path(__file__).resolve().parents[1]
SCHEMAS_FILE = ROOT / "metadata" / "canonical_schemas.json"


def load_schemas(path: Path = SCHEMAS_FILE) -> dict[str, list[str]]:
    with path.open(encoding="utf-8") as stream:
        return json.load(stream)


def _number(value: object, field: str, row_number: int, *, allow_missing: bool = True) -> float | None:
    if value is None or str(value).strip() == "":
        if allow_missing:
            return None
        raise ValueError(f"Row {row_number}: {field} is required")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Row {row_number}: {field} must be numeric") from exc
    if not math.isfinite(number):
        raise ValueError(f"Row {row_number}: {field} must be finite")
    return number


def validate_records(
    category: str,
    records: Sequence[Mapping[str, Any]],
    schemas: Mapping[str, Sequence[str]] | None = None,
) -> int:
    schema_map = schemas or load_schemas()
    if category not in schema_map:
        raise ValueError(f"Unknown canonical category: {category}")
    fields = tuple(schema_map[category])
    if not records:
        raise ValueError(f"No records supplied for category {category}")

    missing_columns = set(fields) - set(records[0])
    if missing_columns:
        raise ValueError("Missing canonical columns: " + ", ".join(sorted(missing_columns)))
    for row_number, row in enumerate(records, start=2):
        missing_row_fields = set(fields) - set(row)
        if missing_row_fields:
            raise ValueError(
                f"Row {row_number}: missing canonical fields: " + ", ".join(sorted(missing_row_fields))
            )
        if category == "climate":
            if not str(row.get("location_id", "")).strip() or not str(row.get("variable", "")).strip():
                raise ValueError(f"Row {row_number}: climate location_id and variable are required")
            try:
                date.fromisoformat(str(row.get("observation_date", "")))
            except ValueError as exc:
                raise ValueError(f"Row {row_number}: invalid observation_date") from exc
            for name in ("original_unit", "standardized_unit", "source_name", "quality_flag"):
                if not str(row.get(name, "")).strip():
                    raise ValueError(f"Row {row_number}: climate {name} is required")
            value = _number(row.get("value"), "value", row_number)
            variable = str(row.get("variable", "")).casefold()
            unit_pair = (
                str(row.get("original_unit", "")).strip().casefold(),
                str(row.get("standardized_unit", "")).strip().casefold(),
            )
            expected_units = {
                "air_temperature_2m_mean": ({"c", "°c"}, {"c", "°c"}),
                "air_temperature_2m_max": ({"c", "°c"}, {"c", "°c"}),
                "air_temperature_2m_min": ({"c", "°c"}, {"c", "°c"}),
                "precipitation_total": ({"mm/day", "mm d-1"}, {"mm/day", "mm d-1"}),
            }
            if variable in expected_units:
                original_allowed, standardized_allowed = expected_units[variable]
                if unit_pair[0] not in original_allowed or unit_pair[1] not in standardized_allowed:
                    raise ValueError(f"Row {row_number}: invalid units for climate variable {variable}")
            if value is not None:
                if "temperature" in variable and not -100 <= value <= 70:
                    raise ValueError(f"Row {row_number}: temperature value outside [-100, 70]")
                if "precipitation" in variable and value < 0:
                    raise ValueError(f"Row {row_number}: precipitation cannot be negative")
            elif str(row.get("quality_flag", "")).casefold() in {"valid", "ok"}:
                raise ValueError(f"Row {row_number}: missing climate value must not be flagged valid")
        elif category == "soil":
            for name in ("property", "original_unit", "standardized_unit", "source_name",
                         "observation_or_prediction", "quality_flag"):
                if not str(row.get(name, "")).strip():
                    raise ValueError(f"Row {row_number}: soil {name} is required")
            if row["observation_or_prediction"] not in {"observation", "prediction"}:
                raise ValueError(
                    f"Row {row_number}: observation_or_prediction must be 'observation' or 'prediction'"
                )
            value = _number(row.get("value"), "value", row_number)
            soil_property = str(row.get("property", "")).casefold()
            if value is not None and soil_property in {"soil_clay_fraction", "soil_sand_fraction", "soil_silt_fraction"}:
                unit = str(row.get("standardized_unit", "")).casefold()
                if unit not in {"g/100g", "percent", "%"} or not 0 <= value <= 100:
                    raise ValueError(f"Row {row_number}: invalid fraction unit or range for {soil_property}")
            top = _number(row.get("depth_top_cm"), "depth_top_cm", row_number, allow_missing=False)
            bottom = _number(row.get("depth_bottom_cm"), "depth_bottom_cm", row_number, allow_missing=False)
            if top is None or bottom is None or top < 0 or bottom <= top:
                raise ValueError(f"Row {row_number}: soil depth interval must be nonnegative and increasing")
            for coordinate in ("latitude", "longitude"):
                coordinate_value = _number(row.get(coordinate), coordinate, row_number)
                if coordinate_value is not None and not (
                    (-90 <= coordinate_value <= 90) if coordinate == "latitude"
                    else (-180 <= coordinate_value <= 180)
                ):
                    raise ValueError(f"Row {row_number}: invalid {coordinate}")
        elif category == "crop_reference":
            for name in (
                "crop_id", "crop_name", "variable", "unit", "definition", "source_name",
                "source_reference", "licence", "geographic_scope", "evidence_type",
                "verification_status",
            ):
                if not str(row.get(name, "")).strip():
                    raise ValueError(f"Row {row_number}: crop_reference {name} is required")
            minimum = _number(row.get("min_value"), "min_value", row_number)
            maximum = _number(row.get("max_value"), "max_value", row_number)
            if minimum is not None and maximum is not None and minimum > maximum:
                raise ValueError(f"Row {row_number}: min_value exceeds max_value")
            country_code = str(row.get("country_code_iso3", "")).strip().upper()
            if country_code and pycountry.countries.get(alpha_3=country_code) is None:
                raise ValueError(f"Row {row_number}: invalid country_code_iso3")
            publication_date = str(row.get("publication_date", "")).strip()
            if publication_date and not (
                re.fullmatch(r"\d{4}", publication_date)
                or _is_iso_date(publication_date)
            ):
                raise ValueError(f"Row {row_number}: publication_date must be a year or ISO date")
        elif category == "crop_calendar":
            for name in (
                "crop_id", "country", "source_name", "source_reference",
                "licence", "evidence_type", "verification_status",
            ):
                if not str(row.get(name, "")).strip():
                    raise ValueError(f"Row {row_number}: crop_calendar {name} is required")
            country_code = str(row.get("country_code_iso3", "")).strip().upper()
            if country_code and pycountry.countries.get(alpha_3=country_code) is None:
                raise ValueError(f"Row {row_number}: invalid country_code_iso3")
            publication_date = str(row.get("publication_date", "")).strip()
            if publication_date and not (
                re.fullmatch(r"\d{4}", publication_date)
                or _is_iso_date(publication_date)
            ):
                raise ValueError(f"Row {row_number}: publication_date must be a year or ISO date")
        elif category == "agricultural_statistics":
            for name in ("country", "indicator", "year", "unit", "geographic_level", "source_name"):
                if not str(row.get(name, "")).strip():
                    raise ValueError(f"Row {row_number}: agricultural_statistics {name} is required")
            year = _number(row.get("year"), "year", row_number, allow_missing=False)
            if year is None or not 1 <= year <= 9999 or year != int(year):
                raise ValueError(f"Row {row_number}: year must be an integer from 1 to 9999")
            _number(row.get("value"), "value", row_number)
        elif category == "water":
            for name in ("variable", "original_unit", "standardized_unit", "geographic_level",
                         "data_type", "source_name"):
                if not str(row.get(name, "")).strip():
                    raise ValueError(f"Row {row_number}: water {name} is required")
            _number(row.get("original_value"), "original_value", row_number)
            _number(row.get("standardized_value"), "standardized_value", row_number)
            start = str(row.get("observation_period_start", "")).strip()
            end = str(row.get("observation_period_end", "")).strip()
            if start and end:
                try:
                    if date.fromisoformat(start) > date.fromisoformat(end):
                        raise ValueError(f"Row {row_number}: water observation period is reversed")
                except ValueError as exc:
                    if "reversed" in str(exc):
                        raise
                    raise ValueError(f"Row {row_number}: water observation periods must be ISO dates") from exc
        elif category == "rotation":
            for name in ("crop_sequence", "source_name", "source_reference", "evidence_type",
                         "verification_status"):
                if not str(row.get(name, "")).strip():
                    raise ValueError(f"Row {row_number}: rotation {name} is required")
            order = _number(row.get("sequence_order"), "sequence_order", row_number, allow_missing=False)
            if order is None or order < 1 or order != int(order):
                raise ValueError(f"Row {row_number}: sequence_order must be a positive integer")

    return sum(
        1
        for row in records
        if any(str(row.get(field, "")).strip() == "" for field in _value_fields(category))
    )


def _is_iso_date(value: str) -> bool:
    try:
        date.fromisoformat(value)
        return True
    except ValueError:
        return False


def _value_fields(category: str) -> tuple[str, ...]:
    return {
        "climate": ("value",),
        "soil": ("value",),
        "crop_reference": ("min_value", "max_value"),
        "agricultural_statistics": ("value",),
        "water": ("original_value", "standardized_value"),
    }.get(category, ())


def check_compatibility(items: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Compare metadata dimensions without coercing unlike datasets together."""
    dimensions = (
        "data_type",
        "observation_or_prediction",
        "country_code_iso3",
        "geographic_scope",
        "location_id",
        "spatial_resolution",
        "geographic_level",
        "reference_period",
        "temporal_resolution",
        "depth_interval",
        "standardized_unit",
    )
    incompatibilities: list[str] = []
    warnings: list[str] = []
    if len(items) < 2:
        return {"compatible": True, "incompatibilities": [], "warnings": ["Need at least two datasets to compare."]}
    for index, item in enumerate(items, start=1):
        if not str(item.get("source_name", "")).strip() or not str(item.get("source_product", "")).strip():
            warnings.append(f"Dataset {index} is missing source provenance.")
    for dimension in dimensions:
        values = {str(item.get(dimension, "")).strip() for item in items}
        present = {value for value in values if value}
        if len(present) > 1:
            incompatibilities.append(f"Different {dimension}: {', '.join(sorted(present))}")
        elif len(present) == 1 and len(values) > 1:
            warnings.append(f"Some datasets do not declare {dimension}.")
    if any(item.get("observation_or_prediction") == "observation" for item in items) and any(
        item.get("observation_or_prediction") == "prediction" for item in items
    ):
        incompatibilities.append("Measured soil observations and modeled soil predictions are distinct evidence types.")
    return {
        "compatible": not incompatibilities,
        "incompatibilities": incompatibilities,
        "warnings": warnings,
    }
