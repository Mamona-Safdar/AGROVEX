# AGROVEX Verification Report

**Verification date:** 2026-11-15
**Scope:** Read-only verification of the previously implemented changes and saved NASA POWER run. This report is the only file created for this review; existing code and datasets were not modified.

## Executive summary

The project has one working climate collector: NASA POWER daily point data. The saved Okara collection covers 2016-01-01 through 2025-12-31, contains 14,612 processed rows across 3,653 daily dates and four variables, and records zero missing values with `validation_status=passed`.

The source registry, schemas, variable dictionary, location registry, source-coverage table, and report-level API provenance are present. They do not constitute implemented collectors for the other listed sources. SoilGrids WCS capabilities were checked, but no SoilGrids coverage values were retrieved. The legacy recommendation API remains Okara-specific and is not connected to the new processed climate output.

## Six verification checks

### 1. Worktree inventory and report-name safety

**Commands executed:**

```powershell
git status --short
git diff --check
Test-Path -LiteralPath 'VERIFICATION_REPORT.md'
Test-Path -LiteralPath 'VERIFICATION_REPORT_2.md'
```

Before creating this report, neither report path existed. The worktree contained the prior implementation's changes:

```text
M README.md
M api.py
M frontend/src/App.jsx
?? collect_nasa_power.py
?? data/
?? metadata/
?? tests/
```

`git diff --check` produced no whitespace errors. Because `VERIFICATION_REPORT.md` did not exist, this report uses that filename. The worktree status above is from before this report was created.

### 2. Registered location and coordinate comparison

The location registry records the Okara city reference at **30.8091281, 73.4493301**. A live OpenStreetMap Nominatim lookup was issued with this command:

```powershell
$uri = 'https://nominatim.openstreetmap.org/search?q=Okara%2C%20Pakistan&format=jsonv2&addressdetails=1&limit=1'; try { $r = Invoke-WebRequest -Uri $uri -TimeoutSec 30 -UseBasicParsing -Headers @{ 'User-Agent' = 'AGROVEX-source-check/1.0 (agricultural research prototype)' }; $place = $r.Content | ConvertFrom-Json | Select-Object -First 1; 'HTTP ' + [int]$r.StatusCode; 'place=' + $place.display_name; 'latitude=' + $place.lat + '; longitude=' + $place.lon; 'licence=' + $place.licence } catch { 'LOOKUP FAILED: ' + $_.Exception.Message; exit 1 }
```

**Result:** HTTP 200; the returned place coordinates were 30.8091281, 73.4493301. The response identifies OpenStreetMap contributors and ODbL 1.0. This verifies a city-place reference, not a farm boundary or farm measurement.

The existing `okara_soil_raw_profile.csv` records the raster-derived soil point at **30.817457945041816, 73.44389830508474**. A Haversine comparison of the two recorded coordinates gives approximately **1,061.6 m** separation. Thus the active climate and legacy soil inputs do not refer to the exact same coordinate.

The location record is in [metadata/locations.csv](./metadata/locations.csv); the raw soil coordinate is in [okara_soil_raw_profile.csv](./okara_soil_raw_profile.csv). Elevation and irrigation context are blank in the location record.

### 3. NASA POWER collection and saved data validation

The collector command recorded by the run is:

```powershell
python collect_nasa_power.py --location-id PK-OKARA-REGION-001 --start-date 2016-01-01 --end-date 2025-12-31
```

The saved manifest contains one run:

| Field | Verified value |
|---|---|
| Run ID | `81c869d2-23ac-4911-8dfd-f9a5cefd060d` |
| Collection timestamp | `2026-11-15T11:01:46Z` |
| Location | `PK-OKARA-REGION-001` |
| Source | `nasa_power_daily` |
| Requested period | `2016-01-01/2025-12-31` |
| Response | `HTTP_200` |
| Processed rows | 14,612 |
| Missing records | 0 |
| Validation | `passed` |

