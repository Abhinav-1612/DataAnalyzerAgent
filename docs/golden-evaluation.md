# Golden insurance evaluation

Recorded 2026-12-28 on Windows with Python 3.13.9.

The synthetic CSV and expected answers are checked into the repository. The run used an isolated SQLite API via FastAPI TestClient with Groq disabled. Each latency includes authentication, planning, calculation, chart generation, and validation for one API request. Upload and cleaning requests are excluded from latency.

| Metric | Result |
| --- | --- |
| Cases with all expected checks passing | 23/23 (100.0%) |
| Upload and cleaning checks | 9/9 |
| Median latency | 204.1 ms |
| p95 latency, nearest rank | 279.3 ms |
| Response status | 23/23 |
| Result kind | 3/3 |
| Labels and order | 11/11 |
| Chart | 23/23 |
| Answer | 1/1 |
| Summary statistics | 1/1 |
| Operation | 18/18 |
| Aggregation | 17/17 |
| Numerical values | 18/18 |
| Independent validation | 18/18 |
| Answer and definition | 18/18 |
| Metric column | 12/12 |
| Observations | 7/7 |
| Denominators | 1/1 |
| Conversation reused | 1/1 |
| Fallback explanation | 1/1 |
| Safe clarification | 2/2 |
| Dataset version | 1/1 |

## Per-case results

| Case | API status | Failed checks | ms |
| --- | --- | --- | --- |
| columns | completed | — | 367.9 |
| column-count | completed | — | 96.2 |
| numeric-summary | completed | — | 159.1 |
| row-count | completed | — | 152.6 |
| unique-policies | completed | — | 138.9 |
| charges-total | completed | — | 147.7 |
| charges-average | completed | — | 137.7 |
| east-average | completed | — | 279.3 |
| age-filter | completed | — | 162.3 |
| smoker-count | completed | — | 142.9 |
| smoker-rank | completed | — | 197.5 |
| smoker-rate | completed | — | 228.2 |
| region-mean | completed | — | 226.6 |
| region-pie | completed | — | 204.1 |
| share-chart | completed | — | 208.9 |
| smoker-comparison | completed | — | 206.3 |
| top-regions | completed | — | 223.1 |
| rechart | completed | — | 208.9 |
| missing | completed | — | 172.4 |
| invalid-pie | completed | — | 220.6 |
| unsupported-forecast | needs_clarification | — | 167.5 |
| ambiguous-rate | needs_clarification | — | 234.4 |
| cleaned-total | completed | — | 276.9 |
