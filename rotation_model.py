"""Small, explainable transition model trained from AGROVEX rotation practice rows.

This model learns empirical crop-to-crop transition counts from the documented
systems. It is intentionally not a neural model: the current source has five
systems, so a high-capacity sequence learner would overfit and have no meaningful
held-out validation set.
"""
from __future__ import annotations

import calendar
import re
from collections import Counter
from typing import Any

MONTH_LOOKUP = {name.casefold(): number for number, name in enumerate(calendar.month_name) if name}
MONTH_LOOKUP.update({name.casefold(): number for number, name in enumerate(calendar.month_abbr) if name})


def _month_numbers(sowing: str) -> list[int]:
    text = str(sowing or "")
    found: list[int] = []
    for token in re.findall(r"[A-Za-z]+", text):
        month = MONTH_LOOKUP.get(token.casefold())
        if month and month not in found:
            found.append(month)
    return found


def _crop_key(value: str) -> str:
    value = re.sub(r"\([^)]*\)", " ", str(value).casefold())
    return " ".join(re.findall(r"[a-z0-9]+", value))


def fit_rotation_model(rotation_table) -> dict[str, Any]:
    """Fit an empirical transition-frequency model from the practice workbook."""
    table = rotation_table.fillna("")
    systems: list[dict[str, Any]] = []
    current_name = ""
    for _, row in table.iterrows():
        name = str(row.iloc[0]).strip()
        if name:
            current_name = name
        crop = str(row.iloc[1]).strip() if len(row) > 1 else ""
        if not current_name or not crop or crop.casefold() in {"crops", "nan"}:
            continue
        systems_by_name = {system["system"]: system for system in systems}
        system = systems_by_name.get(current_name)
        if system is None:
            system = {"system": current_name, "sequence": []}
            systems.append(system)
        get = lambda position: str(row.iloc[position]).strip() if len(row) > position else ""
        system["sequence"].append({
            "crop": crop,
            "sowing": get(2),
            "sowing_months": _month_numbers(get(2)),
            "tillage": get(3),
            "fertilization": get(4),
            "irrigation": get(5),
            "pest_management": get(6),
            "harvest": get(7),
        })

    transitions = []
    observed_transition_count = 0
    cycle_assumed_transition_count = 0
    for system in systems:
        sequence = system["sequence"]
        if len(sequence) < 2:
            continue
        # A named cropping system is treated as a repeating cycle. The wraparound
        # transition represents the next cycle after the final listed crop.
        for index, current in enumerate(sequence):
            following = sequence[(index + 1) % len(sequence)]
            is_cycle_wrap = index == len(sequence) - 1
            if is_cycle_wrap:
                cycle_assumed_transition_count += 1
            else:
                observed_transition_count += 1
            transitions.append({
                "system": system["system"],
                "from_crop": current["crop"],
                "from_key": _crop_key(current["crop"]),
                "to_crop": following["crop"],
                "to_key": _crop_key(following["crop"]),
                "to_sowing": following["sowing"],
                "to_sowing_months": following["sowing_months"],
                "transition_basis": "assumed_cycle_wrap" if is_cycle_wrap else "listed_adjacent_stages",
                "sequence": sequence,
            })

    edge_counts = Counter((edge["from_key"], edge["to_key"]) for edge in transitions)
    crop_counts = Counter(edge["to_key"] for edge in transitions)
    return {
        "model_name": "AGROVEX empirical crop-transition recommender",
        "model_version": 1,
        "model_type": "empirical transition-frequency model",
        "region": "Okara, Punjab, Pakistan",
        "source": "Rotation practice table 1.csv",
        "cycle_assumption": "Listed system sequences repeat; last stage transitions to first stage.",
        "training_system_count": len(systems),
        "training_stage_count": sum(len(system["sequence"]) for system in systems),
        "training_transition_count": len(transitions),
        "listed_adjacent_transition_count": observed_transition_count,
        "assumed_cycle_wrap_count": cycle_assumed_transition_count,
        "destination_crop_counts": dict(crop_counts),
        "edge_counts": {f"{source}|||{target}": count for (source, target), count in edge_counts.items()},
        "systems": systems,
        "transitions": transitions,
    }


