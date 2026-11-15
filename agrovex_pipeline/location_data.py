"""Resolve shared regional references and location-specific dataset mappings."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Mapping


ROOT = Path(__file__).resolve().parents[1]
LOCATION_DATA_FILE = ROOT / "metadata" / "location_data.json"


def load_location_data_profile(
    location: Mapping[str, object],
    path: Path = LOCATION_DATA_FILE,
) -> dict:
    """Merge a regional reference profile with a more specific location profile.

    Regional profiles may provide crop/rotation references. Climate and soil
    profiles should be attached to an exact location unless their source is
    explicitly designed for a wider area.
    """
    try:
        catalog = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    country_code = str(location.get("country_code_iso3", "")).strip().upper()
    region_key = "|".join((
        country_code,
        str(location.get("administrative_region", "")).strip().casefold(),
    ))
    national = catalog.get("countries", {}).get(country_code, {})
    regional = catalog.get("regions", {}).get(region_key, {})
    specific = catalog.get("locations", {}).get(str(location.get("location_id", "")), {})
    merged = {**national, **regional, **specific}
    merged["provenance"] = {
        **national.get("provenance", {}),
        **regional.get("provenance", {}),
        **specific.get("provenance", {}),
    }
    return merged
