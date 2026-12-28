# Transaction Analytics API

A REST API for transaction analytics in financial services — built with the
**Python standard library only** (no pip installs): SQLite for storage, SQL
for aggregation, `http.server` for the API layer.

It generates a realistic synthetic dataset (20,000 transactions, 1,500
customers, one year), loads it into SQLite with amounts stored as integer
cents for exact totals, and serves KPIs, category/channel breakdowns, daily
volume, top customers and filtered transaction search as JSON.

**Author:** Hossein Zarei Karyani — Big Data, Python Automation & SQL Reporting
**Portfolio:** https://thehosseinzarei.github.io/

## Quick start

```bash
python main.py            # build dataset, print report, save output/report.json
python main.py --serve    # same, then serve the API on http://127.0.0.1:8000
python -m unittest discover -s tests -v
```

Requires Python 3.10+. No third-party dependencies.

## Endpoints

| Route | Description |
|---|---|
| `GET /health` | Liveness check |
| `GET /api/summary` | Headline KPIs (revenue counts completed transactions only) |
| `GET /api/daily?limit=30` | Daily completed volume and revenue |
| `GET /api/categories` | Revenue, share % and average ticket per category |
| `GET /api/channels` | Volume, failure rate and revenue per channel |
| `GET /api/top-customers?limit=10` | Highest-spending customers |
| `GET /api/transactions` | Filtered, paginated search: `category`, `status`, `customer_id`, `min_amount`, `page`, `page_size` |

Invalid parameters return `400` with a JSON error; unknown routes return `404`.

```bash
curl localhost:8000/api/summary
curl "localhost:8000/api/transactions?category=groceries&min_amount=100&page_size=5"
```

## Real run output

Dataset generated and queried on 2026-12-27 (deterministic, seed 42):

```
Loaded 20,000 transactions in 1.56s; 5 report queries in 52ms
Revenue (completed): EUR 1,328,922.42 from 19,346 transactions, 1,499 customers
Avg ticket: EUR 68.69 | failure rate: 1.67% | 2026-01-01 .. 2026-12-20

Top categories by revenue:
  groceries      EUR   247,490.75  (18.62% of revenue, avg EUR 49.41)
  travel         EUR   241,696.44  (18.19% of revenue, avg EUR 317.19)
  shopping       EUR   237,730.58  (17.89% of revenue, avg EUR 95.36)

Failure rate by channel:
  card       1.18%  (10,489 transactions)
  mobile     2.10%  (6,188 transactions)
  online     3.41%  (2,315 transactions)
  transfer   0.10%  (1,008 transactions)
```

`GET /api/summary` returns:

```json
{"total_transactions": 20000, "completed": 19346, "pending": 320, "failed": 334,
 "failure_rate_pct": 1.67, "unique_customers": 1499, "revenue_eur": 1328922.42,
 "avg_ticket_eur": 68.69, "first_date": "2026-01-01", "last_date": "2026-12-20"}
```

## How the data is modelled

Uniform random data makes analytics meaningless, so the generator models:

- **Category ticket sizes** — log-normal amounts per category (groceries
  median €42, travel €240), so revenue share differs from transaction share.
- **Channel failure rates** — online fails ~3.4%, transfers ~0.1%.
- **Seasonality** — weekend and payday (1st/15th) volume lift, growth over the year.
- **Long-tail customers** — a few customers transact far more than the rest,
  which is what makes "top customers" an interesting query.

## Design notes

- **Integer cents everywhere.** Money is never a float inside the database or
  the aggregation SQL; conversion to euros happens only in API responses.
- **Routing is separated from HTTP.** `server.route()` is a pure function of
  (connection, path, query), so endpoint logic is unit-testable without a
  socket — and the test suite also runs true end-to-end HTTP tests on an
  ephemeral port.
- **Indexed access paths** on date, customer, category and status keep the
  report queries at ~10 ms each over 20,000 rows.

## Project structure

```
analytics.py      SQL aggregation layer (summary, breakdowns, search)
generate_data.py  Deterministic synthetic dataset generator
server.py         REST API (stdlib http.server)
main.py           Demo: build data, print report, optionally serve
tests/test_api.py 12 unit + end-to-end HTTP tests
output/           Generated report.json from the demo run
```

## Tests

12 tests, all passing: KPI correctness (completed-only revenue), category
shares summing to 100%, channel failure rates, pagination/filtering
(including rejection of non-finite `min_amount` values such as `nan`),
generator determinism, and end-to-end HTTP checks including `400`/`404`
handling.

## License

MIT — see [LICENSE](LICENSE).
