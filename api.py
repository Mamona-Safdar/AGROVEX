"""Location-aware API for AGROVEX crop-suitability screening.

This is a transparent rules-based shortlist, not a supervised ML model or yield forecast.
"""
from __future__ import annotations

import hashlib
import json
import csv
import math
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Literal

import pandas as pd
import pycountry
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from rotation_model import fit_rotation_model, predict_rotation
from agrovex_pipeline.location_data import load_location_data_profile
from agrovex_pipeline.orchestration import run_pipeline
from agrovex_pipeline.registry import register_location

ROOT = Path(__file__).resolve().parent
MONTHS = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]
MONTH_TO_NUM = {month: i + 1 for i, month in enumerate(MONTHS)}
NOMINATIM_ENDPOINT = "https://nominatim.openstreetmap.org/search"
NOMINATIM_USER_AGENT = "AGROVEX/1.1 (interactive agricultural location selection)"
_GEOCODER_LOCK = threading.Lock()
_GEOCODER_LAST_REQUEST = 0.0
_GEOCODER_CACHE: dict[str, tuple[float, list[dict]]] = {}
_PLACE_SELECTIONS: dict[str, dict] = {}
CLIMATE_NORMAL_START = date(2016, 1, 1)
CLIMATE_NORMAL_END = date(datetime.now(timezone.utc).year - 1, 12, 31)


class LocationSearchRequest(BaseModel):
    query: str = Field(min_length=3, max_length=120)


class LocationSelectionRequest(BaseModel):
    selection_token: str

# Calendar-to-norm aliases are explicit because source crop names do not all match.
CALENDAR_ALIASES = {
    "gram + masoor": ("Gram", "Composite Gram + Masoor calendar mapped to Gram; uncertain"),
    "maize (a)": ("Maize", "Calendar source entry Maize (A); suffix not decoded"),
    "maize (s)": ("Maize", "Calendar source entry Maize (S); suffix not decoded"),
}
SCORE_WEIGHTS = {"climate": 0.60, "soil": 0.40}