The raw response header identifies NASA POWER Daily API v2.10.3, source labels `MERRA2` and `POWER`, and `time_standard=LST`. Its parameters are `T2M`, `T2M_MAX`, `T2M_MIN`, and `PRECTOTCORR`. The processed file contains 3,653 dates and the canonical variables `air_temperature_2m_mean`, `air_temperature_2m_max`, `air_temperature_2m_min`, and `precipitation_total`; no processed value is blank.

Saved output paths:

- Raw response: [data/raw/nasa_power_daily/81c869d2-23ac-4911-8dfd-f9a5cefd060d_PK-OKARA-REGION-001.json](./data/raw/nasa_power_daily/81c869d2-23ac-4911-8dfd-f9a5cefd060d_PK-OKARA-REGION-001.json)
- Standardized rows: [data/processed/climate/81c869d2-23ac-4911-8dfd-f9a5cefd060d_PK-OKARA-REGION-001.csv](./data/processed/climate/81c869d2-23ac-4911-8dfd-f9a5cefd060d_PK-OKARA-REGION-001.csv)
- Run manifest: [metadata/collection_manifest.csv](./metadata/collection_manifest.csv)

**Important qualification:** the ten-year live run was made before later coverage/error-bookkeeping changes to `collect_nasa_power.py`. The saved response, processed file, and manifest were read and validated during this review, but the ten-year live request was not repeated against the final collector revision.

### 4. Source registry, coverage states, and SoilGrids WCS

The current [metadata/source_registry.csv](./metadata/source_registry.csv) contains 19 rows: 18 agricultural source/reference entries plus the OSM location-reference entry. The current [metadata/source_coverage.csv](./metadata/source_coverage.csv) contains 19 Okara source/location rows with these statuses:

| Coverage status | Rows |
|---|---:|
| `available` | 2 |
| `requires_manual_import` | 6 |
| `requires_verification` | 11 |

The two `available` entries are the NASA collection and the OSM place lookup. â€œAvailableâ€ for OSM means place lookup only; it is not agricultural data. The SoilGrids row is `requires_verification`.

A WCS `GetCapabilities` request was executed against the documented SoilGrids clay map endpoint:

```powershell
$uri = 'https://maps.isric.org/mapserv?map=%2Fmap%2Fclay.map&SERVICE=WCS&VERSION=2.0.0&REQUEST=GetCapabilities'; try { $r = Invoke-WebRequest -Uri $uri -TimeoutSec 60 -UseBasicParsing; 'HTTP ' + [int]$r.StatusCode; ($r.Content | Select-String -Pattern '<ows:Title>' -AllMatches).Matches.Value | Select-Object -First 1; 'Contains WCS coverage identifiers: ' + ($r.Content -match 'CoverageSummary') } catch { 'WCS FAILED: ' + $_.Exception.Message; exit 1 }
```

**Result:** HTTP 200; the response was WCS capabilities XML containing coverage summaries. This confirms service capability metadata was reachable. It does **not** show that any soil grid value was retrieved or validated. No `DescribeCoverage` or `GetCoverage` data request was completed, and no WCS response was saved.

The official SoilGrids documentation states that its REST API is temporarily paused. The repository's existing soil rasters and soil-summary CSV predate this collector work; their units, quantile, vintage, and metadata were not validated through WCS.

### 5. Python tests, syntax, API smoke check, and diff check

**Python test command:**

```powershell
python -B -m unittest discover -s tests -v
```

**Result:** 7 tests ran and passed (`OK`). They cover API provenance disclosure, source-identity/unit normalization, unexpected units, invalid value ranges, NASA fill-value handling, coverage upsert, and access-failure manifest paths. The tests do not make a NASA or SoilGrids network request.

**Read-only Python syntax command:**

```powershell
python -B -c "from pathlib import Path; files=['api.py','collect_nasa_power.py','tests/test_nasa_power_pipeline.py','tests/test_api_provenance.py']; [(compile(Path(p).read_text(encoding='utf-8'),p,'exec'),print(p+': syntax OK')) for p in files]"
```

