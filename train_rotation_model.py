"""Train and write the AGROVEX empirical crop-transition model artifact."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd

from rotation_model import fit_rotation_model

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "Rotation practice table 1.csv"
OUTPUT = ROOT / "agrovex_rotation_model.json"


def main() -> None:
    if not SOURCE.is_file():
        raise FileNotFoundError(f"Rotation training CSV not found: {SOURCE}")
    source_hash = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    model = fit_rotation_model(pd.read_csv(SOURCE))
    model["source_sha256"] = source_hash
    model["training_note"] = (
        "Empirical transition frequencies from five documented cropping systems. "
        "This small reference corpus is not field-outcome training data and has not "
        "been validated as a farm-level predictive model."
    )
    OUTPUT.write_text(json.dumps(model, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Trained {model['model_name']}")
    print(f"Source systems: {model['training_system_count']}")
    print(f"Sequence stages: {model['training_stage_count']}")
    print(f"Listed adjacent transitions: {model['listed_adjacent_transition_count']}")
    print(f"Assumed cycle-wrap transitions: {model['assumed_cycle_wrap_count']}")
    print(f"Model artifact: {OUTPUT}")
    print("Note: these frequencies describe the supplied reference table, not validated farm outcomes.")


if __name__ == "__main__":
    main()
