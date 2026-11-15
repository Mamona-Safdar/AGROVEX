"""Train and write the AGROVEX empirical crop-transition model artifact."""
from __future__ import annotations

import hashlib
import json
import argparse
import csv
from pathlib import Path

import pandas as pd

from agrovex_pipeline.location_data import load_location_data_profile
from rotation_model import fit_rotation_model

ROOT = Path(__file__).resolve().parent


def main() -> None:
    parser = argparse.ArgumentParser(description="Train a location-mapped rotation reference model")
    parser.add_argument("--location-id", help="Registered location ID; defaults to the first active location")
    args = parser.parse_args()
    with (ROOT / "metadata" / "locations.csv").open(encoding="utf-8-sig", newline="") as stream:
        locations = {row["location_id"]: row for row in csv.DictReader(stream)}
    location_id = args.location_id or next(
        (key for key, value in locations.items() if value.get("status", "").casefold() == "active"), ""
    )
    location = locations.get(location_id)
    if not location or location.get("status", "").casefold() != "active":
        raise SystemExit(f"Unknown or inactive location: {location_id}")
    if not location.get("coordinate_verification_status", "").startswith("verified_"):
        raise SystemExit(f"Location coordinates are not verified: {location_id}")
    profile = load_location_data_profile(location, ROOT / "metadata" / "location_data.json")
    mapped_source = profile.get("rotation_practices")
    source = (ROOT / mapped_source).resolve() if mapped_source else None
    if source and ROOT.resolve() not in source.parents:
        raise SystemExit("Configured rotation source must remain inside the project")
    if source is None:
        raise SystemExit(f"No rotation_practices file is mapped for {location_id} in metadata/location_data.json")
    output_dir = ROOT / "models" / "rotation"
    output_dir.mkdir(parents=True, exist_ok=True)
    safe_id = "".join(char if char.isalnum() or char in "-_" else "_" for char in location_id)
    output = output_dir / f"{safe_id}.json"
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    location_parts = [location.get("locality", ""), location.get("district", ""),
                      location.get("administrative_region", ""), location.get("country", "")]
    location_label = ", ".join(dict.fromkeys(part.strip() for part in location_parts if part.strip()))
    model = fit_rotation_model(pd.read_csv(source), location_label=location_label,
                               source_name=str(source.relative_to(ROOT)))
    model["location_id"] = location_id
    model["reference_scope"] = profile.get("rotation_reference_scope", "")
    model["source_file"] = str(source.relative_to(ROOT))
    model["source_sha256"] = source_hash
    model["training_note"] = (
        f"Empirical transition frequencies from the location-mapped reference file {source.relative_to(ROOT)}. "
        "This reference corpus is not field-outcome training data and has not "
        "been validated as a farm-level predictive model."
    )
    output.write_text(json.dumps(model, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Trained {model['model_name']}")
    print(f"Source systems: {model['training_system_count']}")
    print(f"Sequence stages: {model['training_stage_count']}")
    print(f"Listed adjacent transitions: {model['listed_adjacent_transition_count']}")
    print(f"Assumed cycle-wrap transitions: {model['assumed_cycle_wrap_count']}")
    print(f"Model artifact: {output}")
    print("Note: these frequencies describe the supplied reference table, not validated farm outcomes.")


if __name__ == "__main__":
    main()
