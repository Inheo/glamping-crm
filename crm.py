"""Импорт событий CRM без дублей и формирование дневной сводки."""
import argparse
import json
import sqlite3
from datetime import datetime, date, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MOSCOW = timezone(timedelta(hours=3))  # Московское время для этого примера.


def connect(path):
    conn = sqlite3.connect(path)
    conn.executescript((ROOT / "schema.sql").read_text(encoding="utf-8"))
    return conn


def moscow_time(value):
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        raise ValueError("В дате и времени должен быть указан часовой пояс")
    return dt.astimezone(MOSCOW).isoformat(timespec="microseconds")


# Названия таблиц и полей задаются в коде, а не во входных данных.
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
    """Импортирует пакет одной транзакцией, пропуская точные повторы.

    Связанные события могут поступать позже: данные сопоставляются
    по идентификаторам в SQL-запросах.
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
                        raise ValueError("Количество домо-ночей должно быть положительным целым числом")
                elif name == "visit_id" and table == "leads" and value is None:
                    continue
                elif not isinstance(value, str) or not value:
                    raise ValueError(f"{name} должно быть непустой строкой")

            where = " AND ".join(f"{key} = ?" for key in keys)
            existing = conn.execute(
                f"SELECT {', '.join(names)} FROM {table} WHERE {where}",
                values[:len(keys)],
            ).fetchone()
            if existing is not None:
                if existing != values:
                    # Не перезаписываем другое событие с тем же идентификатором.
                    raise ValueError(f"Разные данные для {table} key {values[:len(keys)]}")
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