**Result:** all four files reported `syntax OK`.

**API smoke command:**

```powershell
python -B -c "from api import RecommendationRequest, recommendation_for; r=recommendation_for(RecommendationRequest(planting_month='November')); print('location:',r['location']); print('crop options:',len(r['recommendations'])); print('rotation references:',len(r['rotation_guidance'])); print('provenance sources:',len(r['data_provenance']))"
```

**Result:** Okara response, 2 crop options, 3 rotation references, and 6 provenance entries.

`git diff --check` passed with no reported whitespace errors.

### 6. Frontend syntax and production build

Standalone esbuild syntax validation was executed using the installed binary and a temporary output outside the project:

```powershell
$exe = 'C:\Users\CC\OneDrive\Desktop\PIPELINE DATA AGROVEX\AGROVEX\frontend\node_modules\@esbuild\win32-x64\esbuild.exe'
$out = Join-Path $env:TEMP 'agrovex-app-syntax-check.js'
try {
  & $exe 'C:\Users\CC\OneDrive\Desktop\PIPELINE DATA AGROVEX\AGROVEX\frontend\src\App.jsx' --bundle --external:react --format=esm --outfile=$out
  if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
  if (Test-Path -LiteralPath $out) { Remove-Item -LiteralPath $out }
}
```

**Result:** esbuild completed successfully (33.8 KB output); the temporary output was removed. This is a JSX syntax/bundle check, not a Vite production build.

The production-build command was also attempted:

```powershell
Set-Location 'C:\Users\CC\OneDrive\Desktop\PIPELINE DATA AGROVEX\AGROVEX\frontend'
npm run build
```

**Result:** failed because `npm` is not recognized in the environment. Calling the local Vite shim also failed because `node` is not installed/on `PATH`. Therefore `frontend/dist` was not rebuilt, and no browser end-to-end test was completed.

The local Vite shim was attempted with:

```powershell
Set-Location 'C:\Users\CC\OneDrive\Desktop\PIPELINE DATA AGROVEX\AGROVEX\frontend'
& '.\node_modules\.bin\vite.cmd' build
```

It failed with `"node" is not recognized as an internal or external command`.

## Files created by the prior implementation

- [collect_nasa_power.py](./collect_nasa_power.py) â€” NASA POWER collector.
- [metadata/canonical_schemas.json](./metadata/canonical_schemas.json) â€” canonical output schema contracts.
- [metadata/collection_manifest.csv](./metadata/collection_manifest.csv) â€” persisted collection manifest.
- [metadata/locations.csv](./metadata/locations.csv) â€” stable location registry.
- [metadata/source_coverage.csv](./metadata/source_coverage.csv) â€” per-location/source coverage states.
- [metadata/source_registry.csv](./metadata/source_registry.csv) â€” source assessments and gates.
- [metadata/variable_dictionary.csv](./metadata/variable_dictionary.csv) â€” canonical variables and units.
- [data/raw/nasa_power_daily/81c869d2-23ac-4911-8dfd-f9a5cefd060d_PK-OKARA-REGION-001.json](./data/raw/nasa_power_daily/81c869d2-23ac-4911-8dfd-f9a5cefd060d_PK-OKARA-REGION-001.json) â€” raw response from the saved run.
- [data/processed/climate/81c869d2-23ac-4911-8dfd-f9a5cefd060d_PK-OKARA-REGION-001.csv](./data/processed/climate/81c869d2-23ac-4911-8dfd-f9a5cefd060d_PK-OKARA-REGION-001.csv) â€” standardized climate records.
- [tests/test_api_provenance.py](./tests/test_api_provenance.py) â€” report provenance test.
- [tests/test_nasa_power_pipeline.py](./tests/test_nasa_power_pipeline.py) â€” collector/metadata unit tests.

## Existing files changed by the prior implementation

