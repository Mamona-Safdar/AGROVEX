"""Collect licensed WoSIS clay profile observations from the official WFS."""
from __future__ import annotations

import json
import csv
import math
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pycountry

from agrovex_pipeline.errors import SourceAccessError
from agrovex_pipeline.persistence import append_manifest, upsert_coverage
from agrovex_pipeline.quality import load_schemas, validate_records
from agrovex_pipeline.registry import ROOT, load_location, load_sources


CONFIG_FILE = ROOT / "metadata" / "pipeline_config.json"
SCHEMAS_FILE = ROOT / "metadata" / "canonical_schemas.json"
SOURCE_REFERENCE = "https://docs.isric.org/globaldata/wosis/faq-wosis.html"
SOIL_FIELDS = tuple(load_schemas()["soil"])


def _utc_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def build_request_url(
    endpoint: str,
    version: str,
    feature_type: str,
    longitude: float,
    latitude: float,
    radius_degrees: float,
    maximum_features: int,
    start_index: int = 0,
) -> tuple[str, tuple[float, float, float, float]]:
    if radius_degrees <= 0 or maximum_features <= 0 or start_index < 0:
        raise ValueError("radius_degrees and maximum_features must be positive; start_index cannot be negative")
    longitude_radius = min(
        180.0,
        radius_degrees / max(abs(math.cos(math.radians(latitude))), 0.01),
    )
    south = max(-90.0, latitude - radius_degrees)
    north = min(90.0, latitude + radius_degrees)
    west = max(-180.0, longitude - longitude_radius)
    east = min(180.0, longitude + longitude_radius)
    bbox = (west, south, east, north)
    query = [
        ("SERVICE", "WFS"),
        ("VERSION", version),
        ("REQUEST", "GetFeature"),
        ("TYPENAMES", feature_type),
        ("COUNT", str(maximum_features)),
        ("STARTINDEX", str(start_index)),
        ("OUTPUTFORMAT", "application/json; subtype=geojson"),
        ("BBOX", ",".join(format(value, ".8f") for value in bbox) + ",urn:ogc:def:crs:OGC::CRS84"),
    ]
    return endpoint + "&" + urllib.parse.urlencode(query), bbox


def _feature_coordinates(feature: dict[str, Any]) -> tuple[float, float]:
    geometry = feature.get("geometry") or {}
    coordinates = geometry.get("coordinates") or []
    if len(coordinates) < 2:
        raise ValueError("WoSIS feature is missing valid coordinates")
    try:
        longitude, latitude = float(coordinates[0]), float(coordinates[1])
    except (TypeError, ValueError) as exc:
        raise ValueError("WoSIS feature coordinates must be numeric") from exc
    if not math.isfinite(latitude) or not -90 <= latitude <= 90:
        raise ValueError("WoSIS feature latitude is invalid")
    if not math.isfinite(longitude) or not -180 <= longitude <= 180:
        raise ValueError("WoSIS feature longitude is invalid")
    return longitude, latitude


