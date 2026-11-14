# AGROVEX React frontend (Okara prototype)

The React UI calls the Python API in `api.py`. The API implements the transparent, rule-based suitability screen from `model.ipynb`; it is not an ML yield/profit predictor.

## Start the API (PowerShell, workspace root)

Install API packages into the project's selected environment if needed:

```powershell
pip install -r requirements-api.txt
uvicorn api:app --reload
```

The API listens at `http://127.0.0.1:8000`; health check: `http://127.0.0.1:8000/api/health`.

## Start React (second terminal)

```powershell
cd frontend
npm install
npm run dev
```

Open the Vite URL printed in the terminal (usually `http://localhost:5173`). Keep the API process running in the first terminal.

## Recommendation inputs and limitations

The interface accepts planting month, farmer-reported or estimated soil texture, irrigation reliability, whether there is a recent soil test, and the previous crop. The current ranking uses only the calendar, monthly climate normals, and a coarse texture screen. Irrigation and previous crop are shown in cautions rather than scored because the source files do not establish water requirement periods or model rotation effects. The ranking is a shortlist, not a validated best-crop prediction. No crop-yield outcome labels exist in the current data for supervised training.
