"""Local API for the AGROVEX Okara crop-suitability screening prototype.

This is a transparent rules-based shortlist, not a supervised ML model or yield forecast.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Literal

import pandas as pd
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from rotation_model import fit_rotation_model, predict_rotation

ROOT = Path(__file__).resolve().parent
ROTATION_MODEL_FILE = ROOT / "agrovex_rotation_model.json"
MONTHS = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]
MONTH_TO_NUM = {month: i + 1 for i, month in enumerate(MONTHS)}

DATA_FILES = {
    "requirements": ROOT / "agrovex_crop_requirements.csv",
    "calendar": ROOT / "agrovex_crop_calendar_monthly.csv",
    "climate": ROOT / "okara_nasa_power_yearly_monthly_2016_2025.csv",
    "soil": ROOT / "okara_soil_depth_summary.csv",
    "rotation": ROOT / "Rotation practice table 1.csv",
    "soil_statistics": ROOT / "Soil statistics table 3.csv",
    "soil_suitability": ROOT / "Soil suitability table 2.csv",
}

DATA_PROVENANCE = [
    {
        "dataset": "location",
        "source_name": "OpenStreetMap Nominatim Search API; © OpenStreetMap contributors",
        "source_product": "Cached Okara city place lookup",
        "data_type": "Geocoded representative place reference, not a farm survey or field coordinate",
        "temporal_basis": "Place lookup rechecked 2026-11-15; OSM place records may change.",
        "spatial_basis": "30.8091281, 73.4493301; applies to the Okara city reference only.",
        "verification_status": "ODbL 1.0 attribution applies; coordinates are not suitable for farm-specific claims.",
    },
    {
        "dataset": "climate",
        "source_name": "NASA POWER",
        "source_product": "okara_nasa_power_yearly_monthly_2016_2025.csv",
        "data_type": "Gridded/derived meteorological estimates, not farm weather-station observations",
        "temporal_basis": "Daily source summarized by year and month for 2016-2025; the screener averages available years by month.",
        "spatial_basis": "Okara reference point; parameter-specific grids. Grid metadata is not retained in the active summary.",
        "verification_status": "Existing summary is separate from the new raw-response and collection-manifest pipeline.",
    },
    {
        "dataset": "soil",
        "source_name": "Existing project soil rasters (attributed to SoilGrids in project notes; not independently verified)",
        "source_product": "okara_soil_depth_summary.csv and source raster files in content/",
        "data_type": "Modeled soil-property predictions, not laboratory measurements",
        "temporal_basis": "Static prediction; model vintage is unknown.",
        "spatial_basis": "Nearby raster pixel; raw profile CSV records 30.8174579, 73.4438983. Raster resolution and metadata remain unverified.",
        "verification_status": "Source attribution, units, prediction quantile, depth metadata, and pixel mapping require verification.",
    },
    {
        "dataset": "crop_calendar",
        "source_name": "Existing AGROVEX Punjab crop calendar",
        "source_product": "agrovex_crop_calendar_monthly.csv",
        "data_type": "Regional crop timing reference, not exact farm sowing dates",
        "temporal_basis": "Monthly activity labels; source edition/reference period is unknown.",
        "spatial_basis": "Reported Punjab regional scope; original source citation and coverage require verification.",
        "verification_status": "Provisional local reference; original source, edition, and licence are not established in the repository.",
    },
    {
        "dataset": "crop_requirements",
        "source_name": "Existing AGROVEX crop requirement reference table",
        "source_product": "agrovex_crop_requirements.csv",
        "data_type": "Crop reference norms, not observed field outcomes",
        "temporal_basis": "Reference period and crop-stage basis are not established for each value.",
        "spatial_basis": "Reported Punjab reference scope; individual row sources require verification.",
        "verification_status": "Original citations and several unit/period definitions require verification; water norms are not scored.",
    },
    {
        "dataset": "rotation",
        "source_name": "AGROVEX supplied rotation practice table",
        "source_product": "Rotation practice table 1.csv",
        "data_type": "Documented reference sequences, not farm-by-year observed crop histories",
        "temporal_basis": "Sequence stage and sowing window are provided; source publication period is not established.",
        "spatial_basis": "Regional reference systems; original publication/source citation requires verification.",
        "verification_status": "Small reference corpus; last-to-first transitions are explicit model assumptions.",
    },
]

# Calendar-to-norm aliases are explicit because source crop names do not all match.
CALENDAR_ALIASES = {
    "gram + masoor": ("Gram", "Composite Gram + Masoor calendar mapped to Gram; uncertain"),
    "maize (a)": ("Maize", "Calendar source entry Maize (A); suffix not decoded"),
    "maize (s)": ("Maize", "Calendar source entry Maize (S); suffix not decoded"),
}
SCORE_WEIGHTS = {"climate": 0.60, "soil": 0.40}

app = FastAPI(title="AGROVEX Okara Crop Screener", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class RecommendationRequest(BaseModel):
    planting_month: str
    soil_texture: Literal[
        "Use Okara estimate", "Clay", "Silty clay", "Clay loam", "Silt loam",
        "Loam", "Sandy loam", "Sandy clay loam", "Sand", "Other / unsure",
    ] = "Use Okara estimate"
    irrigation: Literal["Canal / reliable", "Tube well", "Rain-fed / limited", "Not sure"] = "Not sure"
    soil_tested: bool = False
    previous_crop: str = Field(default="", max_length=80)


def load_project_data() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    missing = [str(path) for path in DATA_FILES.values() if not path.is_file()]
    if missing:
        raise FileNotFoundError("Required AGROVEX data file(s) missing: " + ", ".join(missing))

    requirements = pd.read_csv(DATA_FILES["requirements"])
    calendar = pd.read_csv(DATA_FILES["calendar"])
    climate = pd.read_csv(DATA_FILES["climate"])
    soil = pd.read_csv(DATA_FILES["soil"])

    requirements["CROP"] = requirements["CROP"].astype(str).str.strip()
    requirements["CROP_KEY"] = requirements["CROP"].str.casefold()
    for col in ("MIN_TEMP", "MAX_TEMP"):
        requirements[col] = pd.to_numeric(requirements[col], errors="coerce")
    calendar["CROP"] = calendar["CROP"].astype(str).str.strip()
    soil["DEPTH"] = soil["DEPTH"].astype(str).str.strip()
    for col in ("Clay", "Sand", "Silt"):
        if col in soil:
            soil[col] = pd.to_numeric(soil[col], errors="coerce")
    for col in ("YEAR", "MONTH", "AVG_TEMP"):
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
    if normalized in {"use okara estimate", "other / unsure", "unknown"}:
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


def recommendation_for(payload: RecommendationRequest) -> dict:
    month_name = payload.planting_month.strip().title()
    if month_name not in MONTH_TO_NUM:
        raise ValueError(f"Choose a valid month: {', '.join(MONTHS)}")
    target_month = MONTH_TO_NUM[month_name]

    try:
        requirements, calendar, climate, soil = load_project_data()
        rotation_table = pd.read_csv(DATA_FILES["rotation"])
        soil_stats = pd.read_csv(DATA_FILES["soil_statistics"], header=None)
        soil_suitability = pd.read_csv(DATA_FILES["soil_suitability"])
    except (OSError, ImportError, pd.errors.ParserError, ValueError) as exc:
        raise RuntimeError(f"Could not load AGROVEX data: {exc}") from exc

    climate_normals = climate.groupby("MONTH", as_index=False).agg(AVG_TEMP=("AVG_TEMP", "mean"))
    climate_normals["MONTH"] = climate_normals["MONTH"].astype(int)
    estimated_soil = estimate_texture(soil)
    selected_texture = estimated_soil if payload.soil_texture == "Use Okara estimate" else payload.soil_texture

    # Build unique crop mappings, keeping source calendar entry and any alias warning.
    requirements_by_key = requirements.set_index("CROP_KEY", drop=False)
    mappings: list[dict] = []
    for source_crop in calendar["CROP"].dropna().astype(str).unique():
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

    ranked.sort(key=lambda item: (-1 if item["score"] is None else -item["score"], item["crop"]))
    if not ranked:
        summary = f"The source crop calendar has no mapped candidate marked for sowing in {month_name}."
    else:
        summary = (
            f"{ranked[0]['crop']} is the highest-ranked screening candidate for {month_name} "
            "under the provided inputs. This is not a validated yield or profit prediction."
        )

    rotation_model = load_rotation_model(rotation_table)
    rotations = build_rotation_guidance(rotation_model, soil_stats, soil_suitability,
                                        payload.previous_crop.strip(), month_name, selected_texture)
    warnings = [
        "Prototype ranking uses source crop norms, a regional calendar, gridded climate normals, and modeled soil estimates.",
        "Not trained or validated against Okara farm outcomes; scores are relative screening indices, not probabilities.",
        "Rotation and soil-system tables describe reference cropping systems, not guaranteed field outcomes.",
        "Source/version/licence verification is incomplete for the active crop calendar, crop norms, rotation table, and soil rasters; see data_provenance.",
        "The active climate summary does not contain its native grid metadata or a link to the raw response and collection manifest.",
        "Water requirement periods and EC interpretation are unverified and are not scored.",
    ]
    return {
        "location": "Okara, Punjab, Pakistan",
        "planting_month": month_name,
        "soil_texture_used": selected_texture,
        "soil_texture_source": (
            "farmer input"
            if payload.soil_texture != "Use Okara estimate"
            else "provisional nearby modeled raster; SoilGrids attribution and metadata unverified"
        ),
        "irrigation": payload.irrigation,
        "data_provenance": DATA_PROVENANCE,
        "summary": summary,
        "recommendations": ranked,
        "rotation_guidance": rotations,
        "rotation_model_info": {
            "type": rotation_model["model_type"],
            "training_system_count": rotation_model["training_system_count"],
            "training_transition_count": rotation_model["training_transition_count"],
            "listed_adjacent_transition_count": rotation_model["listed_adjacent_transition_count"],
            "assumed_cycle_wrap_count": rotation_model["assumed_cycle_wrap_count"],
        },
        "warnings": warnings,
    }


def load_rotation_model(rotation_table: pd.DataFrame) -> dict:
    """Load the trained artifact when it matches the source; otherwise fit in memory."""
    source_hash = hashlib.sha256(DATA_FILES["rotation"].read_bytes()).hexdigest()
    if ROTATION_MODEL_FILE.is_file():
        try:
            artifact = json.loads(ROTATION_MODEL_FILE.read_text(encoding="utf-8"))
            if artifact.get("source_sha256") == source_hash:
                return artifact
        except (OSError, json.JSONDecodeError):
            pass
    model = fit_rotation_model(rotation_table)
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
    if table.empty or not soil_texture or soil_texture.casefold() in {"use okara estimate", "other / unsure", "unknown"}:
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
    return {"status": "ok", "location": "Okara, Punjab, Pakistan", "model_type": "rules-based crop screening with empirical rotation transitions"}


@app.get("/api/options")
def options():
    return {"months": MONTHS, "soil_textures": [
        "Use Okara estimate", "Clay", "Silty clay", "Clay loam", "Silt loam",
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
