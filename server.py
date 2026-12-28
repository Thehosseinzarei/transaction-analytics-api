"""REST API over the transaction store — Python standard library only.

Endpoints
---------
GET /health
GET /api/summary
GET /api/daily?limit=30
GET /api/categories
GET /api/channels
GET /api/top-customers?limit=10
GET /api/transactions?category=&status=&customer_id=&min_amount=&page=&page_size=
"""
from __future__ import annotations

import json
import math
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import analytics

VALID_STATUS = {"completed", "pending", "failed"}


class BadRequest(ValueError):
    pass


def _int_param(qs: dict, name: str, default: int, lo: int, hi: int) -> int:
    raw = qs.get(name, [None])[0]
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise BadRequest(f"{name} must be an integer")
    if not lo <= value <= hi:
        raise BadRequest(f"{name} must be between {lo} and {hi}")
    return value


def route(conn, path: str, qs: dict):
    """Return (status_code, payload). Kept separate from the HTTP layer
    so it can be unit-tested without a socket."""
    if path == "/health":
        return 200, {"status": "ok"}
    if path == "/api/summary":
        return 200, analytics.summary(conn)
    if path == "/api/daily":
        return 200, {"days": analytics.daily_volume(conn, _int_param(qs, "limit", 30, 1, 365))}
    if path == "/api/categories":
        return 200, {"categories": analytics.category_breakdown(conn)}
    if path == "/api/channels":
        return 200, {"channels": analytics.channel_breakdown(conn)}
    if path == "/api/top-customers":
        return 200, {"customers": analytics.top_customers(conn, _int_param(qs, "limit", 10, 1, 100))}
    if path == "/api/transactions":
        status = qs.get("status", [None])[0]
        if status is not None and status not in VALID_STATUS:
            raise BadRequest(f"status must be one of {sorted(VALID_STATUS)}")
        customer_id = qs.get("customer_id", [None])[0]
        if customer_id is not None:
            try:
                customer_id = int(customer_id)
            except ValueError:
                raise BadRequest("customer_id must be an integer")
        min_amount = qs.get("min_amount", [None])[0]
        if min_amount is not None:
            try:
                min_amount = float(min_amount)
            except ValueError:
                raise BadRequest("min_amount must be a number")
            # float() accepts "nan"/"inf", and NaN slips past a "< 0"
            # check, only to crash later when converted to cents.
            if not math.isfinite(min_amount) or min_amount < 0:
                raise BadRequest("min_amount must be a finite number >= 0")
        return 200, analytics.list_transactions(
            conn,
            category=qs.get("category", [None])[0],
            status=status,
            customer_id=customer_id,
            min_amount_eur=min_amount,
            page=_int_param(qs, "page", 1, 1, 100_000),
            page_size=_int_param(qs, "page_size", 50, 1, 200),
        )
    return 404, {"error": f"unknown route: {path}"}


def make_handler(db_path: str | Path):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 (stdlib naming)
            parsed = urlparse(self.path)
            conn = analytics.connect(db_path)
            try:
                code, payload = route(conn, parsed.path.rstrip("/") or "/",
                                      parse_qs(parsed.query))
            except BadRequest as exc:
                code, payload = 400, {"error": str(exc)}
            finally:
                conn.close()
            body = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):  # keep test/demo output clean
            pass

    return Handler


def serve(db_path: str | Path = "transactions.db", port: int = 8000) -> None:
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(db_path))
    print(f"Serving on http://127.0.0.1:{port}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    import sys
    serve(port=int(sys.argv[1]) if len(sys.argv) > 1 else 8000)
