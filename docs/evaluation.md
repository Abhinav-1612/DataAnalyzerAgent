# Analytical evaluation

Recorded 2026-12-28 on Windows with Python 3.13.9.
The target was an isolated SQLite API with FastAPI TestClient. Three synthetic datasets were tested with the deterministic planner and Groq disabled.
Each latency measures a synchronous authenticated analysis request, including graph execution and validation. Registration and uploads are excluded.
The first analysis on each dataset includes cold setup. Results and chart data were compared against fixture expectations. The scatter cases verify the first 10 returned points and the disclosure that the correlation uses all 12 pairs.

| Measure | Observed |
| --- | --- |
| Columns | 41/41 |
| Operation | 45/45 |
| Numbers | 41/41 |
| Chart | 41/41 |
| Explanation | 41/41 |
| Unsupported | 4/4 |
| Cases with any failed check | 0/45 (0.0%) |
| Latency median | 218.9 ms |
| Latency p95 (nearest rank) | 310.8 ms |
| Latency maximum | 557.1 ms |

The explanation checks cover the requested method and outcome or group labels. This fixture run does not estimate production throughput or Groq planning quality.

## Per-question results

| # | Dataset | Question | API status | Failed checks | ms |
| --- | --- | --- | --- | --- | --- |
| 1 | Climate | Which country has the highest drought rate? | completed | — | 557.1 |
| 2 | Climate | Show the top 10 countries by average rainfall | completed | — | 214.2 |
| 3 | Climate | Show the bottom 2 countries by median rainfall | completed | — | 203.2 |
| 4 | Climate | Compare average rainfall by country in ascending order | completed | — | 202.3 |
| 5 | Climate | Compare average rainfall by country in reverse alphabetical order | completed | — | 223.0 |
| 6 | Climate | What is the yearly drought rate trend? | completed | — | 233.9 |
| 7 | Climate | What is the average rainfall? | completed | — | 231.4 |
| 8 | Climate | What is the median rainfall? | completed | — | 381.4 |
| 9 | Climate | What is the sum of rainfall? | completed | — | 191.3 |
| 10 | Climate | What is the minimum rainfall? | completed | — | 199.9 |
| 11 | Climate | What is the maximum rainfall? | completed | — | 187.7 |
| 12 | Climate | What is the highest rainfall? | completed | — | 207.1 |
| 13 | Climate | Count records by country | completed | — | 205.1 |
| 14 | Climate | How many distinct countries? | completed | — | 193.1 |
| 15 | Climate | How many records where rainfall >= 40? | completed | — | 201.5 |
| 16 | Climate | What is average rainfall where country equals Aster? | completed | — | 291.4 |
| 17 | Climate | What is average rainfall where country equals aster? | completed | — | 225.1 |
| 18 | Climate | What is average rainfall where country is not Cedar? | completed | — | 220.8 |
| 19 | Climate | What is average rainfall where rainfall > 20 and rainfall <= 40? | completed | — | 221.7 |
| 20 | Climate | What is average rainfall in 2019? | completed | — | 204.6 |
| 21 | Climate | What is average rainfall before 2020? | completed | — | 196.2 |
| 22 | Climate | What is average rainfall after 2020? | completed | — | 214.6 |
| 23 | Climate | What is average rainfall since 2020? | completed | — | 210.4 |
| 24 | Climate | What is average rainfall between 2018 and 2019? | completed | — | 220.9 |
| 25 | Climate | Compare temperature across countries | completed | — | 266.2 |
| 26 | Climate | Which region has the highest average crop yield? | completed | — | 250.3 |
| 27 | Climate | Compare drought rates before and after 2020 | completed | — | 310.8 |
| 28 | Climate | What is the overall drought rate? | completed | — | 253.6 |
| 29 | Climate | Is rainfall correlated with crop yield? | completed | — | 239.1 |
| 30 | Climate | Show a scatter correlation of crop yield and rainfall | completed | — | 242.4 |
| 31 | Climate | Show the distribution of crop yield in 4 bins | completed | — | 220.3 |
| 32 | Climate | Identify unusual values in the rainfall column | completed | — | 215.7 |
| 33 | Climate | Find outliers in rainfall using z-score threshold 2 | completed | — | 187.6 |
| 34 | Climate | Which columns have the highest missing-value percentage? | completed | — | 172.0 |
| 35 | Climate | What percentage of Drought_Status is missing? | completed | — | 218.9 |
| 36 | Climate | Show the top 2 columns by missing percentage | completed | — | 151.6 |
| 37 | Sales | What is the total revenue? | completed | — | 270.9 |
| 38 | Sales | Which region has the highest total revenue? | completed | — | 238.0 |
| 39 | Sales | How many distinct regions? | completed | — | 181.8 |
| 40 | Climate | Show the top 2 countries by average rainfall | completed | — | 306.1 |
| 41 | Climate | Now compare their rainfall | completed | — | 259.5 |
| 42 | Severity only | What is the drought rate? | needs_clarification | — | 226.2 |
| 43 | Severity only | Forecast drought in 2030 | needs_clarification | — | 157.3 |
| 44 | Climate | Show the top 10 | needs_clarification | — | 178.3 |
| 45 | Severity only | Compare their drought index | needs_clarification | — | 187.2 |
