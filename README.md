# AGROVEX — Crop Planning and Rotation Decision Support

AGROVEX is a prototype web application for exploring crop options and reference crop-rotation systems for a farmer's planned planting month. Recommendations are resolved from an active registered location and that location's data profile. Pakistan-wide reference data is the fallback for any Pakistani city; Punjab and Peshawar Valley profiles override it where available.

This README is written for teammates who need to run, understand, demonstrate, or extend the project.

## At a glance

- **Frontend:** React 18 and Vite, in `frontend/`.
- **Backend:** FastAPI application in `api.py`.
- **Crop screening:** Transparent, rules-based ranking using the crop calendar, reference crop requirements, climate summaries, and soil texture. The API and report expose the source type and verification status of these inputs.
- **Rotation guidance:** An empirical transition-frequency model trained from the supplied rotation practice CSV, enriched with soil statistics and system-level soil-property shares.
- **Data location:** CSV and Excel files in the project root.
- **Current scope:** Location-aware screening and educational decision support. It is not a validated yield, profit, or autonomous agronomy prediction system.

## What the application does

### Farmer inputs

The interface asks for:

1. **Registered location** — the API lists active locations with verified coordinates and resolves the matching dataset profile.
2. **Planned sowing month** — used to find crops and rotation stages whose source calendar or practice-table sowing window includes that month.
3. **Soil texture** — either choose a texture or use the selected location's configured soil profile when available.
4. **Irrigation reliability** — displayed as context; it is not currently a model score.
5. **Previous crop (optional)** — used to find rotation sequences where the following crop is listed for the selected month.
6. **Recent soil test (yes/no)** — shown as context and a caution; the interface does not currently collect individual lab measurements.

### Crop shortlist

The API screens source-calendar crop entries for sowing activity in the selected month, using the calendar and crop requirements mapped to the selected location. It maps eligible calendar names to the crop-requirements table using exact names and a small, explicit alias list. Each eligible crop receives:

- **Climate fit:** the proportion of relevant monthly climate normals that fall inside the crop's minimum and maximum reference temperature range. Relevant months are taken from the crop's calendar entries marked for growth or harvesting.
- **Soil fit:** a coarse match between the selected/estimated soil-texture class and the soil-texture wording in the crop-requirements table. Unknown texture is left unscored.
- **Overall screening index:** a weighted combination of available factors. Climate uses 60% and soil uses 40%; if one factor is unavailable, the remaining available factor is renormalized. This is a relative screening score, not a probability.

Results include the crop name, source calendar entry, screening score, climate and soil components, active months, reference temperature range, water-requirement reference, and explanations/cautions.

### Crop rotation and soil-system context

The rotation model trains from the practice CSV mapped to the selected location. The Punjab reference uses the supplied five-system table; the Peshawar Valley profile uses three small University of Agriculture Peshawar research-farm sequences. If there is no exact previous-crop match, it uses month-matched systems; if the month is not represented, it returns the nearest upcoming sowing window. A nearest-window fallback is explicitly labeled and should not be read as a crop to sow immediately in a month the source does not support.

The workbook contains 11 crop stages across five systems. Six consecutive transitions are explicitly listed in the sequences. The model also adds five end-to-start transition candidates under an explicit repeating-cycle assumption; those wraparound links are marked separately in results. The soil-statistics table's sample counts are not treated as crop-sequence training examples because they do not provide repeated field-by-year crop histories.

The two supporting CSVs are used in the results and ranking context:

- `Soil statistics table 3.csv` supplies mean pH, EC, organic matter, total nitrogen, available phosphorus, and exchangeable potassium by system.
- `Soil suitability table 2.csv` supplies the system-level soil-property distribution shown in the output chart. Where a farmer texture is available and otherwise-tied candidates exist, the matching texture share acts only as a tie-break signal. It is not a field-specific suitability score.

Matching systems are shown with:

- The full crop sequence and sowing windows.
- The model's next crop, sowing window, and whether the window matches the requested month or is a fallback.
- Expandable tillage, fertilizer, irrigation, and harvest notes from the practice table.
- Mean soil statistics from `Soil statistics table 3.csv` when a system can be matched.
- Numeric soil-suitability indicators from `Soil suitability table 2.csv`, displayed as bars.

These are descriptions of the reference systems in the datasets. The app does not calculate a field-specific rotation score from a laboratory soil test, guarantee that a rotation is suitable for a particular farm, or validate the published systems against local farm outcomes.

