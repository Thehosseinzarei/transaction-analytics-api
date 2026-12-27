"""Generate a realistic synthetic transaction dataset (deterministic).

Seasonality (payday / weekend lift), category-specific ticket sizes,
channel-specific failure rates and a long-tail customer base, so the
analytics endpoints return numbers that behave like real financial
services data instead of uniform noise.
"""
from __future__ import annotations

import random
from datetime import date, timedelta

# category -> (weight, median ticket EUR, spread)
CATEGORIES = {
    "groceries":     (26, 42, 0.55),
    "transport":     (14, 18, 0.60),
    "utilities":     (8, 85, 0.35),
    "restaurants":   (12, 34, 0.65),
    "shopping":      (13, 68, 0.85),
    "health":        (6, 55, 0.70),
    "entertainment": (7, 24, 0.60),
    "travel":        (4, 240, 0.75),
    "education":     (4, 120, 0.50),
    "other":         (6, 40, 0.90),
}
# channel -> (weight, failure probability)
CHANNELS = {
    "card":     (52, 0.012),
    "mobile":   (31, 0.021),
    "online":   (12, 0.034),
    "transfer": (5, 0.004),
}
PENDING_P = 0.015


def generate(n: int = 20_000, customers: int = 1_500, seed: int = 42,
             start: date = date(2026, 1, 1), days: int = 354) -> list[dict]:
    rng = random.Random(seed)
    cat_names = list(CATEGORIES)
    cat_weights = [CATEGORIES[c][0] for c in cat_names]
    ch_names = list(CHANNELS)
    ch_weights = [CHANNELS[c][0] for c in ch_names]

    # Long-tail activity: a few customers transact far more than the rest.
    customer_weights = [1.0 / (i + 10) ** 0.55 for i in range(customers)]

    # Day weights: weekend lift for consumer spending, payday lift on the
    # 1st and 15th, slow growth over the year.
    day_weights = []
    for d in range(days):
        day = start + timedelta(days=d)
        w = 1.0 + 0.35 * d / days
        if day.weekday() >= 5:
            w *= 1.25
        if day.day in (1, 15):
            w *= 1.4
        day_weights.append(w)

    rows = []
    for _ in range(n):
        category = rng.choices(cat_names, cat_weights)[0]
        _, median, spread = CATEGORIES[category]
        amount = rng.lognormvariate(0, spread) * median
        amount_cents = max(50, round(amount * 100))

        channel = rng.choices(ch_names, ch_weights)[0]
        fail_p = CHANNELS[channel][1]
        r = rng.random()
        status = "failed" if r < fail_p else "pending" if r < fail_p + PENDING_P else "completed"

        offset = rng.choices(range(days), day_weights)[0]
        rows.append({
            "customer_id": rng.choices(range(1, customers + 1), customer_weights)[0],
            "occurred_at": (start + timedelta(days=offset)).isoformat(),
            "category": category,
            "channel": channel,
            "amount_cents": amount_cents,
            "status": status,
        })
    rows.sort(key=lambda r: r["occurred_at"])
    return rows


if __name__ == "__main__":
    from analytics import init_db, insert_transactions, summary

    conn = init_db("transactions.db")
    conn.execute("DELETE FROM transactions")
    inserted = insert_transactions(conn, generate())
    print(f"Inserted {inserted:,} transactions")
    for key, value in summary(conn).items():
        print(f"  {key}: {value}")
