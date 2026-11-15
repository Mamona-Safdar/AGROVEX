"""Validated access to the project location and source registries."""
from __future__ import annotations

import csv
import math
import os
import tempfile
from pathlib import Path
from typing import Mapping

import pycountry


ROOT = Path(__file__).resolve().parents[1]
LOCATIONS_FILE = ROOT / "metadata" / "locations.csv"
SOURCES_FILE = ROOT / "metadata" / "source_registry.csv"
LOCATION_FIELDS = (
    "location_id",
    "country",
    "country_code_iso3",
    "administrative_region",
    "district",
    "locality",
    "latitude",
    "longitude",
    "location_type",
    "agro_ecological_zone",
    "elevation_m",
    "irrigation_context",
    "timezone",
    "coordinate_source",
    "coordinate_verification_status",
    "status",
)


def _read_csv(path: Path, key: str) -> dict[str, dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames or key not in reader.fieldnames:
            raise ValueError(f"{path} is missing the required {key!r} column")
        rows: dict[str, dict[str, str]] = {}
        for row in reader:
            value = (row.get(key) or "").strip()
            if not value or value in rows:
                raise ValueError(f"{path} contains a missing or duplicate {key}: {value!r}")
            rows[value] = {field: (item or "").strip() for field, item in row.items()}
    return rows


def load_locations(path: Path = LOCATIONS_FILE) -> dict[str, dict[str, str]]:
    return _read_csv(path, "location_id")


def load_sources(path: Path = SOURCES_FILE) -> dict[str, dict[str, str]]:
    return _read_csv(path, "source_id")


def validate_location(
    record: Mapping[str, object],
    *,
    require_verified: bool = False,
) -> dict[str, str]:
    location = {field: str(record.get(field, "") or "").strip() for field in LOCATION_FIELDS}
    for field in (
        "location_id",
        "country",
        "country_code_iso3",
        "location_type",
        "coordinate_source",
        "coordinate_verification_status",
        "status",
    ):
        if not location[field]:
            raise ValueError(f"Location field {field!r} is required")
    if location["status"].casefold() not in {"active", "inactive", "pending"}:
        raise ValueError("Location status must be active, inactive, or pending")
    if not (location["administrative_region"] or location["district"] or location["locality"]):
        raise ValueError("At least one of administrative_region, district, or locality is required")

    country = pycountry.countries.get(alpha_3=location["country_code_iso3"].upper())
    if country is None:
        raise ValueError(f"Unknown ISO3 country code: {location['country_code_iso3']!r}")
    country_names = {
        str(getattr(country, name, "")).casefold()
        for name in ("name", "common_name", "official_name")
    }
    if location["country"].casefold() not in country_names:
        raise ValueError(
            f"Country {location['country']!r} does not match ISO3 code {country.alpha_3}"
        )
    location["country_code_iso3"] = country.alpha_3

    try:
        latitude = float(location["latitude"])
        longitude = float(location["longitude"])
    except ValueError as exc:
        raise ValueError("Latitude and longitude must be numeric") from exc
    if not math.isfinite(latitude) or not -90 <= latitude <= 90:
        raise ValueError("Latitude must be finite and within [-90, 90]")
    if not math.isfinite(longitude) or not -180 <= longitude <= 180:
        raise ValueError("Longitude must be finite and within [-180, 180]")
    location["latitude"] = format(latitude, ".10g")
    location["longitude"] = format(longitude, ".10g")

    if location["elevation_m"]:
        try:
            elevation = float(location["elevation_m"])
        except ValueError as exc:
            raise ValueError("elevation_m must be numeric when provided") from exc
        if not math.isfinite(elevation):
            raise ValueError("elevation_m must be finite")
        location["elevation_m"] = format(elevation, ".10g")
    if require_verified and not location["coordinate_verification_status"].startswith("verified_"):
        raise ValueError(f"Location coordinates are not verified: {location['location_id']}")
    if require_verified and location["status"].casefold() != "active":
        raise ValueError(f"Location is not active: {location['location_id']}")
    return location


def load_location(
    location_id: str,
    path: Path = LOCATIONS_FILE,
    *,
    require_verified: bool = True,
) -> dict[str, str]:
    location = load_locations(path).get(location_id)
    if location is None:
        raise ValueError(f"Unknown location_id: {location_id}")
    return validate_location(location, require_verified=require_verified)


def register_location(record: Mapping[str, object], path: Path = LOCATIONS_FILE) -> dict[str, str]:
    location = validate_location(record)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        existing = load_locations(path)
        if location["location_id"] in existing:
            raise ValueError(f"Location already exists: {location['location_id']}")
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            if tuple(reader.fieldnames or ()) != LOCATION_FIELDS:
                raise ValueError(f"Unexpected location registry schema in {path}")
            rows = list(reader)
    else:
        rows = []

    fd, temporary_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=LOCATION_FIELDS)
            writer.writeheader()
            writer.writerows(rows)
            writer.writerow(location)
        os.replace(temporary_name, path)
    except BaseException:
        if os.path.exists(temporary_name):
            os.unlink(temporary_name)
        raise
    return location