## How the project is connected

```text
Farmer in browser
       │
       ▼
React + Vite frontend (frontend/src)
       │  HTTP JSON requests to /api/health and /api/recommend
       ▼
FastAPI service (api.py, port 8000)
       │
       ├── CSV references: crop requirements, crop calendar, climate, soil summary
       └── Rotation CSVs: practices (training), soil statistics, soil suitability
```

The frontend defaults to `http://127.0.0.1:8000` for its API (`VITE_API_URL` can override this). FastAPI enables local development requests from `http://localhost:5173` and `http://127.0.0.1:5173`.

## Project structure

```text
AGROVEX/
├── api.py                                # FastAPI routes and screening/rotation logic
├── requirements-api.txt                  # Python API dependencies
├── agrovex_crop_requirements.csv          # Crop norms used by crop screening
├── agrovex_crop_calendar_monthly.csv      # Monthly crop activity calendar
├── pakistan_crop_calendar.csv             # Pakistan-wide fallback calendar
├── pakistan_rotation_practices.csv        # National crop-system examples
├── peshawar_valley_crop_calendar.csv      # Peshawar Valley local calendar
├── peshawar_valley_rotation_practices.csv # Peshawar research-farm sequences
├── okara_nasa_power_yearly_monthly_2016_2025.csv # Climate observations/summary inputs
├── okara_soil_depth_summary.csv           # Soil profile used for the approximate texture
├── Rotation practice table 1.csv          # Normalized crop sequences and field practices
├── Soil statistics table 3.csv             # Soil statistics by cropping system
├── Soil suitability table 2.csv            # Soil-property distributions by system
├── Rotation_Practices table 1.xlsx         # Original rotation practice workbook
├── Soil_Statistics table 3.xlsx             # Original soil statistics workbook
├── Soil_Suitability table 2.xlsx            # Original soil suitability workbook
├── rotation_model.py                      # Transition model fit and inference
├── train_rotation_model.py                # Reproducible training command
├── metadata/location_data.json              # Country, region, and location data mappings
├── models/rotation/                         # Location-specific trained model artifacts
├── prepare_rotation_csvs.py                # Optional Excel-to-runtime-CSV refresh
├── collect_nasa_power.py                   # Verified NASA POWER daily climate collector
├── run_pipeline.py                         # International pipeline and manual-import CLI
├── agrovex_pipeline/                       # Registry, validation, orchestration, and source adapters
├── requirements-pipeline.txt               # Pipeline-only dependencies
├── metadata/
│   ├── locations.csv                       # Stable location IDs and coordinate provenance
│   ├── source_registry.csv                 # Source assessments and implementation gates
│   ├── variable_dictionary.csv              # Canonical units, aliases and validation rules
│   └── canonical_schemas.json               # Processed dataset and manifest contracts
├── data/
│   ├── raw/                                 # Preserved source responses by run
│   └── processed/                           # Canonical datasets by category and run
├── model.ipynb                            # Data audit and explanation of crop screening
├── AGROVEX_Rotation_Feature_Engineering.ipynb # Rotation data exploration/feature work
├── AGROVEX_DATA.ipynb                     # Project data exploration notebook
├── README.md                              # This guide
└── frontend/
    ├── package.json                      # Frontend scripts and dependencies
    ├── src/App.jsx                       # Farmer input and results interface
    ├── src/styles.css                    # Responsive visual design
    └── dist/                              # Generated production frontend bundle
```

Other CSVs in the root provide detailed crop calendars, crop-duration evidence, soil profiles, climate profiles, and supporting data. Runtime datasets are mapped by country, region, or location in `metadata/location_data.json`, with more specific profiles taking precedence. Pakistani cities without a local profile use the broad national crop calendar and crop-system examples; the report shows the reference scope. The Peshawar Valley calendar currently covers wheat, maize, and lentil; its broad crop requirement ranges are provisional screening proxies, not KP cultivar recommendations. Its rotation data is a small research-farm trial. National and regional rotation references are examples, not city-specific farm histories. The similarly named root file `crop_requirements.csv` is a blank placeholder; the active profiles use `agrovex_crop_requirements.csv`. The root `agrovex_rotation_model.json` is a legacy artifact and is no longer loaded by the API.

