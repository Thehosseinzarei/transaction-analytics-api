"""SQL analytics over a SQLite transaction store.

Amounts are stored as integer cents so every total is exact; they are
converted back to euros only at the edge (API / reports).
"""
from __future__ import annotations

import math
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS transactions (
    id            INTEGER PRIMARY KEY,
    customer_id   INTEGER NOT NULL,
    occurred_at   TEXT    NOT NULL,          -- ISO date, YYYY-MM-DD
    category      TEXT    NOT NULL,
    channel       TEXT    NOT NULL,
    amount_cents  INTEGER NOT NULL CHECK (amount_cents > 0),
    status        TEXT    NOT NULL CHECK (status IN ('completed', 'pending', 'failed'))
);
CREATE INDEX IF NOT EXISTS idx_tx_date     ON transactions (occurred_at);
CREATE INDEX IF NOT EXISTS idx_tx_customer ON transactions (customer_id);
CREATE INDEX IF NOT EXISTS idx_tx_category ON transactions (category);
CREATE INDEX IF NOT EXISTS idx_tx_status   ON transactions (status);
"""


def connect(db_path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: str | Path) -> sqlite3.Connection:
    conn = connect(db_path)
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


def insert_transactions(conn: sqlite3.Connection, rows: list[dict]) -> int:
    conn.executemany(
        """INSERT INTO transactions
           (customer_id, occurred_at, category, channel, amount_cents, status)
           VALUES (:customer_id, :occurred_at, :category, :channel,
                   :amount_cents, :status)""",
        rows,
    )
    conn.commit()
    return len(rows)


def _eur(cents: int | None) -> float:
    return round((cents or 0) / 100, 2)


def summary(conn: sqlite3.Connection) -> dict:
    """Headline KPIs. Revenue counts completed transactions only."""
    row = conn.execute(
        """
        SELECT
            COUNT(*)                                            AS total,
            SUM(status = 'completed')                           AS completed,
            SUM(status = 'pending')                             AS pending,
            SUM(status = 'failed')                              AS failed,
            COUNT(DISTINCT customer_id)                         AS customers,
            SUM(CASE WHEN status = 'completed'
                     THEN amount_cents ELSE 0 END)              AS revenue_cents,
            AVG(CASE WHEN status = 'completed'
                     THEN amount_cents END)                     AS avg_ticket_cents,
            MIN(occurred_at)                                    AS first_date,
            MAX(occurred_at)                                    AS last_date
        FROM transactions
        """
    ).fetchone()
    total = row["total"] or 0
    return {
        "total_transactions": total,
        "completed": row["completed"] or 0,
        "pending": row["pending"] or 0,
        "failed": row["failed"] or 0,
        "failure_rate_pct": round(100 * (row["failed"] or 0) / total, 2) if total else 0.0,
        "unique_customers": row["customers"] or 0,
        "revenue_eur": _eur(row["revenue_cents"]),
        "avg_ticket_eur": _eur(round(row["avg_ticket_cents"])) if row["avg_ticket_cents"] else 0.0,
        "first_date": row["first_date"],
        "last_date": row["last_date"],
    }


def daily_volume(conn: sqlite3.Connection, limit: int = 30) -> list[dict]:
    """Most recent days with completed volume, oldest first."""
    rows = conn.execute(
        """
        SELECT occurred_at AS date,
               COUNT(*)    AS transactions,
               SUM(amount_cents) AS revenue_cents
        FROM transactions
        WHERE status = 'completed'
        GROUP BY occurred_at
        ORDER BY occurred_at DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [
        {"date": r["date"], "transactions": r["transactions"],
         "revenue_eur": _eur(r["revenue_cents"])}
        for r in reversed(rows)
    ]


def category_breakdown(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        """
        SELECT category,
               COUNT(*)          AS transactions,
               SUM(amount_cents) AS revenue_cents,
               AVG(amount_cents) AS avg_cents
        FROM transactions
        WHERE status = 'completed'
        GROUP BY category
        ORDER BY revenue_cents DESC
        """
    ).fetchall()
    total = sum(r["revenue_cents"] for r in rows) or 1
    return [
        {
            "category": r["category"],
            "transactions": r["transactions"],
            "revenue_eur": _eur(r["revenue_cents"]),
            "revenue_share_pct": round(100 * r["revenue_cents"] / total, 2),
            "avg_ticket_eur": _eur(round(r["avg_cents"])),
        }
        for r in rows
    ]


def channel_breakdown(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        """
        SELECT channel,
               COUNT(*) AS transactions,
               SUM(status = 'failed') AS failed,
               SUM(CASE WHEN status = 'completed'
                        THEN amount_cents ELSE 0 END) AS revenue_cents
        FROM transactions
        GROUP BY channel
        ORDER BY transactions DESC
        """
    ).fetchall()
    return [
        {
            "channel": r["channel"],
            "transactions": r["transactions"],
            "failure_rate_pct": round(100 * r["failed"] / r["transactions"], 2),
            "revenue_eur": _eur(r["revenue_cents"]),
        }
        for r in rows
    ]


def top_customers(conn: sqlite3.Connection, limit: int = 10) -> list[dict]:
    rows = conn.execute(
        """
        SELECT customer_id,
               COUNT(*)          AS transactions,
               SUM(amount_cents) AS spent_cents,
               MAX(occurred_at)  AS last_transaction
        FROM transactions
        WHERE status = 'completed'
        GROUP BY customer_id
        ORDER BY spent_cents DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [
        {
            "customer_id": r["customer_id"],
            "transactions": r["transactions"],
            "total_spent_eur": _eur(r["spent_cents"]),
            "last_transaction": r["last_transaction"],
        }
        for r in rows
    ]


def list_transactions(
    conn: sqlite3.Connection,
    *,
    category: str | None = None,
    status: str | None = None,
    customer_id: int | None = None,
    min_amount_eur: float | None = None,
    page: int = 1,
    page_size: int = 50,
) -> dict:
    """Filtered, paginated transaction listing (newest first)."""
    if page < 1 or page_size < 1:
        raise ValueError("page and page_size must be >= 1")
    if min_amount_eur is not None and (
        not math.isfinite(min_amount_eur) or min_amount_eur < 0
    ):
        raise ValueError("min_amount_eur must be a finite number >= 0")
    where, params = [], []
    if category:
        where.append("category = ?"); params.append(category)
    if status:
        where.append("status = ?"); params.append(status)
    if customer_id is not None:
        where.append("customer_id = ?"); params.append(customer_id)
    if min_amount_eur is not None:
        where.append("amount_cents >= ?"); params.append(round(min_amount_eur * 100))
    clause = f"WHERE {' AND '.join(where)}" if where else ""

    total = conn.execute(
        f"SELECT COUNT(*) FROM transactions {clause}", params
    ).fetchone()[0]
    rows = conn.execute(
        f"""SELECT id, customer_id, occurred_at, category, channel,
                   amount_cents, status
            FROM transactions {clause}
            ORDER BY occurred_at DESC, id DESC
            LIMIT ? OFFSET ?""",
        (*params, page_size, (page - 1) * page_size),
    ).fetchall()
    return {
        "page": page,
        "page_size": page_size,
        "total": total,
        "pages": (total + page_size - 1) // page_size if total else 0,
        "items": [
            {
                "id": r["id"],
                "customer_id": r["customer_id"],
                "date": r["occurred_at"],
                "category": r["category"],
                "channel": r["channel"],
                "amount_eur": _eur(r["amount_cents"]),
                "status": r["status"],
            }
            for r in rows
        ],
    }
