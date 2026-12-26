# Phase 10 release verification

InsightForge AI was prepared for a portfolio demo with local SQLite and a Docker Compose deployment backed by PostgreSQL. The deployment workflow is in the [README](../README.md#docker-deployment). The [analytical evaluation](evaluation.md) records the observed results and per-question request times.

## Checks executed

| Check | Observed result |
| --- | --- |
| Pytest | 136 passed, including uploads, deterministic services, mocked Groq, workflow recovery, authorization, and cross-account data isolation |
| Chromium with Vite preview and SQLite | Six browser scenarios passed, from account creation and CSV/XLSX upload through approved cleaning, verified charts and follow-ups, reports, and sign-out |
| Chromium with Compose and PostgreSQL | The same six scenarios passed through the deployed Nginx frontend. PostgreSQL, the backend, and Nginx passed their health checks |
| Compose restart | The signed-in session, cleaned dataset version, preview, and saved analysis and history were available after restarting FastAPI. Nginx served the JavaScript bundle with gzip |
| Analytical evaluation | 45 cases, with 41 verified calculations and chart checks and four correctly withheld unsupported answers. The measured median and p95 were 180.8 ms and 275.3 ms |
| Frontend checks | Production build and lint passed. Project source and the installed dependency tree passed the JavaScript-only checks |
| Package advisory scans | `npm audit` found zero vulnerabilities and `pip-audit` reported no known vulnerabilities for the resolved runtime requirements |

Vite reported a size warning for the Plotly chunk. Charts load it on demand. The package scans apply to the checked dependency resolutions and advisory data at the time of the run.

## Security review

| Boundary | Review and controls |
| --- | --- |
| Credentials and sessions | Argon2id hashes passwords. Signed, expiring JWTs identify server-side sessions. Logout revokes the session. The browser receives an HttpOnly, SameSite=Strict cookie and writes require an allowed Origin. HTTPS deployments enable Secure cookies. |
| Accounts and ownership | All dataset routes resolve the account and owner before accessing data. Workflow execution retains that owner scope, and conversations, reports, and history are reached through the owned dataset. Existing unowned rows can be assigned by an operator. |
| Files and uploads | Multipart requests and actual file bytes are bounded. CSV record width, row, column and cell limits, XLSX archive expansion, and sanitized names protect ingestion. Original files are stored in UUID-scoped directories. The storage checks fail closed when an artifact resolves outside its dataset directory. |
| Queries and code execution | Pydantic plans allow a fixed set of operations. Column identifiers resolve against registered columns, predicate values are bound, and DuckDB external access is disabled. The application has no arbitrary model-generated Python or SQL execution path. |
| Untrusted data and Groq | Tabular values are data. Provider tasks use bounded summaries and exclude raw samples where building prompts. Column metadata can still contain misleading instructions. Structured outputs are validated against the allowlist, and calculation and chart checks run before release. Groq credentials stay in backend configuration. |
| Output and browser access | Exact origins are configured in FastAPI. The Docker deployment serves the API and UI on a single origin. Text uses React escaping, chart labels are escaped, and CSV downloads protect spreadsheet formula-like text. API validation responses omit submitted input values. |
| Database and deployment | Compose publishes the frontend on loopback by default. PostgreSQL and FastAPI are reachable only on the Compose network, and app credentials are injected at runtime. Files, checkpoints, and PostgreSQL metadata persist on separate volumes. Backups need both volumes. |

The authentication review follows the documented Argon2id settings and JWT guidance. [OWASP password storage](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html), [FastAPI authentication](https://fastapi.tiangolo.com/tutorial/security/oauth2-jwt/)

Deployment readiness checks wait for the database and API, while SQLAlchemy uses the psycopg PostgreSQL driver. [Compose startup order](https://docs.docker.com/compose/how-tos/startup-order/), [SQLAlchemy PostgreSQL dialect](https://docs.sqlalchemy.org/en/20/dialects/postgresql.html)

## Performance review

- Profiling and Parquet conversion share one parsed dataset. CSV width is checked before parsing, and XLSX rows are bounded during ingestion. Parsing runs in a worker thread so it does not block the API event loop.
- Analytical queries load only required Parquet columns. Deterministic execution and verification reuse that projection within a workflow. SQL resources and result rows are bounded. Preview batches and dataset list pages are bounded.
- Chat runs analytics in the background and polls a compact activity route. Persisted jobs can be resumed. Profiles, semantic metadata, and bounded provider responses are reused when the dataset version matches.
- Second-instance scaling, sustained concurrency, large-data throughput, backup recovery, and real Groq quotas require separate deployment testing. The recorded latency measures small synthetic fixtures.

## Deployment limits

The tested topology is a loopback demo and a single backend process. An internet deployment requires TLS, operational monitoring, backup and restore validation, and abuse controls suited to expected traffic. The built-in auth throttling is process-local and may be shared by clients behind a proxy. Registration has no email verification or recovery flow. Public signup with a configured Groq key shares a provider quota. No independent penetration test was performed.