- [README.md](./README.md) â€” documents the source strategy, collector, current source gates, and caveats.
- [api.py](./api.py) â€” adds static source provenance and warnings to the legacy recommendation response.
- [frontend/src/App.jsx](./frontend/src/App.jsx) â€” displays the provenance and warnings.

No dependency manifest was changed. The new collector output is not wired into the legacy API: `api.py` still reads its original Okara climate, soil, calendar, crop-norm, and rotation files.

## International support: exact current capability

To collect NASA POWER data for another location:

1. Add a row to [metadata/locations.csv](./metadata/locations.csv) with a unique `location_id`, country, ISO3 code, region fields, numeric latitude/longitude, coordinate source, and verification status beginning with `verified_`; set `status` to `active`.
2. Verify the coordinates independently. Do not copy the Okara point to represent another area.
3. Run:

   ```powershell
   python collect_nasa_power.py --location-id <new-location-id> --start-date 2016-01-01 --end-date 2025-12-31
   ```

The collector checks active status, the `verified_` prefix, and latitude/longitude numeric bounds. It does not check whether coordinates lie inside the declared country, validate the ISO3 code, perform geocoding, or batch multiple locations. It initializes per-source coverage records when a location is first collected. The recommendation API remains Okara-only.

## Source status: what is and is not implemented

**Collector implemented and live-run:** NASA POWER Daily Point API only.

**Investigated but no agricultural-data collector implemented:**

- **SoilGrids:** official access documentation reviewed; WCS `GetCapabilities` succeeded. No coverage values retrieved. The REST API is documented as paused.
- **GAEZ v5:** official portal inspected; the portal identifies itself as GAEZ v4. No v5 data access was verified, and v4 was not substituted.
- **AgERA5 and ERA5-Land:** official dataset overviews reviewed, but no authenticated access or data request tested.
- **OSM Nominatim:** one place-name lookup verified the Okara city reference. This is a location lookup, not an agricultural-data collector.

**Pending assessment/implementation:** FAOSTAT, FAO Crop Calendar, WoSIS, HWSD v2.2, AQUASTAT, GMIA, national ministry/research/soil-survey sources, agricultural university/extension references, peer-reviewed studies, and rotation research. The existing Punjab calendar is also marked as having unverified original provenance. Registry entries for these sources are tracking/gating entries, not evidence that access, coverage, units, or licensing have been verified.

## Data pipeline behavior and limitations

`collect_nasa_power.py` reads the location, source, and variable registries; requests `T2M`, `T2M_MAX`, `T2M_MIN`, and `PRECTOTCORR` as daily JSON in NASA POWER local solar time; saves the raw response; maps values to canonical climate rows; checks source units and configured value bounds; and writes a collection-manifest entry. NASA fill values and missing dates are preserved as missing values, not zero. Source coverage distinguishes available, partial, request failure, manual import, and verification-needed states.

Important limitations and unresolved work:

- The saved ten-year live run predates later coverage/error-bookkeeping changes; it was not rerun after those edits.
- NASA POWER values are gridded/derived meteorological data, not station readings. The output retains a parameter-specific spatial-resolution note, not a numeric native resolution for each parameter.
- The new collector output is not integrated into the recommendation API. The API's current monthly climate summary has no linked collection manifest/grid metadata.
- Existing soil summary data is associated with a raster point about 1.06 km from the Okara city reference; metadata, units, quantiles, and raster vintage remain unverified.
- Source-coverage rows for unassessed sources are explicitly marked `requires_verification` or `requires_manual_import`; their shared initialization timestamp is not evidence that their data endpoints were queried.
- No FAOSTAT/GAEZ/calendar/soil/manual-import collectors, multi-source orchestration, cross-source compatibility check, or production-ready multi-country recommendation flow exists.
- ET0/ETc, crop water requirement, irrigation requirement, and irrigation availability are distinct dictionary entries only; no water-balance calculation is implemented.
- The API exposes static provenance descriptions and warnings, but they are not generated from the source registry at request time.
- The full Vite build and browser end-to-end test could not be completed because Node.js/npm were unavailable.