app = FastAPI(title="AGROVEX Location-Aware Crop Screener", version="1.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class RecommendationRequest(BaseModel):
    location_id: str | None = None
    planting_month: str
    soil_texture: Literal[
        "Use location estimate", "Clay", "Silty clay", "Clay loam", "Silt loam",
        "Loam", "Sandy loam", "Sandy clay loam", "Sand", "Other / unsure",
    ] = "Use location estimate"
    irrigation: Literal["Canal / reliable", "Tube well", "Rain-fed / limited", "Not sure"] = "Not sure"
    soil_tested: bool = False
    previous_crop: str = Field(default="", max_length=80)


def load_project_data(location_id: str | None = None) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    location = _registered_location(location_id)
    profile = _location_profile(location)
    requirements_path = _profile_file(profile, "crop_requirements")
    calendar_path = _profile_file(profile, "crop_calendar")
    soil_path = _profile_file(profile, "soil_profile")
    requirements = pd.read_csv(requirements_path) if requirements_path else pd.DataFrame()
    calendar = pd.read_csv(calendar_path) if calendar_path else pd.DataFrame()
    climate, _ = _location_climate(location["location_id"], profile)
    soil = pd.read_csv(soil_path) if soil_path else pd.DataFrame(columns=["DEPTH", "Clay", "Sand", "Silt"])

    if not requirements.empty:
        requirements["CROP"] = requirements["CROP"].astype(str).str.strip()
        requirements["CROP_KEY"] = requirements["CROP"].str.casefold()
    for col in ("MIN_TEMP", "MAX_TEMP"):
        if col in requirements:
            requirements[col] = pd.to_numeric(requirements[col], errors="coerce")
    if "CROP" in calendar:
        calendar["CROP"] = calendar["CROP"].astype(str).str.strip()
    if "DEPTH" in soil:
        soil["DEPTH"] = soil["DEPTH"].astype(str).str.strip()
    for col in ("Clay", "Sand", "Silt"):
        if col in soil:
            soil[col] = pd.to_numeric(soil[col], errors="coerce")
    for col in ("YEAR", "MONTH", "AVG_TEMP"):
        if col in climate:
            climate[col] = pd.to_numeric(climate[col], errors="coerce")

    return requirements, calendar, climate, soil


def estimate_texture(soil: pd.DataFrame) -> str:
    top = soil.loc[soil["DEPTH"].eq("0-5 cm")]
    if top.empty:
        return "Unknown"
    clay, sand, silt = (top.iloc[0].get(col) for col in ("Clay", "Sand", "Silt"))
    if any(pd.isna(value) for value in (clay, sand, silt)):
        return "Unknown"
    # Coarse screening class only; these modeled proportions are not lab results.
    if 27 <= clay <= 40 and 20 <= sand <= 45 and 15 <= silt <= 53:
        return "Clay loam"
    if 7 <= clay < 27 and 23 <= sand <= 52 and 28 <= silt <= 50:
        return "Loam"
    if 20 <= clay < 35 and sand > 45 and silt < 28:
        return "Sandy clay loam"
    return "Other / unsure"


def soil_fit(requirement_text: str, texture: str) -> tuple[float | None, str]:
    text = str(requirement_text).casefold()
    normalized = texture.casefold()
    if normalized in {"use location estimate", "other / unsure", "unknown"}:
        return None, "Soil texture is unknown; fit was not scored"
    if "all soil" in text:
        return 85.0, "Source says most soils except heavy soil; compatibility is approximate"

    # Source texture values are comma-delimited alternatives. Match whole alternatives
    # instead of arbitrary substrings wherever possible.
    alternatives = [part.strip().casefold() for part in text.split(",")]
    if normalized in alternatives:
        return 100.0, f"Exact source texture match: {texture}"
    if normalized == "clay loam":
        if any("clay" in item for item in alternatives):
            return 70.0, "Approximate clay-family match; source class differs"
        if any("loam" in item or "silt" in item for item in alternatives):
            return 55.0, "Approximate loam/silt-family match; source class differs"
    return 0.0, "No matching soil-texture alternative in source norms"


def _registered_location(location_id: str | None) -> dict[str, str]:
    with (ROOT / "metadata" / "locations.csv").open(encoding="utf-8-sig", newline="") as stream:
        locations = {row["location_id"]: row for row in csv.DictReader(stream) if row.get("location_id")}
    if not location_id:
        location_id = next((key for key, row in locations.items() if row.get("status", "").casefold() == "active"), "")
    record = locations.get(location_id)
    if record is None:
        raise ValueError(f"Unknown location: {location_id}")
    if record.get("status", "").casefold() != "active":
        raise ValueError(f"Location is not active: {location_id}")
    if not record.get("coordinate_verification_status", "").startswith("verified_"):
        raise ValueError(f"Location coordinates are not verified: {location_id}")
    try:
        latitude, longitude = float(record["latitude"]), float(record["longitude"])
    except (KeyError, ValueError) as exc:
        raise ValueError(f"Location coordinates are invalid: {location_id}") from exc
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise ValueError(f"Location coordinates are outside valid ranges: {location_id}")
    return {field: str(value or "").strip() for field, value in record.items()}


def _location_label(location: dict[str, str]) -> str:
    parts = [location.get("locality", ""), location.get("district", ""),
             location.get("administrative_region", ""), location.get("country", "")]
    return ", ".join(dict.fromkeys(part.strip() for part in parts if part and part.strip()))


def _location_profile(location: dict[str, str]) -> dict:
    return load_location_data_profile(location, ROOT / "metadata" / "location_data.json")


def _slug(value: str) -> str:
    return "-".join(re.findall(r"[a-z0-9]+", value.casefold()))[:48] or "place"


def _location_record_from_geocoder(item: dict) -> dict[str, str] | None:
    address = item.get("address") or {}
    country_code_2 = str(address.get("country_code", "")).upper()
    country = pycountry.countries.get(alpha_2=country_code_2)
    if not country:
        return None
    locality = next((address.get(key, "") for key in (
        "city", "town", "village", "municipality", "hamlet", "suburb",
    ) if address.get(key)), "")
    administrative_region = next((address.get(key, "") for key in (
        "state", "region", "state_district", "province", "county",
    ) if address.get(key)), "")
    district = next((address.get(key, "") for key in (
        "county", "state_district", "district", "municipality",
    ) if address.get(key) and address.get(key) != administrative_region), "")
    if not locality:
        place_type = str(item.get("type", "")).casefold()
        if place_type in {"city", "town", "village", "municipality", "hamlet"}:
            locality = str(item.get("name", ""))
    if not (locality or district or administrative_region):
        return None
    try:
        latitude, longitude = float(item["lat"]), float(item["lon"])
    except (KeyError, TypeError, ValueError):
        return None
    if not (math.isfinite(latitude) and math.isfinite(longitude)
            and -90 <= latitude <= 90 and -180 <= longitude <= 180):
        return None
    osm_type = str(item.get("osm_type", "place")).casefold()
    osm_id = str(item.get("osm_id", item.get("place_id", "")))
    base_name = locality or district or administrative_region
    location_id = f"{country.alpha_3}-{_slug(base_name)}-{osm_type}-{_slug(osm_id)}"
    return {
        "location_id": location_id,
        "country": country.name,
        "country_code_iso3": country.alpha_3,
        "administrative_region": str(administrative_region),
        "district": str(district),
        "locality": str(locality),
        "latitude": format(latitude, ".10g"),
        "longitude": format(longitude, ".10g"),
        "location_type": "representative_place_reference",
        "agro_ecological_zone": "",
        "elevation_m": "",
        "irrigation_context": "",
        "timezone": "",
        "coordinate_source": (
            f"OpenStreetMap Nominatim selected place {osm_type}/{osm_id}; "
            "coordinates represent a place centroid, not a farm (© OpenStreetMap contributors, ODbL 1.0)"
        ),
        "coordinate_verification_status": "verified_place_reference",
        "status": "active",
    }


def _search_nominatim(query: str) -> list[dict]:
    global _GEOCODER_LAST_REQUEST
    normalized_query = " ".join(query.split()).casefold()
    now = time.time()
    with _GEOCODER_LOCK:
        cached = _GEOCODER_CACHE.get(normalized_query)
        if cached and now - cached[0] < 3600:
            return cached[1]
        wait_seconds = 1.05 - (time.monotonic() - _GEOCODER_LAST_REQUEST)
        if wait_seconds > 0:
            time.sleep(wait_seconds)
        parameters = urllib.parse.urlencode({
            "q": query.strip(), "format": "jsonv2", "addressdetails": 1,
            "limit": 6, "accept-language": "en",
        })
        request = urllib.request.Request(
            f"{NOMINATIM_ENDPOINT}?{parameters}",
            headers={"Accept": "application/json", "User-Agent": NOMINATIM_USER_AGENT},
        )
        _GEOCODER_LAST_REQUEST = time.monotonic()
        # Bound external lookup latency so the API and UI do not appear stuck.
        with urllib.request.urlopen(request, timeout=7) as response:
            payload = json.loads(response.read().decode("utf-8"))
        results = []
        for item in payload if isinstance(payload, list) else []:
            record = _location_record_from_geocoder(item)
            if not record:
                continue
            token = str(uuid.uuid4())
            _PLACE_SELECTIONS[token] = record
            results.append({
                "selection_token": token,
                "location_id": record["location_id"],
                "label": str(item.get("display_name", _location_label(record))),
                "latitude": record["latitude"],
                "longitude": record["longitude"],
                "place_type": str(item.get("type", "place")),
            })
        _GEOCODER_CACHE[normalized_query] = (time.time(), results)
        return results


def _existing_place(record: dict[str, str]) -> dict[str, str] | None:
    with (ROOT / "metadata" / "locations.csv").open(encoding="utf-8-sig", newline="") as stream:
        existing = list(csv.DictReader(stream))
    for location in existing:
        if location.get("location_id") == record["location_id"]:
            return _registered_location(location["location_id"])
        same_admin = all(
            location.get(key, "").strip().casefold() == record.get(key, "").strip().casefold()
            for key in ("country_code_iso3", "administrative_region")
        )
        for key in ("district", "locality"):
            existing_value = location.get(key, "").strip().casefold()
            candidate_value = record.get(key, "").strip().casefold()
            if existing_value and candidate_value and existing_value != candidate_value:
                same_admin = False
                break
        try:
            close_coordinates = (
                abs(float(location["latitude"]) - float(record["latitude"])) <= 0.03
                and abs(float(location["longitude"]) - float(record["longitude"])) <= 0.03
            )
        except (KeyError, ValueError):
            close_coordinates = False
        if same_admin and close_coordinates and location.get("status", "").casefold() == "active":
            return _registered_location(location.get("location_id"))
    return None


def _has_location_climate(location: dict[str, str], profile: dict) -> bool:
    if _profile_file(profile, "climate_summary"):
        return True
    manifest_path = ROOT / "metadata" / "collection_manifest.csv"
    if not manifest_path.is_file():
        return False
    with manifest_path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            if (row.get("location_id") != location["location_id"]
                    or row.get("source_id") != "nasa_power_daily"
                    or row.get("validation_status") not in {"passed", "passed_partial", "passed_with_missing"}
                    or not (ROOT / (row.get("processed_file_path") or "")).is_file()):
                continue
            try:
                range_start, range_end = row.get("requested_date_range", "").split("/", 1)
                if date.fromisoformat(range_start) <= CLIMATE_NORMAL_START and date.fromisoformat(range_end) >= CLIMATE_NORMAL_END:
                    return True
            except ValueError:
                continue
    return False


def _profile_file(profile: dict, key: str) -> Path | None:
    relative_path = profile.get(key)
    if not relative_path:
        return None
    path = (ROOT / relative_path).resolve()
    if ROOT.resolve() not in path.parents:
        raise ValueError(f"Configured {key} path must stay inside the project")
    return path if path.is_file() else None


def _source_provenance(profile: dict, key: str, dataset: str, path: Path | None) -> dict:
    custom = profile.get("provenance", {}).get(key, {})
    if not custom:
        return {
            "dataset": dataset,
            "source_name": "Unspecified mapped source",
            "source_product": str(path.relative_to(ROOT)) if path else "",
            "data_type": "Mapped project dataset; data type is not configured.",
            "temporal_basis": "Not configured.",
            "spatial_basis": "Not configured.",
            "verification_status": "Add source, scope, units, and verification details to metadata/location_data.json.",
        }
    return {
        "dataset": dataset,
        "source_name": custom.get("source_name", "Unspecified mapped source"),
        "source_product": custom.get("source_product") or (str(path.relative_to(ROOT)) if path else ""),
        "source_urls": custom.get("source_urls", []),
        "data_type": custom.get("data_type", "Mapped project dataset; data type is not configured."),
        "temporal_basis": custom.get("temporal_basis", "Not configured."),
        "spatial_basis": custom.get("spatial_basis", "Not configured."),
        "verification_status": custom.get(
            "verification_status",
            "Add source, scope, units, and verification details to metadata/location_data.json.",
        ),
    }


def _location_climate(location_id: str, profile: dict) -> tuple[pd.DataFrame, dict | None]:
    """Use collected canonical climate for this location, then its configured summary fallback."""
    manifest_path = ROOT / "metadata" / "collection_manifest.csv"
    collected = []
    if manifest_path.is_file():
        with manifest_path.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                if (row.get("location_id") == location_id
                        and row.get("source_id") == "nasa_power_daily"
                        and row.get("validation_status") in {"passed", "passed_partial", "passed_with_missing"}):
                    path = ROOT / (row.get("processed_file_path") or "")
                    if path.is_file():
                        try:
                            frame = pd.read_csv(path)
                            if {"observation_date", "variable", "value"}.issubset(frame.columns):
                                collected.append(frame)
                        except (OSError, pd.errors.ParserError):
                            continue
    if collected:
        climate = pd.concat(collected, ignore_index=True)
        climate = climate.loc[climate["variable"].eq("air_temperature_2m_mean")].copy()
        climate["observation_date"] = pd.to_datetime(climate["observation_date"], errors="coerce")
        climate["AVG_TEMP"] = pd.to_numeric(climate["value"], errors="coerce")
        climate = climate.dropna(subset=["observation_date", "AVG_TEMP"])
        climate["MONTH"] = climate["observation_date"].dt.month
        climate["YEAR"] = climate["observation_date"].dt.year
        climate = climate.drop_duplicates(["observation_date"], keep="last")
        complete_months = climate.groupby(["YEAR", "MONTH"]).size()
        complete_months = complete_months[complete_months >= 20].index
        climate = climate.set_index(["YEAR", "MONTH"]).loc[complete_months].reset_index()
        return climate[["YEAR", "MONTH", "AVG_TEMP"]], {
            "dataset": "climate", "source_name": "NASA POWER",
            "source_product": "Location-specific canonical collection manifest",
            "data_type": "Gridded/derived meteorological estimates, not farm weather-station observations",
            "temporal_basis": "Monthly means calculated from collected daily records; months with fewer than 20 daily values are excluded.",
            "spatial_basis": f"Registered location {location_id}; source grid is parameter-specific.",
            "verification_status": "Loaded from validated canonical pipeline outputs for this location.",
        }
    fallback_path = _profile_file(profile, "climate_summary")
    if fallback_path:
        climate = pd.read_csv(fallback_path)
        provenance = _source_provenance(profile, "climate", "climate", fallback_path)
        provenance["spatial_basis"] = provenance.get("spatial_basis") or f"Configured reference for registered location {location_id}."
        return climate, provenance
    return pd.DataFrame(columns=["YEAR", "MONTH", "AVG_TEMP"]), None


def recommendation_for(payload: RecommendationRequest) -> dict:
    location = _registered_location(payload.location_id)
    profile = _location_profile(location)
    requirements_path = _profile_file(profile, "crop_requirements")
    calendar_path = _profile_file(profile, "crop_calendar")
    soil_path = _profile_file(profile, "soil_profile")
    rotation_path = _profile_file(profile, "rotation_practices")
    soil_statistics_path = _profile_file(profile, "rotation_soil_statistics")
    soil_suitability_path = _profile_file(profile, "rotation_soil_suitability")
    month_name = payload.planting_month.strip().title()
    if month_name not in MONTH_TO_NUM:
        raise ValueError(f"Choose a valid month: {', '.join(MONTHS)}")
    target_month = MONTH_TO_NUM[month_name]

    try:
        requirements, calendar, climate, soil = load_project_data(location["location_id"])
        climate, climate_provenance = _location_climate(location["location_id"], profile)
        rotation_table = pd.read_csv(rotation_path) if rotation_path else pd.DataFrame()
        soil_stats = pd.read_csv(soil_statistics_path, header=None) if soil_statistics_path else pd.DataFrame()
        soil_suitability = pd.read_csv(soil_suitability_path) if soil_suitability_path else pd.DataFrame()
    except (OSError, ImportError, pd.errors.ParserError, ValueError) as exc:
        raise RuntimeError(f"Could not load AGROVEX data: {exc}") from exc

    climate_normals = climate.groupby("MONTH", as_index=False).agg(AVG_TEMP=("AVG_TEMP", "mean"))
    climate_normals["MONTH"] = climate_normals["MONTH"].astype(int)
    if "YEAR" in climate:
        years_by_month = climate.groupby("MONTH")["YEAR"].nunique()
        usable_months = years_by_month[years_by_month >= 3].index
        climate_normals = climate_normals[climate_normals["MONTH"].isin(usable_months)]
    climate_normals_available = not climate_normals.empty
    estimated_soil = estimate_texture(soil)
    selected_texture = estimated_soil if payload.soil_texture == "Use location estimate" else payload.soil_texture

    local_reference_scope = bool(profile.get("crop_reference_scope") and calendar_path and requirements_path)

    # Build unique crop mappings, keeping source calendar entry and any alias warning.
    if not requirements.empty:
        requirements["CROP"] = requirements["CROP"].astype(str).str.strip()
        requirements["CROP_KEY"] = requirements["CROP"].str.casefold()
        requirements_by_key = requirements.set_index("CROP_KEY", drop=False)
    else:
        requirements_by_key = pd.DataFrame()
    mappings: list[dict] = []
    for source_crop in (calendar["CROP"].dropna().astype(str).unique()
                        if local_reference_scope and "CROP" in calendar else []):
        source_key = source_crop.casefold()
        if source_key in requirements_by_key.index:
            target_key = source_key
            note = "Exact crop-name match"
        elif source_key in CALENDAR_ALIASES:
            target_crop, note = CALENDAR_ALIASES[source_key]
            target_key = target_crop.casefold()
        else:
            continue
        if target_key in requirements_by_key.index:
            mappings.append({"source": source_crop, "key": target_key, "note": note})

    ranked: list[dict] = []
    for mapping in mappings:
        source_crop = mapping["source"]
        crop_key = mapping["key"]
        crop_calendar = calendar.loc[calendar["CROP"].eq(source_crop)]
        if crop_calendar.empty:
            continue
        row = crop_calendar.iloc[0]
        activities = str(row.get(month_name, "") or "").casefold()
        activity_set = {part.strip() for part in activities.split(",") if part.strip() and part.strip() != "nan"}
        if "sowing" not in activity_set:
            continue

        req = requirements_by_key.loc[crop_key]
        active_months = []
        for candidate_month in MONTHS:
            cell = row.get(candidate_month, "")
            if pd.isna(cell):
                continue
            activity_set_for_month = {part.strip().casefold() for part in str(cell).split(",")}
            if {"growth", "harvesting"} & activity_set_for_month:
                active_months.append(MONTH_TO_NUM[candidate_month])
        if not active_months:
            active_months = [target_month]

        min_temp = req.get("MIN_TEMP")
        max_temp = req.get("MAX_TEMP")
        relevant = climate_normals[climate_normals["MONTH"].isin(active_months)].dropna(subset=["AVG_TEMP"])
        if pd.notna(min_temp) and pd.notna(max_temp) and not relevant.empty:
            within = relevant["AVG_TEMP"].between(float(min_temp), float(max_temp))
            climate_pct = float(within.mean() * 100)
            climate_reason = f"Temperature normal in range for {int(within.sum())}/{len(within)} active month(s)"
        else:
            climate_pct = None
            climate_reason = "Temperature compatibility unavailable"

        soil_pct, soil_reason = soil_fit(req.get("SOIL_TEXTURE", ""), selected_texture)
        parts = []
        if climate_pct is not None:
            parts.append((SCORE_WEIGHTS["climate"], climate_pct))
        if soil_pct is not None:
            parts.append((SCORE_WEIGHTS["soil"], soil_pct))
        total_score = sum(weight * score for weight, score in parts) / sum(weight for weight, _ in parts) if parts else None

        cautions = [mapping["note"], climate_reason, soil_reason]
        if not payload.soil_tested:
            cautions.append("Farmer did not report a recent soil test; raster estimate/user-selected texture may not describe this plot")
        if payload.irrigation in {"Rain-fed / limited", "Not sure"}:
            cautions.append("Water adequacy was not scored; verify irrigation and crop water demand locally")
        if payload.previous_crop.strip():
            cautions.append(f"Previous crop reported as {payload.previous_crop.strip()}; rotation suggestions below use the supplied practice table")

        ranked.append({
            "crop": req["CROP"],
            "calendar_entry": source_crop,
            "score": round(total_score, 1) if total_score is not None else None,
            "climate_fit": round(climate_pct, 1) if climate_pct is not None else None,
            "soil_fit": round(soil_pct, 1) if soil_pct is not None else None,
            "active_months": [MONTHS[number - 1] for number in active_months],
            "temperature_range_c": [float(min_temp), float(max_temp)] if pd.notna(min_temp) and pd.notna(max_temp) else None,
            "water_requirement_reference": str(req.get("WATER_REQUIREMENT", "Unknown")),
            "reasons": cautions,
        })

    ranked.sort(key=lambda item: (item["score"] is None, -(item["score"] or 0), item["crop"]))
    if not local_reference_scope:
        summary = "Crop calendar and requirements are not configured for this location."
    elif not ranked:
        summary = f"The source crop calendar has no mapped candidate marked for sowing in {month_name}."
    elif all(item["score"] is None for item in ranked):
        summary = f"Crop calendar candidates are available for {month_name}, but local climate and soil evidence is insufficient to rank them."
    else:
        summary = (
            f"{ranked[0]['crop']} is the highest-ranked screening candidate for {month_name} "
            "under the provided inputs. This is not a validated yield or profit prediction."
        )

    rotation_model = load_rotation_model(rotation_table, rotation_path, location["location_id"]) if rotation_path and not rotation_table.empty else None
    rotations = (build_rotation_guidance(rotation_model, soil_stats, soil_suitability,
                                         payload.previous_crop.strip(), month_name, selected_texture)
                 if rotation_model and profile.get("rotation_reference_scope") else [])
    warnings = [
        "Crop and rotation references are loaded only from files explicitly mapped to the selected location in metadata/location_data.json.",
        "Climate data is location-specific when a validated collection exists; otherwise climate fit is left unscored rather than borrowed from another location.",
        "If no soil profile is mapped for this location, soil fit remains unscored unless the farmer provides a texture.",
        "Source/version/licence verification is incomplete for the active crop calendar, crop norms, rotation table, and soil rasters; see data_provenance.",
        "Water requirement periods and EC interpretation are unverified and are not scored.",
    ]
    data_provenance = []
    if calendar_path:
        data_provenance.append(_source_provenance(profile, "crop_calendar", "crop_calendar", calendar_path))
    if requirements_path:
        data_provenance.append(_source_provenance(profile, "crop_requirements", "crop_requirements", requirements_path))
    if rotation_path:
        data_provenance.append(_source_provenance(profile, "rotation", "rotation", rotation_path))
    data_provenance.append({
        "dataset": "location", "source_name": location["coordinate_source"],
        "source_product": location["location_id"],
        "data_type": f"{location['location_type']} reference, not a farm survey",
        "temporal_basis": "Registered location reference.",
        "spatial_basis": f"{location['latitude']}, {location['longitude']}",
        "verification_status": location["coordinate_verification_status"],
    })
    if climate_provenance:
        data_provenance.append(climate_provenance)
    if soil_path:
        data_provenance.append(_source_provenance(profile, "soil", "soil", soil_path))

    return {
        "location_id": location["location_id"],
        "location": _location_label(location),
        "planting_month": month_name,
        "crop_reference_scope": profile.get("crop_reference_scope", ""),
        "rotation_reference_scope": profile.get("rotation_reference_scope", ""),
        "soil_texture_used": selected_texture,
        "soil_texture_source": (
            "farmer input"
            if payload.soil_texture != "Use location estimate"
            else ("provisional nearby modeled raster; SoilGrids attribution and metadata unverified"
                  if soil_path else "unavailable for this location")
        ),
        "irrigation": payload.irrigation,
        "data_provenance": data_provenance,
        "summary": summary,
        "recommendations": ranked,
        "rotation_guidance": rotations,
        "reference_availability": {
            "crop": local_reference_scope,
            "rotation": bool(rotation_model and profile.get("rotation_reference_scope")),
            "climate": climate_normals_available,
            "soil": soil_path is not None,
        },
        "rotation_model_info": ({
            "type": rotation_model["model_type"],
            "training_system_count": rotation_model["training_system_count"],
            "training_transition_count": rotation_model["training_transition_count"],
            "listed_adjacent_transition_count": rotation_model["listed_adjacent_transition_count"],
            "assumed_cycle_wrap_count": rotation_model["assumed_cycle_wrap_count"],
        } if rotation_model else {"type": "unavailable", "training_system_count": 0, "training_transition_count": 0}),
        "warnings": warnings + ([] if local_reference_scope else ["No crop calendar and crop requirements are mapped to this location; crop recommendations are unavailable."])
                   + ([] if rotation_model and profile.get("rotation_reference_scope") else ["No rotation reference is mapped to this location; rotation recommendations are unavailable."]),
    }


def load_rotation_model(rotation_table: pd.DataFrame, rotation_path: Path | None = None,
                        location_id: str | None = None) -> dict:
    """Load the trained artifact when it matches the source; otherwise fit in memory."""
    if rotation_path is None:
        raise ValueError("A location-mapped rotation source path is required")
    source_hash = hashlib.sha256(rotation_path.read_bytes()).hexdigest()
    safe_id = "".join(char if char.isalnum() or char in "-_" else "_" for char in (location_id or "default"))
    artifact_path = ROOT / "models" / "rotation" / f"{safe_id}.json"
    if artifact_path.is_file():
        try:
            artifact = json.loads(artifact_path.read_text(encoding="utf-8"))
            if artifact.get("source_sha256") == source_hash and artifact.get("location_id") == location_id:
                return artifact
        except (OSError, json.JSONDecodeError):
            pass
    location = _registered_location(location_id)
    location_label = _location_label(location)
    model = fit_rotation_model(rotation_table, location_label=location_label,
                               source_name=str(rotation_path.relative_to(ROOT)))
    model["source_sha256"] = source_hash
    return model


def build_rotation_guidance(rotation_model: dict, soil_stats: pd.DataFrame,
                           soil_suitability: pd.DataFrame, previous_crop: str,
                           planting_month: str, soil_texture: str) -> list[dict]:
    """Add system-level soil context to trained transition-model predictions."""
    texture_shares = {
        system["system"]: share
        for system in rotation_model.get("systems", [])
        if (share := soil_texture_system_share(system["system"], soil_texture, soil_suitability)) is not None
    }
    results = predict_rotation(rotation_model, previous_crop, planting_month,
                               soil_texture=soil_texture, texture_evidence_shares=texture_shares)
    for item in results:
        item["soil_profile"] = soil_system_profile(item["system"], soil_stats)
        item["soil_suitability"] = soil_system_suitability(item["system"], soil_suitability)
        item["note"] = "Reference practice sequence; confirm field, water, market, and variety conditions locally."
    return results


def soil_texture_system_share(system: str, soil_texture: str, table: pd.DataFrame) -> float | None:
    """Read source share for a matching texture category; used as contextual tie-break only."""
    if table.empty or not soil_texture or soil_texture.casefold() in {"use location estimate", "other / unsure", "unknown"}:
        return None
    headers = [str(value).strip() for value in table.columns]
    abbrev = system.rsplit("(", 1)[-1].rstrip(") ").strip().casefold() if "(" in system else ""
    column = next((i for i, value in enumerate(headers)
                   if value.casefold() == system.casefold() or (abbrev and value.casefold() == abbrev)), None)
    if column is None:
        return None
    normalized_texture = " ".join(soil_texture.casefold().replace("%", " ").split())
    for _, row in table.iterrows():
        prop = str(row.iloc[0]).strip().casefold()
        status = str(row.iloc[1]).casefold().replace("(%)", " ").replace("%", " ")
        status = " ".join(status.split())
        if prop == "texture" and normalized_texture == status:
            value = pd.to_numeric(row.iloc[column], errors="coerce")
            return float(value) if pd.notna(value) else None
    return None


def soil_system_profile(system: str, table: pd.DataFrame) -> dict:
    if table.empty:
        return {}
    # System names in the workbook are labels in the first column; profile values
    # are surfaced as the published mean row for that system.
    target = system.casefold().split(" n =")[0].split("(")[0].strip()
    section = None
    for _, row in table.iterrows():
        first = str(row.iloc[0]).strip()
        if first and first.casefold() != "nan":
            section = first
        if str(row.iloc[1]).strip().casefold() == "mean" and section and target in section.casefold():
            values = [row.iloc[index] for index in range(2, min(len(row), 8))]
            values = [value.item() if hasattr(value, "item") else value for value in values]
            values += [None] * (6 - len(values))
            return dict(zip(("pH", "EC", "OM_pct", "TN_pct", "available_P_mg_kg", "exchangeable_K_mg_kg"), values))
    return {}


def soil_system_suitability(system: str, table: pd.DataFrame) -> list[dict]:
    if table.empty:
        return []
    headers = [str(value).strip() for value in table.columns]
    abbrev = system.rsplit("(", 1)[-1].rstrip(") ").strip().casefold() if "(" in system else ""
    column = next((i for i, value in enumerate(headers)
                   if value.casefold() == system.casefold() or (abbrev and value.casefold() == abbrev)), None)
    if column is None:
        return []
    entries = []
    last_property = ""
    for _, row in table.iterrows():
        prop = str(row.iloc[0]).strip()
        if prop and prop.casefold() != "nan":
            last_property = prop
        else:
            prop = last_property
        status = str(row.iloc[1]).replace("\n", " ").strip()
        value = pd.to_numeric(row.iloc[column], errors="coerce")
        if prop and status and status.casefold() != "nan" and pd.notna(value):
            entries.append({"property": prop, "status": status, "share_percent": str(value)})
    return entries


@app.get("/api/health")
def health():
    return {"status": "ok", "model_type": "location-aware rules-based crop screening with empirical rotation transitions"}


@app.get("/api/locations")
def locations():
    with (ROOT / "metadata" / "locations.csv").open(encoding="utf-8-sig", newline="") as stream:
        records = list(csv.DictReader(stream))
    results = []
    for record in records:
        try:
            location = _registered_location(record.get("location_id"))
        except ValueError:
            continue
        results.append({
            "location_id": location["location_id"],
            "label": _location_label(location),
            "country_code_iso3": location["country_code_iso3"],
            "administrative_region": location["administrative_region"],
        })
    return {"locations": results}


@app.post("/api/locations/search")
def search_locations(payload: LocationSearchRequest):
    try:
        results = _search_nominatim(payload.query)
    except urllib.error.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Place search returned HTTP {exc.code}.") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise HTTPException(status_code=503, detail=f"Place search is temporarily unavailable: {exc}") from exc
    except (json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(status_code=502, detail=f"Place search returned an unreadable response: {exc}") from exc
    return {
        "results": results,
        "attribution": "Place names and points © OpenStreetMap contributors, ODbL 1.0.",
    }


@app.post("/api/locations/select")
def select_location(payload: LocationSelectionRequest):
    candidate = _PLACE_SELECTIONS.get(payload.selection_token)
    if candidate is None:
        raise HTTPException(status_code=404, detail="That place selection expired. Search again.")
    location = _existing_place(candidate)
    is_new = location is None
    try:
        if is_new:
            location = register_location(candidate, ROOT / "metadata" / "locations.csv")
        profile = _location_profile(location)
        if _has_location_climate(location, profile):
            collection = {"status": "already_available", "message": "Climate data is already available for this place."}
        else:
            end_date = CLIMATE_NORMAL_END
            start_date = CLIMATE_NORMAL_START
            run = run_pipeline(
                location_id=location["location_id"],
                source_name="nasa_power_daily",
                start_date=start_date,
                end_date=end_date,
                root=ROOT,
            )
            collection = {
                "status": run["status"],
                "date_range": run["requested_date_range"],
                "sources": run["sources"],
            }
    except (OSError, ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=500, detail=f"Could not register the selected place or collect its data: {exc}") from exc
    return {
        "location": {
            "location_id": location["location_id"],
            "label": _location_label(location),
            "country_code_iso3": location["country_code_iso3"],
            "administrative_region": location["administrative_region"],
        },
        "registered": is_new,
        "coordinate_basis": "Representative place point; not a farm coordinate.",
        "collection": collection,
    }


@app.get("/api/options")
def options():
    return {"months": MONTHS, "soil_textures": [
        "Use location estimate", "Clay", "Silty clay", "Clay loam", "Silt loam",
        "Loam", "Sandy loam", "Sandy clay loam", "Sand", "Other / unsure"
    ], "irrigation_options": ["Canal / reliable", "Tube well", "Rain-fed / limited", "Not sure"]}


@app.post("/api/recommend")
def recommend(payload: RecommendationRequest):
    try:
        return recommendation_for(payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