The planner now supports the same flow from the UI: search for a city or district, select the place result, and AGROVEX registers its representative coordinates before running the NASA POWER collection pipeline for ten complete calendar years. The collected response is retained under `data/raw/`, normalized climate rows under `data/processed/`, and collection status in the manifests. Place results are geocoded reference points, not farm coordinates.

For code-based setup, register verified coordinates in `metadata/locations.csv`; the CLI is available through `run_pipeline.py`. National, regional, and location-specific crop and rotation datasets are resolved in that order from `metadata/location_data.json`; more specific profiles override broader ones. Climate and soil remain location-specific, with climate supplied by the pipeline and soil available only when a reviewed local profile is mapped. The national calendar is a broad fallback, not a claim that every crop is suitable in every city.

The notebooks document exploration and model reasoning; the running web service executes `api.py`. Running a notebook is not required to start the application.

## Auditable international data pipeline

The standalone pipeline distinguishes automated global datasets from regional/national references and manual evidence. `metadata/source_registry.csv` records the source strategy and assessment status. A collector must not be added for a source whose access method, terms, units, coverage, and operational suitability have not been verified. Pending sources are not silently substituted. Automated collectors currently exist for NASA POWER and WoSIS; SoilGrids is diagnostic-only and requires verification before canonicalization.

The initial location, `PK-OKARA-REGION-001`, is the existing geocoded Okara city reference point (30.8091281, 73.4493301), not a farm coordinate and not a uniform representation of Pakistan or all of Punjab. Selecting other places creates separate stable location IDs rather than reusing the Okara point. Farm coordinates require separate valid coordinates and permission.

Processed records follow the category contracts in `metadata/canonical_schemas.json`; source-specific data is retained separately under `data/raw/`. The central variable dictionary in `metadata/variable_dictionary.csv` keeps source aliases and original units visible. `metadata/source_coverage.csv` records availability per location/source, including access failures and sources requiring verification or manual import. Missing values remain missing and receive quality flags; they are never converted to zero. Native spatial/temporal resolution and data type (including modeled prediction versus observation) remain explicit.

### NASA POWER first demonstration

The official NASA POWER daily point endpoint and its documentation were checked on 2026-11-15. An unauthenticated three-day request for the registered Okara point returned HTTP 200 with T2M/T2M_MAX/T2M_MIN in degrees Celsius and PRECTOTCORR in mm/day. The collector requests local solar time (LST); this is not the same as the civil `Asia/Karachi` timezone. NASA POWER is gridded/derived meteorological data, not a farm weather station. See the `nasa_power_daily` row in the source registry for access restrictions, limitations, attribution, and fallback policy.

From the project root, collect a date range and validate the returned daily records:

```powershell
python collect_nasa_power.py `
  --location-id PK-OKARA-REGION-001 `
  --start-date 2016-01-01 `
  --end-date 2025-12-31
```

The command preserves the original response as JSON under `data/raw/nasa_power_daily/`, writes long-form canonical climate rows under `data/processed/climate/`, and appends the run result to `metadata/collection_manifest.csv`. It exits with an explicit error and records a failed manifest entry if the request, units, or schema validation fails. Missing source values are retained as null and marked `passed_with_missing` / `partially_available`, not changed to zero. Reruns have unique run IDs and do not overwrite prior responses.

### Source verification and current gates

- **NASA POWER — `live_verified`:** the daily point API returned HTTP 200 for a three-day Okara request, producing 12 canonical rows with zero missing values. Its grids are parameter-specific; this is gridded meteorological data, not a farm station.
- **WoSIS — `live_verified`, partial spatial coverage:** the official WFS advertises result paging; live `STARTINDEX` requests returned distinct pages. A paginated Okara-area run retrieved 159 clay layer records across 20 profiles, with zero missing values and no out-of-bbox records. The query returned 86 distinct observed depth intervals in the run metrics. Pagination is not transaction-safe, and point-profile density cannot establish complete area coverage, so the result remains `partially_available`. Per-record profile/layer IDs, dates, licenses, methods, and positional uncertainty are retained.
- **SoilGrids — `requires_verification`:** an actual 9x8 EPSG:4326 WCS GeoTIFF was retrieved at the documented 250 m grid. The official capabilities abstract describes clay in per mille, while `DescribeCoverage` reports `W.m-2.Sr-1`; the TIFF also lacks a nodata tag. No canonical soil values are emitted until these conflicts are resolved. The REST API remains paused according to its official documentation.
- **AgERA5 and ERA5-Land — `pending_assessment`:** official dataset pages describe different products and time conventions. CDS API use requires an account/token and manual dataset-terms acceptance. No authenticated sample download was performed.
- **FAOSTAT — `pending_assessment`:** the official frontend documents a guest-token API; the guest-token request returned HTTP 403 from this environment, and no statistics were retrieved.
- **GAEZ v5:** the official portal observed during this assessment identifies itself as GAEZ v4. GAEZ v5 access is therefore pending verification; v4 will not be substituted silently.
- **HWSD v2.2, AQUASTAT, GMIA, crop calendars, national sources, and research references:** remain pending until an exact product/access method, licence, units, and coverage are verified. No collector is claimed for these sources.

Crop requirements/calendars, agricultural statistics, water, and rotation categories can be imported as canonical CSVs with provenance, licence, applicability, and validation fields. This is an import capability, not evidence that a specific source or dataset has been verified. Imported rows from pending sources remain `requires_verification`.

### International pipeline use

The pipeline uses registered location IDs; live source retrieval has only been verified for the Okara reference point. Run these commands from the project root:

```powershell
# One location and one source
python -B run_pipeline.py --location-id PK-OKARA-REGION-001 --source nasa_power

