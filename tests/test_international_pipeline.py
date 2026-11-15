import csv
import json
import shutil
import tempfile
import unittest
import urllib.error
from datetime import date
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import collect_nasa_power
from agrovex_pipeline.errors import SourceAccessError
from agrovex_pipeline.manual_import import import_canonical_csv
from agrovex_pipeline.orchestration import run_pipeline, run_pipeline_many
from agrovex_pipeline.quality import check_compatibility, load_schemas, validate_records
from agrovex_pipeline.registry import LOCATION_FIELDS, register_location, validate_location
from agrovex_pipeline.sources.soilgrids_wcs import collect as collect_soilgrids
from agrovex_pipeline.sources.wosis_wfs import collect as collect_wosis, build_request_url
from PIL import Image


ROOT = Path(__file__).resolve().parents[1]


def valid_location(location_id="IN-PUNJAB-001"):
    return {
        "location_id": location_id,
        "country": "India",
        "country_code_iso3": "IND",
        "administrative_region": "Punjab",
        "district": "Ludhiana",
        "locality": "Ludhiana",
        "latitude": "30.9000",
        "longitude": "75.8500",
        "location_type": "district_reference",
        "agro_ecological_zone": "",
        "elevation_m": "",
        "irrigation_context": "",
        "timezone": "Asia/Kolkata",
        "coordinate_source": "test fixture",
        "coordinate_verification_status": "verified_test_fixture",
        "status": "active",
    }


def setup_metadata(root: Path) -> None:
    (root / "metadata").mkdir(parents=True, exist_ok=True)
    for name in (
        "locations.csv",
        "source_registry.csv",
        "canonical_schemas.json",
        "pipeline_config.json",
    ):
        shutil.copy2(ROOT / "metadata" / name, root / "metadata" / name)