def _month_gap(month: int, sowing_months: list[int]) -> int:
    if not sowing_months:
        return 12
    return min((candidate - month) % 12 for candidate in sowing_months)


def _previous_match(query: str, crop_key: str) -> bool:
    key = _crop_key(query)
    if not key:
        return False
    if key == crop_key:
        return True
    return key in crop_key or crop_key in key


def predict_rotation(model: dict[str, Any], previous_crop: str, planting_month: str, limit: int = 3,
                     soil_texture: str = "", texture_evidence_shares: dict[str, float] | None = None) -> list[dict[str, Any]]:
    """Recommend a source-backed next stage, with explicit fallback basis.

    A populated model always yields at least one reference. When exact month and
    previous-crop evidence are absent, it uses the nearest upcoming documented
    sowing window, then the most frequently observed destination as a last resort.
    """
    transitions = model.get("transitions", [])
    if not transitions:
        return []
    month_number = MONTH_LOOKUP.get(str(planting_month).casefold())
    previous_crop = str(previous_crop or "").strip()
    prior_edges = [edge for edge in transitions if _previous_match(previous_crop, edge["from_key"])] if previous_crop else []
    evidence_source = prior_edges if prior_edges else transitions
    exact_month = [edge for edge in evidence_source if month_number in edge["to_sowing_months"]] if month_number else []

    if exact_month:
        candidates = exact_month
        if prior_edges:
            match_mode = "previous_crop_and_month"
            match_note = f"Matched the previous crop and the requested {planting_month} sowing window in the source sequence."
        else:
            match_mode = "month_reference"
            match_note = f"Matched a documented {planting_month} sowing window; no exact previous-crop transition was available."
    else:
        gaps = {id(edge): _month_gap(month_number, edge["to_sowing_months"]) for edge in evidence_source} if month_number else {}
        nearest_gap = min(gaps.values()) if gaps else 12
        candidates = [edge for edge in evidence_source if gaps.get(id(edge), 12) == nearest_gap]
        if prior_edges:
            match_mode = "previous_crop_nearest_window"
            match_note = f"Used the observed next-crop transition after {previous_crop}; the selected month has no matching window in that transition, so this is the nearest upcoming documented window."
        elif previous_crop:
            match_mode = "most_common_nearest_window"
            match_note = f"No transition for {previous_crop} was found. Used the nearest upcoming sowing window from the available systems."
        else:
            match_mode = "most_common_nearest_window"
            match_note = f"No source window is listed for {planting_month}; showing the nearest upcoming documented sowing window."

    destination_counts = model.get("destination_crop_counts", {})
    edge_counts = model.get("edge_counts", {})
    texture_evidence_shares = texture_evidence_shares or {}
    ranked = sorted(candidates, key=lambda edge: (
        -edge_counts.get(f"{edge['from_key']}|||{edge['to_key']}", 0),
        -texture_evidence_shares.get(edge["system"], -1),
        -destination_counts.get(edge["to_key"], 0),
        edge["system"],
    ))

    results = []
    seen_systems = set()
    for edge in ranked:
        if edge["system"] in seen_systems:
            continue
        seen_systems.add(edge["system"])
        support = edge_counts.get(f"{edge['from_key']}|||{edge['to_key']}", 0)
        results.append({
            "system": edge["system"],
            "next_crop": edge["to_crop"],
            "sowing_window": edge["to_sowing"],
            "sequence": edge["sequence"],
            "source": model.get("source", "rotation practice data"),
            "match_mode": match_mode,
            "match_note": match_note,
            "sowing_window_matches": bool(month_number in edge["to_sowing_months"]) if month_number else False,
            "transition_support": support,
            "transition_basis": edge["transition_basis"],
            "soil_texture_evidence_share": texture_evidence_shares.get(edge["system"]),
            "soil_texture_used_for_context": soil_texture,
            "training_system_count": model.get("training_system_count", 0),
        })
        if len(results) >= limit:
            break
    return results