# All sources: implemented collectors run; pending/manual sources are reported, not claimed as collected
python -B run_pipeline.py --location-id PK-OKARA-REGION-001 --source all

# Multiple registered locations and selected sources
python -B run_pipeline.py --location-ids PK-OKARA-REGION-001 IN-LUDHIANA-001 --source nasa_power wosis

# Plan the same collection without network requests or collection-file writes
python -B run_pipeline.py --location-id PK-OKARA-REGION-001 --source all --dry-run
```

The multiple-location example requires registering `IN-LUDHIANA-001` first. Use `--register-location-file` to register a validated JSON location record. Each actual source/location collection has its own run ID; raw responses are preserved under `data/raw/`, canonical outputs under `data/processed/`, and status is recorded in the manifest and coverage registry. Source outcomes distinguish `succeeded`, `partial`, `unavailable_data`, `access_failure`, `failed`, `skipped`, and `manual_import_required`. A dry run validates locations and source selection but does not append a run log.

## Requirements

- Windows, macOS, or Linux.
- Python **3.10 or newer** recommended.
- Node.js **18 or newer** and npm.
- The active CSV data files must remain in the project root, alongside `api.py`. Original Excel workbooks are retained as source material but are not required at runtime.

## Run the project on Windows

Open two PowerShell terminals in the project directory.

### 1. Set up and start the API

From the project root (`D:\AI\AgroVex\AGROVEX` in the current workspace):

```powershell
cd D:\AI\AgroVex\AGROVEX
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements-api.txt
uvicorn api:app --reload
```

If `.venv` already exists, skip the `py -3 -m venv .venv` command. If script activation is blocked by the local PowerShell policy, use the environment's executables directly:

```powershell
cd D:\AI\AgroVex\AGROVEX
.\.venv\Scripts\python.exe -m pip install -r requirements-api.txt
.\.venv\Scripts\python.exe -m uvicorn api:app --reload
```

The API should be available at `http://127.0.0.1:8000`. Open `http://127.0.0.1:8000/docs` to inspect and try the interactive FastAPI documentation. The health endpoint is `http://127.0.0.1:8000/api/health`; `GET /api/locations` lists active, verified locations, `POST /api/locations/search` searches places, and `POST /api/locations/select` registers the chosen place and starts its climate collection.

### 2. Install and start the frontend

In a second terminal:

```powershell
cd D:\AI\AgroVex\AGROVEX\frontend
npm install
npm run dev
```

Open the local URL printed by Vite, usually `http://localhost:5173`. Keep both terminal processes running while using the app.

### macOS/Linux equivalent

From the project root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements-api.txt
uvicorn api:app --reload
```

In another terminal:

```bash
cd frontend
npm install
npm run dev
```

## Useful commands

Run these from the indicated directory:

| Purpose | Command | Directory |
|---|---|---|
| Start API with reload | `uvicorn api:app --reload` | Project root |
| Open API docs | Browse to `http://127.0.0.1:8000/docs` | — |
| Start frontend | `npm run dev` | `frontend/` |
| Create production frontend bundle | `npm run build` | `frontend/` |
| Preview the production bundle locally | `npm run preview` | `frontend/` |

The production build command only builds the frontend. It does not bundle or start the Python API; the API must be deployed/run separately.

