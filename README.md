# InsightForge AI

InsightForge AI is a data analytics workspace for uploading CSV and Excel files, profiling and cleaning data, asking questions in natural language, and producing validated analyses and visualizations. The backend now supports CSV/XLSX ingestion, preserves uploaded source files, stores normalized Parquet data, and returns deterministic dataset profiles.

## Tech stack

- **Frontend:** React 19, JavaScript/JSX, Vite, Tailwind CSS v4, React Router, Axios, Plotly.js, and Lucide React.
- **Backend:** Python, FastAPI, Pydantic Settings, SQLAlchemy, SQLite, structured JSON logging, Pandas, NumPy, PyArrow/Parquet, and openpyxl.
- **AI and analytics:** Groq through ChatGroq, LangGraph with SQLite checkpoints, DuckDB for allowlisted queries, and Pandas for independent verification.

## Directory structure

```text
.
├── backend/
│   ├── app/
│   │   ├── agents/          # specialized workflow agents
│   │   ├── api/             # health and dataset API routes
│   │   ├── core/            # shared infrastructure helpers
│   │   ├── database/        # engine, session, and initialization
│   │   ├── graph/           # LangGraph orchestration and activity
│   │   ├── models/          # Dataset and Conversation SQLAlchemy models
│   │   ├── schemas/         # Pydantic API schemas
│   │   ├── services/        # ingestion, storage, and profiling
│   │   ├── tools/           # deterministic analysis tools
│   │   ├── utils/           # structured logging
│   │   └── main.py          # FastAPI app and lifespan
│   ├── storage/             # local uploads/artifacts
│   ├── tests/               # API tests and CSV/XLSX fixtures
│   ├── API.md               # dataset endpoint reference and sample responses
│   ├── config.py
│   ├── requirements.txt
│   └── .env.example
└── frontend/
    ├── public/
    ├── src/
    │   ├── assets/ components/ context/ hooks/ charts/ layouts/
    │   ├── pages/ services/ styles/ utils/
    │   ├── App.jsx
    │   └── main.jsx
    ├── .env.example
    └── package.json
```

## Requirements

- Python 3.10 or newer
- Node.js 20.19 or newer and npm

## Environment setup

### Backend

From the repository root, create and activate a virtual environment, install dependencies, and copy the example settings:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

On macOS or Linux, activate with `source .venv/bin/activate` and copy settings with `cp .env.example .env`.

`backend/.env.example` contains only safe defaults. Set `GROQ_API_KEY` in your local `backend/.env` to enable optional AI features. Keep the key out of the frontend environment. Both model IDs, timeouts, fallback and output limits are configurable in the backend.

### Frontend

In a second terminal:

```powershell
cd frontend
npm install
Copy-Item .env.example .env.local
```

Set `VITE_API_BASE_URL` in `frontend/.env.local` if the API is hosted somewhere other than `http://localhost:8000/api`. Vite variables are public to browser code; never put secrets in this file.

## Start the applications

Run the backend from the `backend` directory so its local `.env` and SQLite file are found there:

```powershell
python -m uvicorn app.main:app --reload
```

Run the frontend from the `frontend` directory:

```powershell
npm run dev
```

Open the Vite URL printed in the terminal (normally `http://localhost:5173`). FastAPI documentation is at `http://localhost:8000/docs`.

## Browser workflow

1. On the Dashboard, upload a CSV or Excel file. The dataset opens with its profile and six inspection tabs.
2. In **Cleaning**, select a recommendation, preview the before/after changes, and choose **Approve and apply**. Version history records the new version.
3. Select **Analyze dataset** and send a question. The response shows the metric definition, calculated values, validation status, and a Plotly chart when the result supports one. Expand **Agent activity** to inspect the backend workflow.
4. Ask a follow-up in the same conversation. Open **Reports** to download CSV or JSON, or print a completed analysis. The Plotly toolbar can download the chart as an image.

For a sample, upload `backend/tests/fixtures/analytics_climate.csv` and ask “Show the top 2 countries by average rainfall,” then “Now compare their rainfall.” The built-in planner supports these questions without a Groq key. For other phrasing, enable AI-assisted planning in **Settings** and configure Groq on the backend.

Run the frontend checks from `frontend` with `npm run lint` and `npm run build`. To test the production bundle locally with the default backend CORS setting, run `npm run preview -- --port 5173 --strictPort` after stopping the Vite development server. For other frontend origins, set `FRONTEND_ORIGIN` on the backend.

## Health endpoint

`GET http://localhost:8000/api/health` returns:

```json
{
  "status": "healthy",
  "application": "InsightForge AI"
}
```

The FastAPI lifespan initializes `datasets` and `conversations` tables in the configured database before serving requests. The default is `backend/insightforge.db` when started using the command above. Dataset source files and normalized Parquet files are saved under `backend/storage/datasets/`.

## Dataset upload and profiling

Upload a CSV or XLSX file using `POST /api/datasets/upload`. The upload response contains dataset metadata and the complete profile. List, retrieve, preview, profile, and delete routes are also available under `/api/datasets`. See [backend/API.md](backend/API.md) for endpoint documentation and sample responses.

The default upload limit is 50 MiB. Configure it with `MAX_UPLOAD_SIZE_MB` in `backend/.env`. CSV delimiter and common encoding detection, duplicate header normalization, empty/malformed file handling, and original file preservation are included.

Run backend tests from the `backend` directory:

```powershell
python -m pytest
```

## Architecture and status

The backend also supports deterministic cleaning recommendations, previews, approved transformations, and version history. An approved restore creates a new version using the initial dataset, and the uploaded source file stays intact. Use the [cleaning API walkthrough](backend/API.md#dataset-cleaning) to try the workflow.

The semantic API identifies candidate dimensions, measures, dates, identifiers and other roles. It also reports descriptive relationships and suggests questions supported by the current dataset version. The API works without a Groq key. See the [semantic API walkthrough](backend/API.md#semantic-dataset-intelligence).

With Groq configured, you can request optional semantic descriptions or have the model prioritize existing cleaning recommendations. The provider also exposes reusable structured tasks for planning, clarification, and explanations of verified results. See the [Groq setup and live smoke test](backend/API.md#optional-groq-integration).

LangGraph now runs dataset preparation and conversational analytics. Preparation pauses for a cleaning decision and saves its checkpoint. Analytics can use a Groq-generated plan or a caller-supplied plan, and returns verified values with a Plotly-compatible chart when the result supports one. See the [workflow API walkthrough](backend/API.md#langgraph-workflows).

Use the natural-language analytics API to ask ordinary English questions about a dataset. Common questions run locally. The optional Groq planner handles other phrasing, and all plans pass through the same validation and numerical checks. The API supports background runs and follow-up questions about previously returned groups. See the [natural-language analytics walkthrough](backend/API.md#natural-language-analytics).

Analytics responses include responsive Plotly figures when the data supports a chart. The Critic verifies the chart and written answer alongside the numerical results, and the workflow can retry a presentation error once. See [chart selection and validation](backend/API.md#plotly-figures-and-validation).

See [ARCHITECTURE.md](ARCHITECTURE.md) for system boundaries and future phases.