class InternationalRegistryTests(unittest.TestCase):
    def test_validates_iso3_country_pair_and_geographic_bounds(self):
        self.assertEqual(validate_location(valid_location())["country_code_iso3"], "IND")
        mismatch = valid_location()
        mismatch["country_code_iso3"] = "PAK"
        with self.assertRaisesRegex(ValueError, "does not match ISO3"):
            validate_location(mismatch)
        out_of_bounds = valid_location()
        out_of_bounds["latitude"] = "91"
        with self.assertRaisesRegex(ValueError, "Latitude"):
            validate_location(out_of_bounds)

    def test_registers_multiple_countries_without_duplicate_ids(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "locations.csv"
            first = register_location(valid_location(), path)
            second = valid_location("BR-SP-001")
            second.update({
                "country": "Brazil",
                "country_code_iso3": "BRA",
                "administrative_region": "Sao Paulo",
                "district": "",
                "locality": "Campinas",
                "latitude": "-22.9056",
                "longitude": "-47.0608",
                "timezone": "America/Sao_Paulo",
            })
            register_location(second, path)
            with path.open(encoding="utf-8", newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["location_id"], first["location_id"])
            with self.assertRaisesRegex(ValueError, "already exists"):
                register_location(valid_location(), path)
            self.assertEqual(tuple(rows[0]), LOCATION_FIELDS)


class QualityValidationTests(unittest.TestCase):
    def test_canonical_climate_accepts_missing_values_but_rejects_bad_units(self):
        record = {
            "location_id": "PK-OKARA-REGION-001",
            "observation_date": "2023-01-01",
            "variable": "precipitation_total",
            "value": "",
            "original_parameter": "PRECTOTCORR",
            "original_unit": "mm/day",
            "standardized_unit": "mm/day",
            "temporal_resolution": "daily",
            "source_name": "NASA POWER Daily Point API",
            "source_product": "Daily point",
            "spatial_resolution": "native grid",
            "quality_flag": "missing_source_value",
            "collection_timestamp_utc": "2026-11-15T00:00:00Z",
        }
        schemas = load_schemas()
        self.assertEqual(validate_records("climate", [record], schemas), 1)
        invalid = dict(record, value="2", original_unit="inches")
        with self.assertRaisesRegex(ValueError, "invalid units"):
            validate_records("climate", [invalid], schemas)

    def test_soil_depths_and_evidence_types_are_not_silently_combined(self):
        compatible = check_compatibility([
            {"data_type": "modeled", "observation_or_prediction": "prediction", "depth_interval": "0-5 cm"},
            {"data_type": "measured", "observation_or_prediction": "observation", "depth_interval": "5-15 cm"},
        ])
        self.assertFalse(compatible["compatible"])
        self.assertTrue(any("soil observations" in item for item in compatible["incompatibilities"]))


class ManualImportTests(unittest.TestCase):
    def _write_climate_file(self, path: Path, value: str, unit="mm/day") -> None:
        fields = load_schemas()["climate"]
        row = {
            "location_id": "PK-OKARA-REGION-001",
            "observation_date": "2023-01-01",
            "variable": "precipitation_total",
            "value": value,
            "original_parameter": "PRECTOTCORR",
            "original_unit": unit,
            "standardized_unit": "mm/day",
            "temporal_resolution": "daily",
            "source_name": "NASA POWER Daily Point API",
            "source_product": "Imported test fixture",
            "spatial_resolution": "native grid",
            "quality_flag": "missing_source_value" if value == "" else "valid",
            "collection_timestamp_utc": "2026-11-15T00:00:00Z",
        }
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerow(row)

    def test_import_preserves_raw_file_and_records_missing_value(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            setup_metadata(root)
            source = root / "download.csv"
            self._write_climate_file(source, "")
            result = import_canonical_csv(
                source_file=source,
                category="climate",
                source_id="nasa_power_daily",
                location_id="PK-OKARA-REGION-001",
                root=root,
            )
            raw_path = root / result["raw_file_path"]
            processed_path = root / result["processed_file_path"]
            self.assertEqual(raw_path.read_bytes(), source.read_bytes())
            self.assertTrue(processed_path.is_file())
            self.assertEqual(result["missing_record_count"], 1)
            self.assertEqual(result["validation_status"], "passed_with_missing")
            with (root / "metadata" / "collection_manifest.csv").open(newline="", encoding="utf-8") as stream:
                manifest = list(csv.DictReader(stream))
            self.assertEqual(manifest[0]["validation_status"], "passed_with_missing")

    def test_invalid_manual_data_is_preserved_and_reported_as_failed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            setup_metadata(root)
            source = root / "download.csv"
            self._write_climate_file(source, "3", unit="inches")
            with self.assertRaisesRegex(ValueError, "invalid units"):
                import_canonical_csv(
                    source_file=source,
                    category="climate",
                    source_id="nasa_power_daily",
                    location_id="PK-OKARA-REGION-001",
                    root=root,
                )
            raw_files = list((root / "data" / "raw" / "manual_imports").glob("*.csv"))
            self.assertEqual(len(raw_files), 1)
            with (root / "metadata" / "collection_manifest.csv").open(newline="", encoding="utf-8") as stream:
                manifest = next(csv.DictReader(stream))
            self.assertEqual(manifest["validation_status"], "failed")

    def test_crop_reference_import_preserves_provenance_and_pending_source_status(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            setup_metadata(root)
            source = root / "crop_reference.csv"
            row = {
                "crop_id": "wheat",
                "crop_name": "Wheat",
                "scientific_name": "Triticum aestivum",
                "country_code_iso3": "PAK",
                "administrative_region": "Punjab",
                "agro_ecological_zone": "test zone",
                "variable": "growing_duration",
                "min_value": "120",
                "max_value": "150",
                "unit": "days",
                "definition": "Test fixture duration range; not a recommendation.",
                "source_name": "FAOSTAT",
                "source_reference": "https://example.invalid/test-fixture",
                "publication_date": "2020",
                "licence": "Test fixture licence",
                "geographic_scope": "Punjab, Pakistan",
                "crop_stage": "whole crop",
                "reference_year": "2020",
                "evidence_type": "physiological_requirement",
                "verification_status": "test_fixture",
            }
            fields = load_schemas()["crop_reference"]
            with source.open("w", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=fields)
                writer.writeheader()
                writer.writerow(row)
            result = import_canonical_csv(
                source_file=source,
                category="crop_reference",
                source_id="faostat",
                location_id="PK-OKARA-REGION-001",
                root=root,
            )
            self.assertEqual(result["validation_status"], "passed")
            self.assertIn("provenance/access review is incomplete", result["error_message"])
            with (root / result["processed_file_path"]).open(encoding="utf-8", newline="") as stream:
                imported = next(csv.DictReader(stream))
            self.assertEqual(imported["unit"], "days")
            self.assertEqual(imported["evidence_type"], "physiological_requirement")
            self.assertEqual(imported["licence"], "Test fixture licence")
            with (root / "metadata" / "source_coverage.csv").open(encoding="utf-8", newline="") as stream:
                coverage = next(csv.DictReader(stream))
            self.assertEqual(coverage["coverage_status"], "requires_verification")


class OrchestrationTests(unittest.TestCase):
    def test_all_reports_implemented_and_unimplemented_sources_separately(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            setup_metadata(root)
            source_path = root / "metadata" / "source_registry.csv"
            with source_path.open(encoding="utf-8-sig", newline="") as stream:
                reader = csv.DictReader(stream)
                fields = reader.fieldnames
                source_rows = list(reader)
            for source_row in source_rows:
                if source_row["source_id"] == "soilgrids":
                    source_row["status"] = "requires_verification"
            with source_path.open("w", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=fields)
                writer.writeheader()
                writer.writerows(source_rows)
            fake_result = {"validation_status": "passed", "run_id": "fake-run"}
            with (
                patch("agrovex_pipeline.sources.nasa_power.collect", return_value=fake_result),
                patch("agrovex_pipeline.sources.soilgrids_wcs.collect") as blocked_soilgrids,
                patch("agrovex_pipeline.sources.wosis_wfs.collect", side_effect=RuntimeError("test WFS error")),
            ):
                result = run_pipeline(
                    location_id="PK-OKARA-REGION-001",
                    source_name="all",
                    start_date=date(2023, 1, 1),
                    end_date=date(2023, 1, 2),
                    root=root,
                )
            outcomes = {item["source_id"]: item["status"] for item in result["sources"]}
            self.assertEqual(outcomes["nasa_power_daily"], "succeeded")
            self.assertEqual(outcomes["soilgrids"], "skipped")
            blocked_soilgrids.assert_not_called()
            self.assertEqual(outcomes["wosis"], "failed")
            self.assertEqual(outcomes["national_agriculture_ministry"], "manual_import_required")
            self.assertTrue((root / "metadata" / "pipeline_runs.jsonl").is_file())

    def test_reports_partial_empty_and_access_failure_results_separately(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            setup_metadata(root)
            with patch(
                "agrovex_pipeline.sources.nasa_power.collect",
                return_value={"validation_status": "passed_partial", "record_count": 1},
            ):
                partial = run_pipeline(
                    location_id="PK-OKARA-REGION-001",
                    source_name="nasa_power",
                    start_date=date(2023, 1, 1),
                    end_date=date(2023, 1, 2),
                    root=root,
                )
            self.assertEqual(partial["sources"][0]["status"], "partial")

            with patch(
                "agrovex_pipeline.sources.nasa_power.collect",
                return_value={"validation_status": "passed_no_coverage", "record_count": 0},
            ):
                empty = run_pipeline(
                    location_id="PK-OKARA-REGION-001",
                    source_name="nasa_power",
                    start_date=date(2023, 1, 1),
                    end_date=date(2023, 1, 2),
                    root=root,
                )
            self.assertEqual(empty["sources"][0]["status"], "unavailable_data")

            with patch(
                "agrovex_pipeline.sources.nasa_power.collect",
                return_value={"validation_status": "passed", "record_count": 0},
            ):
                zero_records = run_pipeline(
                    location_id="PK-OKARA-REGION-001",
                    source_name="nasa_power",
                    start_date=date(2023, 1, 1),
                    end_date=date(2023, 1, 2),
                    root=root,
                )
            self.assertEqual(zero_records["sources"][0]["status"], "unavailable_data")

            with patch(
                "agrovex_pipeline.sources.nasa_power.collect",
                side_effect=SourceAccessError("nasa_power_daily", "HTTP 503"),
            ):
                inaccessible = run_pipeline(
                    location_id="PK-OKARA-REGION-001",
                    source_name="nasa_power",
                    start_date=date(2023, 1, 1),
                    end_date=date(2023, 1, 2),
                    root=root,
                )
            self.assertEqual(inaccessible["sources"][0]["status"], "access_failure")

    def test_dry_run_does_not_call_collectors_or_write_data(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            setup_metadata(root)
            with patch("agrovex_pipeline.sources.nasa_power.collect") as collector:
                result = run_pipeline_many(
                    location_ids=["PK-OKARA-REGION-001"],
                    source_names=["nasa_power"],
                    start_date=date(2023, 1, 1),
                    end_date=date(2023, 1, 2),
                    root=root,
                    dry_run=True,
                )
            collector.assert_not_called()
            self.assertEqual(result["status"], "dry_run")
            self.assertEqual(result["runs"][0]["sources"][0]["status"], "would_run")
            self.assertFalse((root / "metadata" / "pipeline_runs.jsonl").exists())
            self.assertFalse((root / "metadata" / "collection_manifest.csv").exists())
            self.assertFalse((root / "metadata" / "source_coverage.csv").exists())
            self.assertFalse((root / "data").exists())

    def test_multiple_locations_and_sources_get_distinct_run_ids(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            setup_metadata(root)
            register_location(valid_location("IN-LUDHIANA-001"), root / "metadata" / "locations.csv")
            with (
                patch("agrovex_pipeline.sources.nasa_power.collect", return_value={"validation_status": "passed"}),
                patch("agrovex_pipeline.sources.wosis_wfs.collect", return_value={"validation_status": "passed"}),
            ):
                result = run_pipeline_many(
                    location_ids=["PK-OKARA-REGION-001", "IN-LUDHIANA-001"],
                    source_names=["nasa_power", "wosis"],
                    start_date=date(2023, 1, 1),
                    end_date=date(2023, 1, 2),
                    root=root,
                )
            self.assertEqual(result["status"], "succeeded")
            self.assertEqual(len(result["runs"]), 4)
            run_ids = [run["pipeline_run_id"] for run in result["runs"]]
            self.assertEqual(len(set(run_ids)), 4)
            with (root / "metadata" / "pipeline_runs.jsonl").open(encoding="utf-8") as stream:
                saved_runs = [json.loads(line) for line in stream]
            self.assertEqual(len(saved_runs), 4)


class SourceAccessErrorTests(unittest.TestCase):
    def test_nasa_power_http_errors_are_reported_as_access_failures(self):
        error = urllib.error.HTTPError("https://example.test", 503, "Unavailable", {}, None)
        with (
            patch("collect_nasa_power.load_location", return_value={
                "location_id": "PK-OKARA-REGION-001", "latitude": "30.8", "longitude": "73.4",
            }),
            patch("collect_nasa_power.load_source", return_value={}),
            patch("collect_nasa_power._initialize_location_coverage"),
            patch("collect_nasa_power._append_manifest"),
            patch("collect_nasa_power._update_coverage"),
            patch("collect_nasa_power.urllib.request.urlopen", side_effect=error),
        ):
            with self.assertRaises(SourceAccessError):
                collect_nasa_power.collect(
                    "PK-OKARA-REGION-001", date(2023, 1, 1), date(2023, 1, 2),
                )


class SoilGridsWcsTests(unittest.TestCase):
    class Response:
        def __init__(self, content, content_type):
            self.content = content
            self.headers = {"Content-Type": content_type}
            self.status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return self.content

    @staticmethod
    def _geotiff():
        buffer = BytesIO()
        tags = {
            33550: (0.0025, 0.0025, 0.0),
            33922: (0.0, 0.0, 0.0, 73.44, 30.82, 0.0),
            34735: (1, 1, 0, 1, 2048, 0, 1, 4326),
        }
        Image.new("I;16", (2, 2), 297).save(buffer, format="TIFF", tiffinfo=tags)
        return buffer.getvalue()

    def test_live_style_retrieval_preserves_raw_but_refuses_bad_unit_metadata(self):
        xml = (
            b'<wcs:CoverageDescriptions xmlns:wcs="http://www.opengis.net/wcs/2.0" '
            b'xmlns:swe="http://www.opengis.net/swe/2.0">'
            b'<wcs:CoverageDescription><wcs:CoverageId>clay_0-5cm_mean</wcs:CoverageId>'
            b'<swe:uom code="W.m-2.Sr-1"/><swe:interval>0 65535</swe:interval>'
            b'</wcs:CoverageDescription></wcs:CoverageDescriptions>'
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            setup_metadata(root)
            responses = [
                self.Response(xml, "text/xml"),
                self.Response(self._geotiff(), "image/tiff"),
            ]
            with patch(
                "agrovex_pipeline.sources.soilgrids_wcs.urllib.request.urlopen",
                side_effect=responses,
            ):
                with self.assertRaisesRegex(RuntimeError, "unit"):
                    collect_soilgrids("PK-OKARA-REGION-001", root=root)
            with (root / "metadata" / "collection_manifest.csv").open(
                encoding="utf-8", newline=""
            ) as stream:
                manifest = next(csv.DictReader(stream))
            bundle = json.loads((root / manifest["raw_file_path"]).read_text(encoding="utf-8"))
            self.assertEqual(bundle["raster_inspection"]["maximum"], 297)
            self.assertEqual(bundle["raster_inspection"]["crs_epsg"], 4326)
            self.assertEqual(manifest["validation_status"], "failed")
            self.assertTrue((root / bundle["raw_files"]["get_coverage"]).is_file())


class WosisWfsTests(unittest.TestCase):
    class Response:
        def __init__(self, content):
            self.content = content
            self.headers = {"Content-Type": "application/json; subtype=geojson"}
            self.status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return self.content

    @staticmethod
    def _feature(
        value=15.7,
        profile_id=1052065,
        layer_id=600203,
        coordinates=(73.2, 31.45),
        licence="U.S. Public Domain",
    ):
        return {
            "type": "Feature",
            "properties": {
                "profile_id": profile_id,
                "layer_id": layer_id,
                "profile_code": "90P0260",
                "layer_name": "Ap1",
                "upper_depth": 0,
                "lower_depth": 9,
                "value": "{15.7}",
                "value_avg": value,
                "method_options": "{\"size\": \"0-0.002 mm\"}",
                "dataset_id": "US-NCSS",
                "country_name": "Pakistan",
                "positional_uncertainty": "1 km - 10 km",
                "region": "Southern Asia",
                "date": "1989-9-1",
                "licence": licence,
            },
            "geometry": {"type": "Point", "coordinates": list(coordinates)},
        }

    def test_builds_bounded_crs84_request(self):
        url, bbox = build_request_url(
            "https://maps.isric.org/mapserv?map=%2Fmap%2Fwosis_latest.map",
            "2.0.0",
            "ms:wosis_latest_clay",
            73.45,
            30.81,
            1.0,
            100,
        )
        self.assertIn("GetFeature", url)
        self.assertIn("application%2Fjson%3B+subtype%3Dgeojson", url)
        self.assertIn("STARTINDEX=0", url)
        self.assertEqual(len(bbox), 4)

    def test_http_failure_is_reported_as_source_access_error(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            setup_metadata(root)
            error = urllib.error.HTTPError("https://example.test", 503, "Unavailable", {}, None)
            with patch(
                "agrovex_pipeline.sources.wosis_wfs.urllib.request.urlopen",
                side_effect=error,
            ):
                with self.assertRaises(SourceAccessError):
                    collect_wosis("PK-OKARA-REGION-001", root=root)
            with (root / "metadata" / "source_coverage.csv").open(
                encoding="utf-8", newline=""
            ) as stream:
                coverage = next(csv.DictReader(stream))
            self.assertEqual(coverage["coverage_status"], "access_failure")

    def test_wosis_observation_import_preserves_depth_license_and_original_value(self):
        payload = {
            "type": "FeatureCollection",
            "features": [self._feature()],
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            setup_metadata(root)
            response = self.Response(json.dumps(payload).encode("utf-8"))
            with patch("agrovex_pipeline.sources.wosis_wfs.urllib.request.urlopen", return_value=response):
                result = collect_wosis("PK-OKARA-REGION-001", root=root)
            with (root / result["processed_file_path"]).open(
                encoding="utf-8", newline=""
            ) as stream:
                row = next(csv.DictReader(stream))
            self.assertEqual(result["validation_status"], "passed_partial")
            self.assertEqual(row["observation_or_prediction"], "observation")
            self.assertEqual(row["depth_top_cm"], "0")
            self.assertEqual(row["depth_bottom_cm"], "9")
            self.assertEqual(row["value"], "15.7")
            self.assertEqual(row["original_value"], "{15.7}")
            self.assertEqual(row["original_unit"], "g/100g")
            self.assertEqual(row["licence"], "U.S. Public Domain")
            self.assertTrue((root / result["raw_file_path"]).is_file())
            self.assertFalse(result["coverage_metrics"]["spatial_coverage_complete"])
            with (root / "metadata" / "source_coverage.csv").open(
                encoding="utf-8", newline=""
            ) as stream:
                coverage = next(csv.DictReader(stream))
            self.assertEqual(coverage["coverage_status"], "partially_available")

    def test_paginates_and_reports_profiles_properties_depths_and_raw_pages(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            setup_metadata(root)
            config_path = root / "metadata" / "pipeline_config.json"
            config = json.loads(config_path.read_text(encoding="utf-8"))
            config["wosis_wfs"].update({"maximum_features": 2, "maximum_pages": 3})
            config_path.write_text(json.dumps(config), encoding="utf-8")
            pages = [
                {"features": [
                    self._feature(profile_id=101, layer_id=1),
                    self._feature(profile_id=102, layer_id=2, coordinates=(73.3, 31.4)),
                ]},
                {"features": [self._feature(profile_id=103, layer_id=3, coordinates=(73.4, 31.3))]},
            ]
            responses = [self.Response(json.dumps(page).encode("utf-8")) for page in pages]
            with patch(
                "agrovex_pipeline.sources.wosis_wfs.urllib.request.urlopen",
                side_effect=responses,
            ) as open_url:
                result = collect_wosis("PK-OKARA-REGION-001", root=root)
            requested_urls = [call.args[0].full_url for call in open_url.call_args_list]
            self.assertEqual(len(requested_urls), 2)
            self.assertIn("STARTINDEX=0", requested_urls[0])
            self.assertIn("STARTINDEX=2", requested_urls[1])
            metrics = result["coverage_metrics"]
            self.assertEqual(metrics["unique_profile_count"], 3)
            self.assertEqual(metrics["unique_profile_layer_count"], 3)
            self.assertEqual(metrics["records_by_property"], {"soil_clay_fraction": 3})
            self.assertEqual(metrics["available_depth_intervals_cm"], [[0, 9]])
            self.assertTrue(metrics["service_result_complete"])
            self.assertFalse(metrics["spatial_coverage_complete"])
            self.assertEqual(len(metrics["raw_response_paths"]), 2)
            raw_index = json.loads((root / result["raw_file_path"]).read_text(encoding="utf-8"))
            self.assertEqual(len(raw_index["pages"]), 2)
            for raw_page in metrics["raw_response_paths"]:
                self.assertTrue((root / raw_page).is_file())

    def test_flags_duplicate_profile_layer_records(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            setup_metadata(root)
            payload = {"features": [
                self._feature(value=15.7),
                self._feature(value=16.1),
            ]}
            with patch(
                "agrovex_pipeline.sources.wosis_wfs.urllib.request.urlopen",
                return_value=self.Response(json.dumps(payload).encode("utf-8")),
            ):
                result = collect_wosis("PK-OKARA-REGION-001", root=root)
            self.assertEqual(result["coverage_metrics"]["duplicate_profile_layer_record_count"], 1)
            with (root / result["processed_file_path"]).open(encoding="utf-8", newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 2)
            self.assertIn("duplicate_profile_layer", rows[1]["quality_flag"])

    def test_excludes_features_outside_requested_bbox(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            setup_metadata(root)
            payload = {"features": [
                self._feature(profile_id=1, layer_id=1),
                self._feature(profile_id=2, layer_id=2, coordinates=(100.0, 31.45)),
            ]}
            with patch(
                "agrovex_pipeline.sources.wosis_wfs.urllib.request.urlopen",
                return_value=self.Response(json.dumps(payload).encode("utf-8")),
            ):
                result = collect_wosis("PK-OKARA-REGION-001", root=root)
            self.assertEqual(result["record_count"], 1)
            self.assertEqual(result["coverage_metrics"]["outside_bbox_feature_count"], 1)

    def test_missing_licence_is_flagged_and_coverage_remains_partial(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            setup_metadata(root)
            payload = {"features": [self._feature(licence="")]}
            with patch(
                "agrovex_pipeline.sources.wosis_wfs.urllib.request.urlopen",
                return_value=self.Response(json.dumps(payload).encode("utf-8")),
            ):
                result = collect_wosis("PK-OKARA-REGION-001", root=root)
            self.assertEqual(result["coverage_metrics"]["missing_licence_count"], 1)
            self.assertEqual(result["validation_status"], "passed_partial")
            with (root / result["processed_file_path"]).open(encoding="utf-8", newline="") as stream:
                row = next(csv.DictReader(stream))
            self.assertEqual(row["licence"], "")
            self.assertEqual(row["quality_flag"], "licence_missing")

    def test_page_limit_and_sparse_profiles_never_claim_complete_coverage(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            setup_metadata(root)
            config_path = root / "metadata" / "pipeline_config.json"
            config = json.loads(config_path.read_text(encoding="utf-8"))
            config["wosis_wfs"].update({"maximum_features": 2, "maximum_pages": 1})
            config_path.write_text(json.dumps(config), encoding="utf-8")
            payload = {"features": [
                self._feature(profile_id=1, layer_id=1),
                self._feature(profile_id=2, layer_id=2),
            ]}
            with patch(
                "agrovex_pipeline.sources.wosis_wfs.urllib.request.urlopen",
                return_value=self.Response(json.dumps(payload).encode("utf-8")),
            ):
                result = collect_wosis("PK-OKARA-REGION-001", root=root)
            self.assertTrue(result["coverage_metrics"]["pagination_limit_reached"])
            self.assertFalse(result["coverage_metrics"]["service_result_complete"])
            self.assertFalse(result["coverage_metrics"]["spatial_coverage_complete"])
            self.assertEqual(result["validation_status"], "passed_partial")


if __name__ == "__main__":
    unittest.main()
