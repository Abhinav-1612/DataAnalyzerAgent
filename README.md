# InsightForge AI

InsightForge AI is a private analytics workspace for CSV and Excel data. Profile a dataset, approve versioned cleaning changes, and ask questions in plain English. The application executes bounded analytical plans, verifies calculations independently, and returns results with metric definitions, interactive charts, and an agent activity trace.

![InsightForge dashboard with an uploaded climate dataset](docs/screenshots/dashboard.jpg)

![Verified rainfall comparison with a Plotly chart and agent activity](docs/screenshots/analysis.jpg)

## Features

- Uploading a dataset starts preparation of a ranked visualization gallery. The dataset overview shows two leading views. Open **Visualizations** for statistical distributions, relationships, grouped comparisons, time trends and data-quality views appropriate to the uploaded columns.
- Customize measures, grouping, filters, sorting, chart type and presentation. Save a snapshot to reopen it after cleaning. Export chart images, result tables or the plotted data. [Visualization workspace and design audit](docs/visualization-workspace.md)
- Account registration and sign-in with private datasets, conversations, and analysis history.
- CSV and XLSX upload, dataset previews, detailed profiles, and candidate column meanings.
- Cleaning previews, explicit approval, version history, and restoration of original data.
- Natural-language analytics, validated results, and follow-ups that refer to previously selected groups.
- Responsive light and dark workspace, interactive charts, and CSV, JSON, and chart-image downloads.

## Stack and architecture

React, Vite, JavaScript and JSX, Tailwind CSS, React Router, Axios, and Plotly power the frontend. FastAPI, SQLAlchemy, Pandas, DuckDB, and PyArrow run the backend. SQLite is the local metadata default. Docker Compose uses PostgreSQL for accounts, dataset metadata, and job records. Parquet data and per-dataset LangGraph SQLite checkpoints live on a persistent volume.

```mermaid
flowchart LR
    React["React workspace"] --> API["FastAPI and authorization"]
    API --> Metadata["SQLite or PostgreSQL"]
    API --> Supervisor["LangGraph supervisor"]
    Supervisor --> Prep["Profiling, cleaning approval and semantic analysis"]
    Supervisor --> Planner["Local planner or optional Groq"]
    Planner --> Compute["Allowlisted DuckDB and Pandas operations"]
    Compute --> Chart["Plotly chart builder"]
    Chart --> Critic["Independent validation"]
    Critic --> API
    Prep --> Storage["Original files, Parquet versions and checkpoints"]
    Compute --> Storage
```

The supervisor dispatches the specialized agents needed for each task. Dataset preparation can pause at a cleaning approval checkpoint. Analytics runs through planning, execution, visualization, and validation before releasing a result. [Architecture details](ARCHITECTURE.md)

## Local setup

Install Python 3.10 or newer and Node.js 22.12 or newer. From the repository root, start the backend in one terminal.

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python -m uvicorn app.main:app --reload
```

On macOS or Linux, activate with `source .venv/bin/activate` and use `cp .env.example .env`.

In another terminal:

```sh
cd frontend
npm ci
npm run dev
```

Open **http://localhost:5173** and register. Vite proxies `/api` to FastAPI on port 8000. For a separate API origin, configure `VITE_API_BASE_URL` and add the frontend origin to `FRONTEND_ORIGIN` on the backend. Browser cookie authentication requires the frontend and API to be on the same site. Set a stable `AUTH_JWT_SECRET` to keep local sessions valid across backend restarts.

### Optional Groq configuration

Set `GROQ_API_KEY` in `backend/.env` to enable optional AI-assisted planning or semantic interpretation. The defaults are `openai/gpt-oss-120b` and `openai/gpt-oss-20b`. Supported analytical questions, profiling, and cleaning work with the key unset. The backend controls token limits, retries, and fallback. [Groq configuration and provider behavior](backend/API.md#optional-groq-integration)

## Portfolio walkthrough

1. Register and upload `backend/tests/fixtures/analytics_climate.csv` from the dashboard.
2. Review the charts that open on **Overview** after upload. They show filled and missing cells, column types, and the columns most affected by missing values. Explore Data Preview, Data Quality, and Semantic Insights for details.
3. In **Cleaning**, select median imputation for `Sensor_Reading`. Preview and approve the change to create a new version.
4. Open **Analyze dataset** and ask “Show the top 2 countries by average rainfall.” Inspect the table, chart, and agent activity.
5. Ask “Now compare their rainfall” in the same conversation. Open **Analysis history** or **Reports** to revisit the result.

Other questions include “Is rainfall correlated with crop yield?”, “Which columns have the highest missing-value percentage?”, and “What is the yearly drought rate trend?”

Ask Your Data chooses a chart from the result automatically. You can also ask for a specific chart in the message. Try “What is this data about?”, “Explain the rainfall column”, “What about its median?” and “By country?” in one conversation. A single number stays compact. “Graph it” can show the distribution behind a single measure, or redraw a comparison. “Draw a pie chart of countries” requests a specific format.

Follow-ups use the current dataset version and recent conversation checkpoints. Try “Average rainfall by country where rainfall >= 40”, then “What about median?”, “By region?” and “Make a graph on it”. A new conversation starts fresh. Explicit requests for a previous analysis can reuse the latest completed analysis on the same dataset version. Ambiguous calculations and unsupported operations can still require clarification.

## API and testing

FastAPI serves interactive documentation at **http://localhost:8000/docs**. The liveness route is `GET /api/health`. The readiness route is `GET /api/ready`. API clients can register or log in with `?transport=bearer` and send the returned JWT as `Authorization: Bearer <token>`. The browser uses an HttpOnly cookie. [API endpoints and examples](backend/API.md)

```sh
# From backend
python -m pip install -r requirements-dev.txt
python -m pytest -q
python -m tests.evaluate_analytics --output ../docs/evaluation.md

