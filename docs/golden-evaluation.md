# Golden insurance evaluation

Recorded 2026-12-28 on Windows with Python 3.13.9.

The synthetic CSV and expected answers are checked into the repository. The run used an isolated SQLite API via FastAPI TestClient with Groq disabled. Each latency includes authentication, planning, calculation, chart generation, and validation for one API request. Upload and cleaning requests are excluded from latency.

| Metric | Result |
| --- | --- |
| Cases with all expected checks passing | 21/21 (100.0%) |
| Upload and cleaning checks | 9/9 |
| Median latency | 210.3 ms |
| p95 latency, nearest rank | 445.5 ms |
| Response status | 21/21 |
| Result kind | 1/1 |
| Labels and order | 11/11 |
| Chart | 21/21 |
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
| columns | completed | — | 456.8 |
| row-count | completed | — | 185.3 |
| unique-policies | completed | — | 179.9 |
| charges-total | completed | — | 173.2 |
| charges-average | completed | — | 175.7 |
| east-average | completed | — | 214.3 |
| age-filter | completed | — | 215.8 |
| smoker-count | completed | — | 445.5 |
| smoker-rank | completed | — | 196.4 |
| smoker-rate | completed | — | 202.6 |
| region-mean | completed | — | 190.3 |
| region-pie | completed | — | 230.0 |
| share-chart | completed | — | 210.3 |
| smoker-comparison | completed | — | 225.1 |
| top-regions | completed | — | 283.2 |
| rechart | completed | — | 212.8 |
| missing | completed | — | 167.4 |
| invalid-pie | completed | — | 211.4 |
| unsupported-forecast | needs_clarification | — | 136.1 |
| ambiguous-rate | needs_clarification | — | 160.0 |
| cleaned-total | completed | — | 373.3 |