## API overview

### `GET /api/health`

Returns service status, location, and model type.

### `GET /api/options`

Returns the available month, soil-texture, and irrigation options for the form.

### `POST /api/recommend`

Example request body:

```json
{
  "location_id": "PK-OKARA-REGION-001",
  "planting_month": "November",
  "soil_texture": "Use location estimate",
  "irrigation": "Canal / reliable",
  "soil_tested": false,
  "previous_crop": "Rice"
}
```

The response contains `summary`, `recommendations`, `rotation_guidance`, `rotation_model_info`, selected soil context, `data_provenance`, and `warnings`. The report shows the data type, spatial/temporal basis, and verification state of the current inputs. With the supplied training CSV available, `rotation_guidance` includes exact matches or an explicitly labeled nearest-window fallback for every valid month, even if the previous crop is blank or unknown.

To retrain after changing `Rotation practice table 1.csv`, run from the project root:

```powershell
.\.venv\Scripts\python.exe train_rotation_model.py
```

This writes a location-specific artifact under `models/rotation/`. Use `--location-id` to train another registered location. The API checks the mapped source CSV hash and fits in memory from that location's current source if the artifact is missing or stale, so a source update does not leave the service serving an out-of-date model.

PowerShell example while the API is running:

```powershell
$body = @{
  planting_month = "November"
  soil_texture = "Use Okara estimate"
  irrigation = "Canal / reliable"
  soil_tested = $false
  previous_crop = "Rice"
} | ConvertTo-Json

Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/recommend" `
  -Method Post -ContentType "application/json" -Body $body
```

## Understanding the data and model

The active crop screening model combines information from four types of sources:

1. **Crop requirement norms** provide crop temperature ranges and soil-texture descriptions. They are reference requirements, not observed yields.
2. **Crop calendar** determines whether a crop is listed for sowing in a selected month and identifies later growth/harvest months.
3. **Climate data** provides monthly average temperatures. The API averages available years by month before comparing them to crop temperature ranges.
4. **Soil profile** provides modeled soil proportions used to estimate a broad texture class. This is not an individual field laboratory test.

The rotation and soil CSVs add five system-level sequences and soil context; they do not add farm-season outcome labels. See `model.ipynb` for the original crop-screening data audit and `rotation_model.py` for the transition model.

### Why it is not a trained machine-learning predictor

The crop shortlist does not have labeled farm-season records pairing pre-planting conditions with actual crop yield, success, or profit. The rotation model is trained, but only on five reference systems (six listed adjacent transitions and five cycle-wrap assumptions). This is far too small for a deep sequence model or a defensible accuracy claim. It learns empirical transition counts and chooses among source sequences; it does not learn which rotation produces the best farm outcome. Accordingly, the UI labels crop scores as **screening indices** and rotation outputs as **reference/model options**, not probabilities or yield predictions.

To develop and validate a learned predictor, collect reliable records with fields such as farm/plot identifier, season, sowing date, crop and variety, soil test, irrigation/water availability, weather, inputs, harvested area, yield, and (if profitability is a goal) prices and costs. Evaluate on farms or future seasons held out from training.

## Limitations to communicate in a demo

- Results use the selected registered location and only the datasets mapped to it; missing regional references remain unavailable.
- Crop scores are relative compatibility screens. They are not calibrated probabilities, yield forecasts, or profit estimates.
- Soil texture may come from a nearby modeled estimate. A field soil test is more reliable.
- Irrigation is collected but is not scored. The current data does not support a validated water-balance comparison.
- The soil statistics and suitability values summarize reference cropping systems, not the farmer's individual plot.
- For months without a source sowing window or a previous crop outside the known systems, the model returns the nearest upcoming documented window. The UI labels this fallback; it is not a recommendation to plant out of season.
- The repeating-cycle links from the last stage to the first are assumptions, not transitions written explicitly in the table.
- Rotation guidance does not assess pest/disease history, field-level crop outcomes, variety, current prices, labor, or farmer preferences.
- The application is decision support for discussion with local agronomists; it should not be presented as a guaranteed prescription.

## Suggested presentation flow

1. **Problem and purpose:** Farmers must choose a crop and plan sequences using fragmented climate, crop, and soil information.
2. **What AGROVEX demonstrates:** A simple farmer-facing form that returns both a crop shortlist and reference rotation options.
3. **Data inputs:** Show the crop norms/calendar/climate/soil sources and the three rotation/soil CSVs.
4. **How the screening and rotation model work:** Explain the crop screen's calendar, temperature, and soil logic, then explain transition frequencies, the small training corpus, and the nearest-window fallback.
5. **Live demonstration:** Start both services, choose a sowing month, change the previous crop, and compare the recommendations/rotation cards.
6. **Explain the evidence:** Open a rotation sequence and its sowing dates, practices, soil averages, and suitability chart.
7. **Responsible interpretation:** Clarify that the prototype is not trained on yield outcomes and its indices are not probabilities.
8. **Next steps:** Gather farm-season outcomes, validate with local agronomists, add plot-specific soil/water inputs, and evaluate on held-out seasons/farms.

For a reliable demo, start the API and frontend before the meeting, confirm the API health endpoint responds, and submit at least one example through the form.

## Troubleshooting

### The page says it cannot connect to the recommendation service

Confirm the API terminal is still running and visit `http://127.0.0.1:8000/api/health`. If the API uses another address/port, set `VITE_API_URL` for the frontend and make sure the API's CORS allowed origins include the frontend URL.

