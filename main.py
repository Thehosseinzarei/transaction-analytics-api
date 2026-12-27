"""Demo entry point.

    python main.py            # build the dataset, print a report, save JSON
    python main.py --serve    # ... then start the REST API on :8000
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import analytics
from generate_data import generate

DB = Path(__file__).parent / "transactions.db"
OUT = Path(__file__).parent / "output" / "report.json"


def build_and_report() -> dict:
    if DB.exists():
        DB.unlink()
    conn = analytics.init_db(DB)

    t0 = time.perf_counter()
    rows = generate()
    analytics.insert_transactions(conn, rows)
    load_s = time.perf_counter() - t0

    t0 = time.perf_counter()
    report = {
        "summary": analytics.summary(conn),
        "categories": analytics.category_breakdown(conn),
        "channels": analytics.channel_breakdown(conn),
        "top_customers": analytics.top_customers(conn, 5),
        "last_7_days": analytics.daily_volume(conn, 7),
    }
    query_s = time.perf_counter() - t0
    conn.close()

    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(report, indent=2))

    s = report["summary"]
    print(f"Loaded {len(rows):,} transactions in {load_s:.2f}s; "
          f"5 report queries in {query_s * 1000:.0f}ms")
    print(f"Revenue (completed): EUR {s['revenue_eur']:,.2f} from "
          f"{s['completed']:,} transactions, {s['unique_customers']:,} customers")
    print(f"Avg ticket: EUR {s['avg_ticket_eur']:.2f} | "
          f"failure rate: {s['failure_rate_pct']}% | "
          f"{s['first_date']} .. {s['last_date']}")
    print("\nTop categories by revenue:")
    for c in report["categories"][:5]:
        print(f"  {c['category']:<14} EUR {c['revenue_eur']:>12,.2f}  "
              f"({c['revenue_share_pct']}% of revenue, "
              f"avg EUR {c['avg_ticket_eur']:.2f})")
    print("\nFailure rate by channel:")
    for c in report["channels"]:
        print(f"  {c['channel']:<10} {c['failure_rate_pct']}%  "
              f"({c['transactions']:,} transactions)")
    print(f"\nFull report saved to {OUT.relative_to(Path(__file__).parent)}")
    return report


if __name__ == "__main__":
    build_and_report()
    if "--serve" in sys.argv:
        from server import serve
        serve(DB)