# From frontend
npm run lint
npm run build
npx playwright-core install chromium
npm run test:e2e
```

The browser suite builds the frontend and starts isolated temporary SQLite and Vite preview instances. Set `TEST_PYTHON` to use a specific interpreter or `PLAYWRIGHT_CHROMIUM_EXECUTABLE` to use installed Chromium. Set `INSIGHTFORGE_TEST_URL` to test an isolated deployed stack instead. The tests create synthetic accounts, datasets, and runs. Automated checks use mocked or disabled Groq. [Measured analytical evaluation](docs/evaluation.md)

The [synthetic insurance fixture](backend/tests/fixtures/golden_insurance.csv) includes missing values, a duplicate, and known grouped totals. Run `python -m tests.evaluate_golden --output ../docs/golden-evaluation.md` from `backend` to check the [expected answers](backend/tests/fixtures/golden_insurance_cases.json), chart values, and cleaning results. [Golden evaluation results](docs/golden-evaluation.md)

## Docker deployment

1. Copy the root `.env.example` to `.env`. Generate two independent random values with `python -c "import secrets; print(secrets.token_hex(32))"`. Put one in `POSTGRES_PASSWORD` and the other in `AUTH_JWT_SECRET`.
2. Run `docker compose config --quiet` and `docker compose up --build -d --wait`.
3. Open **http://localhost:8080** and register. Nginx serves the UI and proxies `/api` on the same origin. PostgreSQL and FastAPI stay on the Compose network.

For access beyond the local machine, use an HTTPS reverse proxy, set `APP_ORIGIN` to the public origin, and set `AUTH_COOKIE_SECURE=true`. Compose binds to loopback by default. Set `AUTH_ALLOW_REGISTRATION=false` after creating demo accounts if registration should be closed. Adjust `MAX_UPLOAD_SIZE_MB` and `NGINX_MAX_UPLOAD_BODY` together when increasing the upload limit. Back up the PostgreSQL metadata and the dataset volume together. A normal `docker compose down` preserves both volumes.

Existing local datasets keep their files and history after the ownership upgrade. Register the intended account, then assign the specific dataset from the `backend` directory.

```sh
python -m app.database.claim_legacy --dataset DATASET_UUID --email owner@example.com
```

## Known limitations

- The deployment targets one backend service. Job scheduling and live agent activity are process-local. Checkpoints persist, and saved background jobs can be checked or resumed after a restart.
- The default upload limit is 50 MiB. XLSX reads the first worksheet, and profiling and cleaning work in memory within configured bounds.
- Account email verification, password recovery, distributed abuse controls, and managed TLS are outside this version. Groq shares the configured account quota.
- The evaluation covers small, known fixtures. It measures the tested questions and configuration. [Security review and deployment evidence](docs/release-verification.md)
