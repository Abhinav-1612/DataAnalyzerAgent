# InsightForge AI Architecture

## Goals and boundaries

- Keep the React client separate from the FastAPI service; browser code never receives the Groq API key.
- Keep core ingestion, profiling, cleaning, and numerical execution deterministic and useful without an LLM.
- Treat uploaded files and their cell contents as untrusted data. Dataset text is never agent instruction.
- Preserve the original upload and record cleaning actions as a separate, traceable transformation history.
- Convert natural-language questions into validated, typed plans. Execute plans through allow-listed Pandas/DuckDB operations rather than model-generated Python or unrestricted SQL.
- Send Groq only schema metadata, selected samples, and summarized results needed for language understanding or explanation.

## Repository layout

```text
.
├── backend/
│   ├── app/
│   │   ├── agents/              # logical agent roles
│   │   ├── api/                 # HTTP routes (health is implemented)
│   │   ├── core/                # shared infrastructure helpers
│   │   ├── database/            # SQLAlchemy base, engine, session, initialization
│   │   ├── graph/               # LangGraph workflow
│   │   ├── models/              # Dataset and Conversation SQLAlchemy models
│   │   ├── schemas/             # Pydantic API schemas
│   │   ├── services/            # application services
│   │   ├── tools/               # allow-listed analysis tools
│   │   ├── utils/               # structured logging
│   │   └── main.py              # FastAPI application and router registration
│   ├── storage/                 # local uploads and Parquet artifacts
│   ├── tests/
│   ├── config.py
│   ├── requirements.txt
│   └── .env.example              # safe defaults only; no secrets
├── frontend/
│   ├── public/
│   ├── src/
│   │   ├── assets/ charts/ components/ context/ hooks/ layouts/
│   │   ├── pages/ services/ styles/ utils/
│   │   ├── App.jsx
│   │   └── main.jsx
│   ├── .env.example
│   └── package.json
├── README.md
└── ARCHITECTURE.md
```

The project includes a FastAPI backend, SQLite storage, and a React workspace built with JavaScript and JSX. The backend ingests and profiles datasets, supports approved and versioned cleaning, builds semantic profiles, and uses LangGraph to run preparation and analytics workflows. The browser reads dataset and analysis history from the API, polls background executions and agent status, and renders the verified Plotly specifications. Theme, display name, and AI-assisted planning preferences are stored in the browser.

## Backend responsibilities

- **API:** Validate requests and responses with Pydantic, enforce upload limits and supported file types, and delegate work to services.
- **Ingestion:** Parse CSV/XLSX safely, assign a dataset identifier, preserve the source, and create a normalized analytical copy (Parquet when appropriate).
- **Metadata and persistence:** Store dataset records, ownership/session metadata, and transformation history with SQLAlchemy. Use SQLite locally and keep database access compatible with PostgreSQL.
- **Profiling and cleaning:** Compute data types, null counts, duplicates, ranges, and candidate cleaning actions deterministically. Apply explicit, recorded transformations to a derived dataset.
- **Semantic mapping:** Combine column names, types, cardinality, missingness, bounded samples, and descriptive relationships to propose column roles and useful questions. Store the results by dataset version. Optional provider descriptions are separate annotations and leave deterministic classifications and statistics intact.
- **Planning and execution:** Convert a question into a constrained Pydantic plan. Validate referenced columns, operations, limits, and chart intent before executing deterministic Pandas/DuckDB operations.
- **Visualization and reporting:** Return serializable Plotly figure specifications and concise evidence-backed summaries. The critic checks results against execution output before a response is shown.
- **LLM provider:** A single ChatGroq provider owns model selection, strict schema requests, validation, timeouts, retries, fallback, and usage totals. An explicit health check queries model availability. The optional semantic and cleaning routes send bounded metadata and return advice alongside the deterministic services.

## Agent and workflow responsibilities

LangGraph owns workflow transitions and persists JSON-compatible checkpoints in SQLite beside the dataset artifacts. The graph state holds a version reference, bounded summaries, and agent events. Dataset frames and live service clients stay outside the checkpoint.

1. **Supervisor / Orchestrator:** Route the request and track workflow status.
2. **Data Profiling:** Gather or retrieve deterministic profile metadata.
3. **Data Cleaning:** Recommend transformations and apply only explicit approved actions.
4. **Semantic Analysis:** Map user language to real dataset columns and concepts.
5. **Query Planning:** Produce a typed, constrained analytical plan (LLM-assisted when configured).
6. **Data Execution:** Run validated operations locally against the selected dataset.
7. **Visualization:** Select chart forms and build Plotly specifications from actual results.
8. **Critic / Validation:** Check plan execution, result consistency, and evidence for narrative claims.

Preparation routes through profiling, cleaning recommendations, human review, optional cleaning, and semantic analysis. Analytics routes through semantic analysis, structured query planning, DuckDB execution, optional Plotly visualization, and independent Pandas checks before release. The optional semantic and explanation calls can degrade gracefully. With no key, analytics can still execute an explicit structured plan.

The natural-language endpoint uses the same analytics graph with an expanded plan schema. Local rules cover common English operations. Groq can propose a strict structured plan for other wording. The execution agent validates column roles and denominators, then reads one bounded Parquet projection for DuckDB execution and the independent Pandas check. Profiles supply exact unfiltered missingness counts. A new workflow can reuse a verified plan or a bounded selection of groups from the same conversation and dataset version.

The Visualization Agent encodes existing result fields into Plotly traces. Chart selection checks grouping shape, ordering, and cardinality. The Critic checks outgoing chart channels and the deterministic narrative against verified execution results. LangGraph can route one presentation repair to visualization or answer composition. Numerical mismatches stop release.

## Typical analysis flow

```text
Browser upload → API validation → preserve source → profile + persist metadata
Browser question → supervisor → profile/semantic context → validated plan
             → deterministic execution → critic checks → Plotly spec + explanation → browser
```

The API should expose stable dataset and analysis identifiers so longer-running work can be polled without keeping a request open indefinitely. Dataset-specific endpoints should enforce file-size, file-type, and resource limits.

## Frontend responsibilities

- Provide upload and dataset selection, profile and cleaning review, question entry, analysis status, tabular results, interactive Plotly charts, and report views.
- Keep API calls in a reusable client module and rendering components separate from pages.
- Render only server-returned result data and chart specifications; never execute generated code from the server or model.

## Phased delivery plan

1. **Architecture and workspace baseline** — inspect the repository and establish these boundaries and delivery stages.
2. **Backend foundation** — settings, FastAPI app, health endpoint, schemas, database session, and API error handling.
3. **Dataset lifecycle** — upload validation, source preservation, metadata persistence, Parquet artifacts, and deterministic profile.
4. **Cleaning and semantic context** — transformation history, cleaning recommendations, and column-role metadata.
5. **Safe analytics core** — validated plan schema and deterministic Pandas/DuckDB execution with result checks.
6. **Groq and LangGraph** — centralized provider, model configuration, workflow state, and optional language-assisted planning/explanations.
7. **Visualization and reports** — Plotly specs, evidence-backed summaries, and report endpoint.
8. **React application** — Vite/Tailwind shell and connected upload, dataset, analysis, and result experiences.
9. **Integration and hardening** — end-to-end behavior, documentation, limits, and deployment configuration.

Each implementation phase should add focused tests for the code introduced, run the relevant checks, and update run instructions. No application behavior is claimed as implemented in this architecture phase.
