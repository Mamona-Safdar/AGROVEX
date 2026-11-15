# # AGROVEX — BUILD THE INTERNATIONAL AGRICULTURAL DATA PIPELINE

I have already provided you with the existing implementation, verification report, and `INTERNATIONAL_PIPELINE_PLAN.md`.

Now I want you to STOP PLANNING AND START IMPLEMENTING.

I do not want another README, gap analysis, architecture proposal, or documentation-only deliverable.

I want a FUNCTIONAL, REUSABLE, INTERNATIONAL AGRICULTURAL DATA PIPELINE.

## 1. What we are building

Build a standalone data pipeline that can collect, download, import, validate, standardize, and organize agricultural datasets for different countries and geographic locations.

It must not be designed exclusively for Okara, Pakistan.

For example, the same pipeline should eventually support:
- Okara, Pakistan
- Other regions of Pakistan
- India
- United States
- Brazil
- Other countries supported by the selected data sources

Adding a new location should primarily require registering its geographic information and running the relevant collectors, not rewriting the pipeline.

## 2. Important: separate the pipeline from the existing application

The existing `api.py` and frontend are part of the current Okara-specific recommendation application.

Do not spend this task making that application international.

Do not rewrite its recommendation logic or connect unverified data to it.

Build the international pipeline as an independent system that produces standardized datasets ready for future use by AGROVEX.

Keep existing project functionality intact.

## 3. Build actual working components

Implement these components:

**A. Location management**
- International location registry.
- Country and ISO3 validation.
- Latitude and longitude validation.
- Geographic location metadata.
- Support multiple registered locations.
- Location-specific collection.

**B. Source management**
Create reusable source configurations and source-specific collectors.

Prioritize:

| Data category | Sources |
|---|---|
| Climate | NASA POWER, AgERA5, ERA5-Land |
| Soil | SoilGrids, WoSIS, HWSD v2.2 |
| Agricultural statistics | FAOSTAT |
| Crop suitability | GAEZ |
| Crop calendars | FAO Crop Calendar and verified national sources |
| Water | AQUASTAT, GMIA |
| Crop and rotation references | Verified national agricultural institutes, research publications and agricultural databases |

Do not invent endpoints or assume that every source has a public API.

Where a source requires manual downloads, build a working import workflow.

**C. Data collection**
Each collector/importer must:
- Accept a location or geographic area.
- Retrieve or import actual data.
- Preserve original raw data.
- Convert data into the appropriate standardized format.
- Validate units and values.
- Handle missing data.
- Record provenance and collection metadata.
- Update the manifest and coverage records.
- Preserve previous collection runs.

**D. Standardization**

Create reusable processing functions and schemas for:
- Climate
- Soil
- Crop requirements
- Crop calendars
- Agricultural statistics
- Water and irrigation
- Crop rotation references

Preserve original values and units alongside standardized values.

Do not mix fundamentally different data types, such as modeled soil data and measured soil observations.

**E. Data quality and compatibility**

Implement real validation for:
- Missing values
- Invalid units
- Invalid coordinates
- Unexpected data ranges
- Different soil depths
- Different temporal periods
- Different spatial resolutions
- Different geographic levels
- Source provenance and data type

Do not silently convert missing values to zero.

**F. Pipeline orchestration**

Create a central way to run collections for registered locations and selected sources.

For example, I should eventually be able to run something conceptually like:

`python run_pipeline.py --location-id PK-OKARA-REGION-001 --source nasa_power`

And:

`python run_pipeline.py --location-id PK-OKARA-REGION-001 --source all`

The actual commands and supported source names must match your implementation.

The system should report which sources succeeded, failed, were skipped, or require manual import.

## 4. Implementation order

Do not try to create fake implementations for every source at once.

Actually build and test the system in this order:

1. Improve and verify the existing NASA POWER collector.
2. Build the reusable location and source management foundation.
3. Implement actual SoilGrids data retrieval through WCS if the service permits it. Retrieve a small real data subset and validate its values.
4. If SoilGrids is blocked, investigate a real alternative and implement it only after verifying its data access.
5. Implement the next climate collectors.
6. Implement FAOSTAT and GAEZ data retrieval/import.
7. Implement crop calendar and crop requirement importers.
8. Implement water and irrigation source importers.
9. Implement multi-location orchestration and cross-source compatibility checks.

Do not stop after creating empty collector files or placeholder functions.

Every source must have an honest implementation status.

## 5. Technical requirements

- Use Python for the data pipeline.
- Use modular source-specific collector modules.
- Use reusable validation and normalization functions.
- Use CSV/JSON outputs where appropriate.
- Preserve raw and processed data separately.
- Use unique run IDs.
- Add automated tests.
- Keep configuration separate from source code.
- Do not hardcode Okara paths or coordinates.
- Do not overwrite existing datasets or notebooks.
- Avoid unnecessary dependencies.
- Do not change the frontend or recommendation API for this task.

## 6. How I want you to work

You have permission to implement the pipeline, not merely describe it.

Start by completing the first implementation stage, then continue to the next stages as far as the available time, services, and environment permit.

Do not stop just because a plan has been written.

If a source is unavailable, explain the exact technical blocker and continue with another verified source where appropriate.

Do not fabricate live retrieval results or claim a collector works when it only contains placeholder code.

After each implementation stage:
- Run the relevant tests.
- Verify actual output files.
- Report what works.
- Report what remains incomplete.
- Preserve all existing project data.

## 7. Final objective

I want AGROVEX to have an actual international agricultural data pipeline, not a collection of source links and documentation.

The final system should be capable of collecting and organizing climate, soil, crop, agricultural, and water data from multiple verified sources for multiple registered locations.

**START IMPLEMENTING NOW. DO NOT CREATE ANOTHER PLAN INSTEAD OF BUILDING THE SYSTEM.**