from datetime import date
import unittest
import csv
import json
import tempfile
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

from collect_nasa_power import _update_coverage, collect, load_location, load_source, normalize_response


class NasaPowerPipelineTests(unittest.TestCase):
    def setUp(self):
        self.location = load_location("PK-OKARA-REGION-001")
        self.source = {
            "source_name": "NASA POWER Daily Point API",
            "spatial_resolution": "Parameter-specific native grid",
        }
        self.payload = {
            "header": {"fill_value": -999.0},
            "parameters": {
                "T2M": {"units": "C"},
                "T2M_MAX": {"units": "C"},
                "T2M_MIN": {"units": "C"},
                "PRECTOTCORR": {"units": "mm/day"},
            },
            "properties": {
                "parameter": {
                    "T2M": {"20230101": 12.5},
                    "T2M_MAX": {"20230101": 20.0},
                    "T2M_MIN": {"20230101": 5.0},
                    "PRECTOTCORR": {"20230101": 1.25},
                },
            },
        }

    def test_source_registry_allows_live_verified_collection(self):
        source = load_source()
        self.assertEqual(source["status"], "live_verified")

    def test_normalizes_source_identity_units_and_values(self):
        rows, expected_count, missing_count = normalize_response(
            self.payload,
            self.location,
            self.source,
            date(2023, 1, 1),
            date(2023, 1, 1),
            "2026-11-15T00:00:00Z",
        )
        self.assertEqual(expected_count, 4)
        self.assertEqual(missing_count, 0)
        rainfall = next(row for row in rows if row["original_parameter"] == "PRECTOTCORR")
        self.assertEqual(rainfall["variable"], "precipitation_total")
        self.assertEqual(rainfall["value"], 1.25)
        self.assertEqual(rainfall["original_unit"], "mm/day")
        self.assertEqual(rainfall["source_name"], self.source["source_name"])

    def test_rejects_unexpected_units(self):
        self.payload["parameters"]["T2M"]["units"] = "K"
        with self.assertRaisesRegex(ValueError, "Unexpected unit for T2M"):
            normalize_response(
                self.payload,
                self.location,
                self.source,
                date(2023, 1, 1),
                date(2023, 1, 1),
                "2026-11-15T00:00:00Z",
            )

    def test_rejects_values_outside_variable_validation_rules(self):
        self.payload["properties"]["parameter"]["PRECTOTCORR"]["20230101"] = -0.5
        with self.assertRaisesRegex(ValueError, "below 0.0"):
            normalize_response(
                self.payload,
                self.location,
                self.source,
                date(2023, 1, 1),
                date(2023, 1, 1),
                "2026-11-15T00:00:00Z",
            )

    def test_marks_fill_values_as_missing_instead_of_zero(self):
        self.payload["properties"]["parameter"]["PRECTOTCORR"]["20230101"] = -999.0
        rows, expected_count, missing_count = normalize_response(
            self.payload,
            self.location,
            self.source,
            date(2023, 1, 1),
            date(2023, 1, 1),
            "2026-11-15T00:00:00Z",
        )
        rainfall = next(row for row in rows if row["original_parameter"] == "PRECTOTCORR")
        self.assertEqual(expected_count, 4)
        self.assertEqual(missing_count, 1)
        self.assertEqual(rainfall["value"], "")
        self.assertEqual(rainfall["quality_flag"], "missing_source_value")

    def test_coverage_upsert_keeps_one_current_status_per_location_and_source(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "source_coverage.csv"
            with patch("collect_nasa_power.COVERAGE_FILE", path):
                _update_coverage(
                    self.location["location_id"],
                    "nasa_power_daily",
                    "available",
                    "2026-11-15T00:00:00Z",
                    "2023-01-01/2023-01-01",
                    "Complete",
                    "run-1",
                )
                _update_coverage(
                    self.location["location_id"],
                    "nasa_power_daily",
                    "partially_available",
                    "2026-11-16T00:00:00Z",
                    "2023-01-01/2023-01-01",
                    "Missing source values",
                    "run-2",
                )
            with path.open(encoding="utf-8", newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["coverage_status"], "partially_available")
            self.assertEqual(rows[0]["run_id"], "run-2")

    def test_access_failure_records_status_without_nonexistent_output_paths(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            manifest_path = Path(temp_dir) / "collection_manifest.csv"
            coverage_path = Path(temp_dir) / "source_coverage.csv"
            with (
                patch("collect_nasa_power.MANIFEST_FILE", manifest_path),
                patch("collect_nasa_power.COVERAGE_FILE", coverage_path),
                patch("collect_nasa_power.urllib.request.urlopen", side_effect=URLError("offline")),
            ):
                with self.assertRaisesRegex(RuntimeError, "NASA POWER request failed"):
                    collect(
                        "PK-OKARA-REGION-001",
                        date(2023, 1, 1),
                        date(2023, 1, 1),
                    )

            with manifest_path.open(encoding="utf-8", newline="") as stream:
                manifest = next(csv.DictReader(stream))
            self.assertEqual(manifest["response_status"], "request_failed")
            self.assertEqual(manifest["raw_file_path"], "")
            self.assertEqual(manifest["processed_file_path"], "")
            with coverage_path.open(encoding="utf-8", newline="") as stream:
                coverage = list(csv.DictReader(stream))
            self.assertEqual(
                next(row for row in coverage if row["source_id"] == "nasa_power_daily")["coverage_status"],
                "access_failure",
            )

    def test_collection_keeps_partial_values_and_duplicate_runs_without_overwriting(self):
        self.payload["properties"]["parameter"]["PRECTOTCORR"]["20230101"] = -999.0
        response_body = json.dumps(self.payload).encode("utf-8")

        class Response:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return response_body

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            manifest_path = root / "metadata" / "collection_manifest.csv"
            coverage_path = root / "metadata" / "source_coverage.csv"
            with (
                patch("collect_nasa_power.ROOT", root),
                patch("collect_nasa_power.MANIFEST_FILE", manifest_path),
                patch("collect_nasa_power.COVERAGE_FILE", coverage_path),
                patch("collect_nasa_power.urllib.request.urlopen", return_value=Response()),
            ):
                first = collect("PK-OKARA-REGION-001", date(2023, 1, 1), date(2023, 1, 1))
                second = collect("PK-OKARA-REGION-001", date(2023, 1, 1), date(2023, 1, 1))
            self.assertNotEqual(first["run_id"], second["run_id"])
            self.assertNotEqual(first["raw_file_path"], second["raw_file_path"])
            self.assertEqual(first["validation_status"], "passed_with_missing")
            self.assertEqual(first["missing_record_count"], 1)
            self.assertTrue((root / first["raw_file_path"]).is_file())
            self.assertTrue((root / second["processed_file_path"]).is_file())
            with manifest_path.open(encoding="utf-8", newline="") as stream:
                manifests = list(csv.DictReader(stream))
            self.assertEqual(len(manifests), 2)
            with coverage_path.open(encoding="utf-8", newline="") as stream:
                coverage = next(csv.DictReader(stream))
            self.assertEqual(coverage["coverage_status"], "partially_available")
            self.assertEqual(coverage["run_id"], second["run_id"])


if __name__ == "__main__":
    unittest.main()