def _normalize_feature(
    feature: dict[str, Any],
    location_id: str,
    location_country_code: str,
    source_name: str,
    settings: dict[str, Any],
    collected_at: str,
) -> dict[str, Any] | None:
    properties = feature.get("properties") or {}
    longitude, latitude = _feature_coordinates(feature)
    try:
        depth_top = int(properties["upper_depth"])
        depth_bottom = int(properties["lower_depth"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("WoSIS feature is missing valid coordinates or depth bounds") from exc
    if depth_top < 0 or depth_bottom <= depth_top:
        raise ValueError("WoSIS feature has an invalid depth interval")
    feature_country = str(properties.get("country_name", "")).strip()
    try:
        feature_country_code = pycountry.countries.lookup(feature_country).alpha_3
    except LookupError:
        feature_country_code = ""
    if feature_country_code != location_country_code:
        return None
    license_text = str(properties.get("licence", "") or "").strip()
    value = properties.get("value_avg")
    if value is None or str(value).strip() == "":
        standardized_value = ""
        quality_flag = "missing_source_value"
    else:
        try:
            standardized_value = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("WoSIS value_avg is not numeric") from exc
        if not math.isfinite(standardized_value) or not 0 <= standardized_value <= 100:
            raise ValueError(f"WoSIS clay value is outside [0, 100] g/100g: {value!r}")
        quality_flag = "valid" if license_text else "licence_missing"
    return {
        "location_id": location_id,
        "property": settings["property"],
        "original_value": str(properties.get("value", "") or ""),
        "value": standardized_value,
        "original_unit": settings["original_unit"],
        "standardized_unit": settings["standardized_unit"],
        "depth_top_cm": depth_top,
        "depth_bottom_cm": depth_bottom,
        "quantile": "",
        "observation_date": str(properties.get("date", "") or ""),
        "profile_id": properties.get("profile_id", ""),
        "layer_id": properties.get("layer_id", ""),
        "profile_code": str(properties.get("profile_code", "") or ""),
        "layer_name": str(properties.get("layer_name", "") or ""),
        "dataset_id": str(properties.get("dataset_id", "") or ""),
        "country": str(properties.get("country_name", "") or ""),
        "region": str(properties.get("region", "") or ""),
        "latitude": latitude,
        "longitude": longitude,
        "positional_uncertainty": str(properties.get("positional_uncertainty", "") or ""),
        "method_options": str(properties.get("method_options", "") or ""),
        "licence": license_text,
        "source_reference": SOURCE_REFERENCE,
        "source_name": source_name,
        "source_product": f"WoSIS latest WFS; layer={settings['feature_type']}",
        "spatial_resolution": settings["spatial_resolution"],
        "uncertainty_lower": "",
        "uncertainty_upper": "",
        "observation_or_prediction": "observation",
        "quality_flag": quality_flag,
        "collection_timestamp_utc": collected_at,
    }


def _raw_index(
    *,
    source_id: str,
    feature_type: str,
    bbox: tuple[float, float, float, float],
    pages: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "source_id": source_id,
        "feature_type": feature_type,
        "requested_bbox_crs84": list(bbox),
        "pages": pages,
        "feature_count_received": sum(page["feature_count"] for page in pages),
    }


def collect(
    location_id: str,
    start=None,
    end=None,
    timeout: int = 120,
    *,
    root: Path = ROOT,
) -> dict[str, Any]:
    if timeout <= 0:
        raise ValueError("timeout must be positive")
    location = load_location(location_id, root / "metadata" / "locations.csv", require_verified=True)
    source = load_sources(root / "metadata" / "source_registry.csv").get("wosis")
    if source is None:
        raise ValueError("WoSIS source is not registered")
    config = json.loads((root / "metadata" / "pipeline_config.json").read_text(encoding="utf-8"))
    settings = config.get("wosis_wfs", {})
    required_settings = (
        "endpoint", "version", "feature_type", "property", "original_unit",
        "standardized_unit", "spatial_resolution", "radius_degrees", "maximum_features",
        "maximum_pages", "pagination_supported",
    )
    missing = [field for field in required_settings if field not in settings]
    if missing:
        raise ValueError("Missing WoSIS WFS configuration: " + ", ".join(missing))
    page_size = int(settings["maximum_features"])
    maximum_pages = int(settings["maximum_pages"])
    if page_size <= 0 or not 1 <= maximum_pages <= 10:
        raise ValueError("WoSIS page size must be positive and maximum_pages must be between 1 and 10")
    pagination_supported = settings["pagination_supported"] is True
    if not pagination_supported:
        maximum_pages = 1

    run_id = str(uuid.uuid4())
    collected_at = _utc_timestamp()
    safe_location = "".join(character if character.isalnum() or character in "-_" else "_" for character in location_id)
    raw_dir = root / "data" / "raw" / "wosis_wfs"
    raw_dir.mkdir(parents=True, exist_ok=True)
    raw_index_path = raw_dir / f"{run_id}_{safe_location}_clay_collection.json"
    processed_path = root / "data" / "processed" / "soil" / f"{run_id}_{safe_location}_wosis.csv"
    raw_pages: list[dict[str, Any]] = []
    manifest = {
        "run_id": run_id,
        "location_id": location_id,
        "source_id": "wosis",
        "requested_variables": settings["property"],
        "requested_date_range": "profile observation dates vary; spatial query extent recorded in raw response",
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
        latitude, longitude = float(location["latitude"]), float(location["longitude"])
        _, bbox = build_request_url(
            settings["endpoint"], settings["version"], settings["feature_type"],
            longitude, latitude, float(settings["radius_degrees"]), page_size,
        )
        all_features: list[dict[str, Any]] = []
        status = 0
        page_error = ""
        service_result_complete = False
        for page_number in range(maximum_pages):
            start_index = len(all_features)
            page_url, _ = build_request_url(
                settings["endpoint"], settings["version"], settings["feature_type"],
                longitude, latitude, float(settings["radius_degrees"]), page_size,
                start_index=start_index,
            )
            request = urllib.request.Request(
                page_url,
                headers={"Accept": "application/json; subtype=geojson",
                         "User-Agent": "AGROVEX/1.0 (WoSIS WFS soil profiles)"},
            )
            try:
                with urllib.request.urlopen(request, timeout=timeout) as response:
                    body = response.read()
                    status = int(response.status)
                    content_type = response.headers.get("Content-Type", "")
                if "json" not in content_type.casefold():
                    raise ValueError(f"WoSIS WFS returned unexpected content type: {content_type!r}")
                payload = json.loads(body.decode("utf-8"))
                page_features = payload.get("features")
                if not isinstance(page_features, list):
                    raise ValueError("WoSIS WFS response has no GeoJSON features array")
                crs_name = str(
                    (payload.get("crs") or {}).get("properties", {}).get("name", "")
                ).casefold()
                if crs_name and "crs84" not in crs_name:
                    raise ValueError(f"WoSIS GeoJSON uses unexpected coordinate reference system: {crs_name}")
            except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError,
                    UnicodeError, json.JSONDecodeError, ValueError) as exc:
                if not all_features:
                    raise
                page_error = f"{type(exc).__name__}: {exc}"
                break

            page_path = raw_dir / (
                f"{run_id}_{safe_location}_clay.geojson"
                if page_number == 0
                else f"{run_id}_{safe_location}_clay_page_{page_number + 1:04d}.geojson"
            )
            page_path.write_bytes(body)
            raw_pages.append({
                "start_index": start_index,
                "requested_count": page_size,
                "feature_count": len(page_features),
                "http_status": status,
                "content_type": content_type,
                "file_path": page_path.relative_to(root).as_posix(),
            })
            all_features.extend(page_features)
            raw_index_path.write_text(
                json.dumps(
                    _raw_index(
                        source_id="wosis",
                        feature_type=settings["feature_type"],
                        bbox=bbox,
                        pages=raw_pages,
                    ),
                    ensure_ascii=False,
                    indent=2,
                ) + "\n",
                encoding="utf-8",
            )
            manifest["raw_file_path"] = raw_index_path.relative_to(root).as_posix()
            if len(page_features) < page_size:
                service_result_complete = True
                break

        page_limit_reached = bool(
            raw_pages and len(raw_pages) == maximum_pages
            and raw_pages[-1]["feature_count"] == page_size
        )
        records = []
        outside_bbox_count = 0
        outside_country_count = 0
        for feature in all_features:
            feature_longitude, feature_latitude = _feature_coordinates(feature)
            west, south, east, north = bbox
            if not (west <= feature_longitude <= east and south <= feature_latitude <= north):
                outside_bbox_count += 1
                continue
            normalized = _normalize_feature(
                feature,
                location_id,
                location["country_code_iso3"],
                source["source_name"],
                settings,
                collected_at,
            )
            if normalized is None:
                outside_country_count += 1
                continue
            records.append(normalized)
        seen_profile_layers: set[tuple[str, str, str]] = set()
        duplicate_count = 0
        for record in records:
            profile_id = str(record["profile_id"]).strip()
            layer_id = str(record["layer_id"]).strip()
            if not profile_id or not layer_id:
                continue
            key = (profile_id, layer_id, str(record["property"]))
            if key in seen_profile_layers:
                duplicate_count += 1
                flags = [flag for flag in str(record["quality_flag"]).split(";") if flag]
                flags.append("duplicate_profile_layer")
                record["quality_flag"] = ";".join(flags)
            else:
                seen_profile_layers.add(key)
        if records:
            missing_count = validate_records("soil", records, load_schemas(root / "metadata" / "canonical_schemas.json"))
        else:
            missing_count = 0
        processed_path.parent.mkdir(parents=True, exist_ok=True)
        with processed_path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=SOIL_FIELDS)
            writer.writeheader()
            writer.writerows(records)

        if not records:
            validation_status = "passed_no_coverage"
        else:
            validation_status = "passed_partial"
        warnings = []
        missing_licence_count = sum(not record["licence"] for record in records)
        if missing_count:
            warnings.append(f"{missing_count} records contain missing values")
        if missing_licence_count:
            warnings.append(f"{missing_licence_count} records have no per-profile licence")
        if outside_bbox_count:
            warnings.append(f"{outside_bbox_count} features excluded outside the requested bounding box")
        if outside_country_count:
            warnings.append(f"{outside_country_count} features excluded by country filter")
        if duplicate_count:
            warnings.append(f"{duplicate_count} duplicate profile/layer records detected and flagged")
        if page_limit_reached:
            warnings.append(f"configured pagination limit ({maximum_pages} pages) reached")
        if page_error:
            warnings.append(f"pagination stopped after a request error: {page_error}")
        if not service_result_complete:
            warnings.append("service result completeness was not established")
        if records:
            warnings.append("WoSIS point profiles do not establish complete geographic coverage")
        unique_profiles = {
            str(record["profile_id"]).strip() for record in records if str(record["profile_id"]).strip()
        }
        unique_layers = {
            (str(record["profile_id"]).strip(), str(record["layer_id"]).strip())
            for record in records
            if str(record["profile_id"]).strip() and str(record["layer_id"]).strip()
        }
        depth_intervals = sorted({
            (int(record["depth_top_cm"]), int(record["depth_bottom_cm"]))
            for record in records
        })
        coverage_metrics = {
            "requested_bbox_crs84": list(bbox),
            "features_received": len(all_features),
            "records_by_property": dict(sorted(Counter(record["property"] for record in records).items())),
            "unique_profile_count": len(unique_profiles),
            "unique_profile_layer_count": len(unique_layers),
            "record_count": len(records),
            "available_depth_intervals_cm": [list(interval) for interval in depth_intervals],
            "duplicate_profile_layer_record_count": duplicate_count,
            "outside_bbox_feature_count": outside_bbox_count,
            "outside_country_feature_count": outside_country_count,
            "missing_value_count": missing_count,
            "missing_licence_count": missing_licence_count,
            "pagination_supported": pagination_supported,
            "pagination_transaction_safe": False,
            "page_size": page_size,
            "maximum_pages": maximum_pages,
            "configured_maximum_feature_count": page_size * maximum_pages,
            "pages_fetched": len(raw_pages),
            "service_result_complete": service_result_complete,
            "pagination_limit_reached": page_limit_reached,
            "configured_maximum_feature_count_reached": page_limit_reached,
            "pagination_error": page_error,
            "spatial_coverage_complete": False,
            "coverage_note": "Retrieved point profiles are sparse observations and are not complete coverage of the selected area.",
            "raw_response_paths": [page["file_path"] for page in raw_pages],
        }
        if raw_pages and raw_index_path.is_file():
            raw_index_path.write_text(
                json.dumps(
                    {**_raw_index(
                        source_id="wosis",
                        feature_type=settings["feature_type"],
                        bbox=bbox,
                        pages=raw_pages,
                    ), "coverage_metrics": coverage_metrics},
                    ensure_ascii=False,
                    indent=2,
                ) + "\n",
                encoding="utf-8",
            )
        manifest["response_status"] = f"HTTP_{status}" if status else "no_response"
        manifest.update({
            "requested_date_range": f"bbox={','.join(format(value, '.8f') for value in bbox)}; CRS=OGC:CRS84",
            "processed_file_path": processed_path.relative_to(root).as_posix() if records else "",
            "record_count": len(records),
            "missing_record_count": missing_count,
            "validation_status": validation_status,
            "error_message": "; ".join(warnings) if warnings else "No matching profile records in the requested extent.",
            "coverage_metrics": coverage_metrics,
            "raw_page_paths": coverage_metrics["raw_response_paths"],
        })
        append_manifest(manifest, root / "metadata" / "collection_manifest.csv")
        coverage_status = "partially_available" if records else "not_available"
        upsert_coverage({
            "location_id": location_id,
            "source_id": "wosis",
            "coverage_status": coverage_status,
            "last_checked_timestamp_utc": collected_at,
            "reference_period": "profile-specific observation dates preserved per record",
            "coverage_detail": json.dumps(coverage_metrics, ensure_ascii=False, separators=(",", ":")),
            "run_id": run_id,
        }, root / "metadata" / "source_coverage.csv")
        return manifest
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        manifest["response_status"] = manifest["response_status"] or (
            f"HTTP_{exc.code}" if isinstance(exc, urllib.error.HTTPError) else "request_or_validation_failed"
        )
        manifest["error_message"] = str(exc)
        if raw_pages:
            manifest["raw_file_path"] = raw_index_path.relative_to(root).as_posix()
        append_manifest(manifest, root / "metadata" / "collection_manifest.csv")
        upsert_coverage({
            "location_id": location_id,
            "source_id": "wosis",
            "coverage_status": "access_failure" if isinstance(exc, (urllib.error.HTTPError, urllib.error.URLError, TimeoutError)) else "requires_verification",
            "last_checked_timestamp_utc": collected_at,
            "reference_period": "",
            "coverage_detail": f"WoSIS WFS collection failed: {exc}",
            "run_id": run_id,
        }, root / "metadata" / "source_coverage.csv")
        message = f"WoSIS WFS collection failed: {exc}"
        if isinstance(exc, (urllib.error.HTTPError, urllib.error.URLError, TimeoutError)):
            raise SourceAccessError("wosis", message) from exc
        raise RuntimeError(message) from exc


__all__ = ["build_request_url", "collect"]
