"""Collect configured AGROVEX sources or validate a canonical manual import."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from agrovex_pipeline.manual_import import import_canonical_csv
from agrovex_pipeline.orchestration import run_pipeline_many
from agrovex_pipeline.registry import ROOT, register_location


def _default_dates() -> tuple[date, date]:
    end = datetime.now(timezone.utc).date() - timedelta(days=1)
    return end - timedelta(days=6), end


def main() -> int:
    default_start, default_end = _default_dates()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--location-id", action="append", default=[], help="Registered location ID; may be repeated")
    parser.add_argument("--location-ids", nargs="+", default=[], help="One or more registered location IDs")
    parser.add_argument("--source", nargs="+", default=["nasa_power"], help="One or more configured source IDs, nasa_power, or all")
    parser.add_argument("--start-date", type=date.fromisoformat, default=default_start)
    parser.add_argument("--end-date", type=date.fromisoformat, default=default_end)
    parser.add_argument("--dry-run", action="store_true", help="Validate and report planned collectors without retrieving or writing collection data")
    parser.add_argument("--register-location-file", type=Path, help="Register one location from a JSON object")
    parser.add_argument("--import-file", type=Path, help="Import a canonical CSV while preserving its raw copy")
    parser.add_argument("--category", help="Canonical category for --import-file")
    parser.add_argument("--source-id", help="Registered provenance source ID for --import-file")
    args = parser.parse_args()
    location_ids = args.location_id + args.location_ids

    try:
        if args.dry_run and (args.register_location_file or args.import_file):
            parser.error("--dry-run applies only to collection runs")
        if args.register_location_file:
            record = json.loads(args.register_location_file.read_text(encoding="utf-8"))
            location = register_location(record)
            print(json.dumps({"status": "registered", "location": location}, indent=2))
            return 0
        if args.import_file:
            if len(location_ids) != 1 or not args.category or not args.source_id:
                parser.error("--import-file requires --location-id, --category, and --source-id")
            result = import_canonical_csv(
                source_file=args.import_file,
                category=args.category,
                source_id=args.source_id,
                location_id=location_ids[0],
            )
            print(json.dumps({"status": result["validation_status"], "manifest": result}, indent=2))
            return 0
        if not location_ids:
            parser.error("--location-id or --location-ids is required unless --register-location-file is used")
        result = run_pipeline_many(
            location_ids=location_ids,
            source_names=args.source,
            start_date=args.start_date,
            end_date=args.end_date,
            dry_run=args.dry_run,
        )
        print(json.dumps(result, indent=2))
        return 1 if result["status"] == "failed" else 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"Pipeline error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
