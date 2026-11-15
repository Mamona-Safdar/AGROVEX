"""Bounded SoilGrids WCS retrieval with strict metadata gates.

The current endpoint returns a real raster, but its coverage unit and missing-data
semantics are not yet sufficient to produce canonical soil values safely.
"""
from __future__ import annotations

import hashlib
import json
import math
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PIL import Image

from agrovex_pipeline.persistence import append_manifest, upsert_coverage
from agrovex_pipeline.registry import ROOT, load_location, load_sources


CONFIG_FILE = ROOT / "metadata" / "pipeline_config.json"
class SoilGridsValidationError(ValueError):
    """Raised when a retrieved coverage cannot be safely normalized."""


def _utc_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _request_bytes(url: str, timeout: int) -> tuple[bytes, int, str]:
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/xml,image/tiff,*/*", "User-Agent": "AGROVEX/1.0 (SoilGrids WCS)"},
    )
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = response.read()
                content_type = response.headers.get("Content-Type", "")
                return body, int(response.status), content_type
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code < 500 or attempt == 2:
                raise
        except (urllib.error.URLError, TimeoutError) as exc:
            last_error = exc
            if attempt == 2:
                raise
        time.sleep(attempt + 1)
    if last_error:
        raise last_error
    raise RuntimeError("SoilGrids WCS request failed without an error response")


def _coverage_metadata(xml_bytes: bytes) -> dict[str, Any]:
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        raise SoilGridsValidationError(f"DescribeCoverage returned invalid XML: {exc}") from exc

    def text_for(local_name: str) -> str:
        for node in root.iter():
            if node.tag.rsplit("}", 1)[-1] == local_name and node.text:
                return node.text.strip()
        return ""

    coverage_id = text_for("CoverageId")
    unit = ""
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1] == "uom":
            unit = node.attrib.get("code", "").strip()
            if unit:
                break
    allowed_range = ""
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1] == "interval" and node.text:
            allowed_range = node.text.strip()
            break
    crs = ""
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1] == "Envelope":
            crs = node.attrib.get("srsName", "")
            break
    if not coverage_id:
        raise SoilGridsValidationError("DescribeCoverage did not identify a coverage")
    return {"coverage_id": coverage_id, "unit": unit, "allowed_range": allowed_range, "crs": crs}


def _inspect_geotiff(path: Path, maximum_pixels: int) -> dict[str, Any]:
    try:
        with Image.open(path) as image:
            if image.format != "TIFF" or image.width < 1 or image.height < 1:
                raise SoilGridsValidationError("GetCoverage did not return a readable non-empty TIFF")
            pixel_count = image.width * image.height
            if pixel_count > maximum_pixels:
                raise SoilGridsValidationError(
                    f"WCS subset returned {pixel_count} pixels; configured limit is {maximum_pixels}"
                )
            pixels = [
                int(image.getpixel((x, y)))
                for y in range(image.height)
                for x in range(image.width)
            ]
            if not pixels:
                raise SoilGridsValidationError("GetCoverage TIFF contains no pixel values")
            scale = image.tag_v2.get(33550)
            tiepoint = image.tag_v2.get(33922)
            geokeys = image.tag_v2.get(34735)
            if not scale or not tiepoint or not geokeys or 4326 not in geokeys:
                raise SoilGridsValidationError("GeoTIFF is missing expected EPSG:4326 georeferencing tags")
            nodata = image.tag_v2.get(42113)
            return {
                "width": image.width,
                "height": image.height,
                "pixel_count": pixel_count,
                "minimum": min(pixels),
                "maximum": max(pixels),
                "nonzero_pixel_count": sum(value != 0 for value in pixels),
                "nodata_tag": nodata,
                "pixel_scale": list(scale),
                "tiepoint": list(tiepoint),
                "crs_epsg": 4326,
            }
    except OSError as exc:
        raise SoilGridsValidationError(f"Cannot read GetCoverage TIFF: {exc}") from exc


def build_request_urls(
    endpoint: str,
    coverage_id: str,
    latitude: float,
    longitude: float,
    half_width_degrees: float = 0.01,
) -> tuple[str, str]:
    describe = endpoint + "&" + urllib.parse.urlencode({
        "SERVICE": "WCS",
        "VERSION": "2.0.1",
        "REQUEST": "DescribeCoverage",
        "COVERAGEID": coverage_id,
    })
    longitude_width = min(180.0, half_width_degrees / max(abs(math.cos(math.radians(latitude))), 0.01))
    south = max(-90.0, latitude - half_width_degrees)
    north = min(90.0, latitude + half_width_degrees)
    west = max(-180.0, longitude - longitude_width)
    east = min(180.0, longitude + longitude_width)
    parameters = [
        ("SERVICE", "WCS"),
        ("VERSION", "2.0.1"),
        ("REQUEST", "GetCoverage"),
        ("COVERAGEID", coverage_id),
        ("FORMAT", "GEOTIFF_INT16"),
        ("SUBSET", f"Lat({south:.8f},{north:.8f})"),
        ("SUBSET", f"Long({west:.8f},{east:.8f})"),
        ("SUBSETTINGCRS", "http://www.opengis.net/def/crs/EPSG/0/4326"),
        ("OUTPUTCRS", "http://www.opengis.net/def/crs/EPSG/0/4326"),
    ]
    coverage = endpoint + "&" + urllib.parse.urlencode(parameters)
    return describe, coverage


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
    source = load_sources(root / "metadata" / "source_registry.csv").get("soilgrids")
    if source is None:
        raise ValueError("SoilGrids source is not registered")
    config = json.loads((root / "metadata" / "pipeline_config.json").read_text(encoding="utf-8"))
    settings = config.get("soilgrids_wcs", {})
    required_settings = ("endpoint", "coverage_id", "property", "depth_top_cm", "depth_bottom_cm", "quantile")
    missing_settings = [field for field in required_settings if field not in settings]
    if missing_settings:
        raise ValueError("Missing SoilGrids WCS configuration: " + ", ".join(missing_settings))

    run_id = str(uuid.uuid4())
    collected_at = _utc_timestamp()
    coverage_id = settings["coverage_id"]
    safe_location = "".join(character if character.isalnum() or character in "-_" else "_" for character in location_id)
    raw_dir = root / "data" / "raw" / "soilgrids_wcs"
    raw_dir.mkdir(parents=True, exist_ok=True)
    describe_path = raw_dir / f"{run_id}_{safe_location}_{coverage_id}_describe.xml"
    raster_path = raw_dir / f"{run_id}_{safe_location}_{coverage_id}.tif"
    bundle_path = raw_dir / f"{run_id}_{safe_location}_{coverage_id}.json"
    manifest = {
        "run_id": run_id,
        "location_id": location_id,
        "source_id": "soilgrids",
        "requested_variables": coverage_id,
        "requested_date_range": f"static; depth={settings['depth_top_cm']}-{settings['depth_bottom_cm']}cm; quantile={settings['quantile']}",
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
        latitude = float(location["latitude"])
        longitude = float(location["longitude"])
        describe_url, coverage_url = build_request_urls(
            settings["endpoint"], coverage_id, latitude, longitude
        )
        describe_bytes, describe_status, describe_type = _request_bytes(describe_url, timeout)
        describe_path.write_bytes(describe_bytes)
        manifest["raw_file_path"] = describe_path.relative_to(root).as_posix()
        metadata = _coverage_metadata(describe_bytes)
        if metadata["coverage_id"] != coverage_id:
            raise SoilGridsValidationError(
                f"DescribeCoverage returned {metadata['coverage_id']!r}, expected {coverage_id!r}"
            )

        coverage_bytes, coverage_status, coverage_type = _request_bytes(coverage_url, timeout)
        raster_path.write_bytes(coverage_bytes)
        raster_stats = _inspect_geotiff(raster_path, int(settings.get("maximum_pixels", 64)))
        bundle = {
            "run_id": run_id,
            "source_id": "soilgrids",
            "location_id": location_id,
            "requested_point": {"latitude": latitude, "longitude": longitude},
            "coverage_id": coverage_id,
            "describe_coverage_http_status": describe_status,
            "describe_coverage_content_type": describe_type,
            "get_coverage_http_status": coverage_status,
            "get_coverage_content_type": coverage_type,
            "coverage_metadata": metadata,
            "raster_inspection": raster_stats,
            "raw_files": {
                "describe_coverage": describe_path.relative_to(root).as_posix(),
                "get_coverage": raster_path.relative_to(root).as_posix(),
            },
            "sha256": {
                "describe_coverage": hashlib.sha256(describe_bytes).hexdigest(),
                "get_coverage": hashlib.sha256(coverage_bytes).hexdigest(),
            },
            "interpretation": (
                "Raw raster retrieved. No canonical soil values emitted because WCS unit metadata "
                "does not match the clay property and the returned TIFF does not declare nodata."
            ),
        }
        bundle_path.write_text(json.dumps(bundle, indent=2), encoding="utf-8")
        manifest["raw_file_path"] = bundle_path.relative_to(root).as_posix()
        manifest["response_status"] = f"HTTP_{coverage_status}"
        if metadata["unit"] != settings.get("expected_standardized_unit"):
            raise SoilGridsValidationError(
                f"DescribeCoverage unit {metadata['unit']!r} conflicts with the configured unit "
                f"{settings.get('expected_standardized_unit')!r} for {settings['property']}; "
                "no unit conversion or canonical value was written"
            )
        if raster_stats["nodata_tag"] is None:
            raise SoilGridsValidationError(
                "GetCoverage TIFF has no nodata tag; zero pixels cannot safely be distinguished from missing data"
            )
        raise SoilGridsValidationError(
            "SoilGrids raw retrieval succeeded, but canonical soil row extraction is not enabled until "
            "unit, nodata and point-cell selection are explicitly verified"
        )
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        manifest["response_status"] = manifest["response_status"] or "request_or_validation_failed"
        manifest["error_message"] = str(exc)
        append_manifest(manifest, root / "metadata" / "collection_manifest.csv")
        upsert_coverage({
            "location_id": location_id,
            "source_id": "soilgrids",
            "coverage_status": "requires_verification",
            "last_checked_timestamp_utc": collected_at,
            "reference_period": "static SoilGrids 2.0 prediction",
            "coverage_detail": (
                f"WCS retrieval/validation: {exc}; raw metadata path={manifest['raw_file_path']}; "
                f"raster path={raster_path.relative_to(root).as_posix() if raster_path.exists() else ''}"
            ),
            "run_id": run_id,
        }, root / "metadata" / "source_coverage.csv")
        raise RuntimeError(f"SoilGrids WCS collection was not standardized: {exc}") from exc


__all__ = ["build_request_urls", "collect"]