### The API reports missing rotation data

Run the API from the project root and confirm the three runtime CSVs (`Rotation practice table 1.csv`, `Soil statistics table 3.csv`, and `Soil suitability table 2.csv`) are alongside `api.py`. Reinstall dependencies with `pip install -r requirements-api.txt`. The API now reads CSV at runtime and does not need `openpyxl`.

### `npm` is not recognized

Install Node.js (18+) with npm, reopen PowerShell, then check `node --version` and `npm --version`.

### PowerShell cannot activate `.venv`

Use the direct `.venv\Scripts\python.exe` commands shown above, or use a terminal with permission to activate the environment.

### No rotation system appears

The trained recommender should return a reference option for every valid month while the rotation CSV is present. If the result says model data is unavailable, run `python train_rotation_model.py` and confirm the three runtime CSVs are present.

## Contributing and changing the project

- Update API inputs, validation, ranking, and rotation matching in `api.py`.
- Update model training/inference in `rotation_model.py` and regenerate the artifact with `python train_rotation_model.py`.
- Update farmer inputs and result presentation in `frontend/src/App.jsx` and `frontend/src/styles.css`.
- Keep the runtime CSVs in the project root unless the API paths are updated too. When source workbooks change, run `pip install -r requirements-data-prep.txt` then `python prepare_rotation_csvs.py` and retrain.
- If a source table changes its column layout or labels, update and review the conversion/parser code before relying on the results.
- After frontend changes, run `npm run build` from `frontend/` to produce the static bundle in `frontend/dist/`.
- Keep the distinction between source-based screening and validated prediction clear in code, UI, and presentations.

## Research behind the rotation approach

Crop-rotation research commonly uses observed field/farm sequences and agronomic constraints. A peer-reviewed rotation model (CropRota) combined observed land-use data with agronomic criteria and validated against multiple years of farm observations; a recurrent-neural-network study used multi-temporal crop sequences to forecast future rotations. AGROVEX does not have comparable longitudinal field data, so this implementation deliberately uses a small, inspectable transition-frequency model rather than an LSTM or an accuracy claim. Crop transition matrices are an established way to represent sequences, but their empirical frequencies are only as representative as their source observations.

The model is also not an agronomic optimizer. Research guidance emphasizes that rotations should be assessed against local soil, moisture, climate, pest/disease, market, labor, and sustainability needs. The AGROVEX output remains reference decision support and needs local agronomist/farmer validation.

Further reading:

- [Castellazzi et al. (2008), “A systematic representation of crop rotations”](https://doi.org/10.1016/j.agsy.2007.10.006) — crop transitions and matrix representation.
- [Schönhart et al. (2011), CropRota](https://doi.org/10.1016/j.eja.2011.02.004) — observed land-use sequences, agronomic criteria, and validation against farm observations.
- [Dupuis et al. (2023), multi-temporal crop-rotation prediction using recurrent neural networks](https://doi.org/10.1016/j.atech.2022.100152) — sequence prediction built from longitudinal crop histories.
- [FAO, crop-rotation sustainability and local design considerations](https://www.fao.org/4/V9926E/v9926e07.htm).
- [Tamil Nadu Agricultural University, crop-selection principles for rotation](https://agritech.tnau.ac.in/agriculture/agri_cropselect.html).
