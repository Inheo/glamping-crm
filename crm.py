"""Small idempotent importer and daily report for synthetic CRM events."""
import argparse
import json
import sqlite3
from datetime import datetime, date, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MOSCOW = timezone(timedelta(hours=3))  # Current Moscow time for this example.


def connect(path):
    conn = sqlite3.connect(path)
    conn.executescript((ROOT / "schema.sql").read_text(encoding="utf-8"))
    return conn


def moscow_time(value):
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        raise ValueError("Timestamp must contain a UTC offset")
    return dt.astimezone(MOSCOW).isoformat(timespec="microseconds")


# Fixed schemas: table names and columns are never derived from input.
EVENTS = {
    "visit": ("visits", ("visit_id",), ()),
    "lead": ("leads", ("source", "account_id", "lead_id"), ("visit_id",)),
    "booking": (
        "bookings", ("booking_id",),
        ("lead_source", "lead_account_id", "lead_id", "house_nights"),
    ),
    "cancellation": ("cancellations", ("booking_id",), ()),
    "payment": ("payments", ("payment_id",), ("booking_id", "kind")),
}


def import_events(conn, events):
    """Import one batch atomically. Exact repeats are ignored.

    Events may reference data not yet received; reconciliation is done by
    SQL joins, not by requiring parents to arrive first.
    """
    with conn:
        for event in events:
            table, keys, fields = EVENTS[event["type"]]
            names = keys + fields + ("occurred_at",)
            values = tuple(
                moscow_time(event["occurred_at"]) if name == "occurred_at"
                else event.get(name) if name == "visit_id" and table == "leads"
                else event[name]
                for name in names
            )
            for name, value in zip(names, values):
                if name == "house_nights":
                    if type(value) is not int or value < 1:
                        raise ValueError("house_nights must be a positive integer")
                elif name == "visit_id" and table == "leads" and value is None:
                    continue
                elif not isinstance(value, str) or not value:
                    raise ValueError(f"{name} must be a non-empty string")

            where = " AND ".join(f"{key} = ?" for key in keys)
            existing = conn.execute(
                f"SELECT {', '.join(names)} FROM {table} WHERE {where}",
                values[:len(keys)],
            ).fetchone()
            if existing is not None:
                if existing != values:
                    # Do not silently overwrite a different event with the same ID.
                    raise ValueError(f"Different payload for {table} key {values[:len(keys)]}")
                continue
            placeholders = ", ".join("?" for _ in names)
            conn.execute(
                f"INSERT INTO {table} ({', '.join(names)}) VALUES ({placeholders})",
                values,
            )


def daily_report(conn, day):
    day = date.fromisoformat(day).isoformat()
    query = (ROOT / "report.sql").read_text(encoding="utf-8")
    row = conn.execute(query, {"day": day}).fetchone()
    return dict(zip(("unique_leads", "first_prepayments", "sold_house_nights"), row))


def read_events(path):
    with open(path, encoding="utf-8") as file:
        return [json.loads(line) for line in file if line.strip()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="crm.sqlite")
    parser.add_argument("--events", default=str(ROOT / "data" / "events.jsonl"))
    parser.add_argument("--day", default="2026-12-20")
    args = parser.parse_args()
    with connect(args.db) as conn:
        import_events(conn, read_events(args.events))
        print(json.dumps(daily_report(conn, args.day), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
