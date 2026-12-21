"""Локальная демонстрация импорта и отчёта в браузере."""
import argparse
import json
import sqlite3
from contextlib import closing
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
from urllib.parse import parse_qs, urlsplit

from crm import EVENTS, ROOT, daily_report, import_events, read_events

DAY = "2026-12-20"
FIXTURE = ROOT / "data" / "events.jsonl"


def open_demo():
    # База существует только до остановки сервера и не затрагивает crm.sqlite.
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.executescript((ROOT / "schema.sql").read_text(encoding="utf-8"))
    return conn


def validate_events(events):
    if not isinstance(events, list) or not 1 <= len(events) <= 500:
        raise ValueError("Добавьте от 1 до 500 событий.")
    for i, event in enumerate(events, 1):
        try:
            if not isinstance(event, dict) or event.get("type") not in EVENTS:
                raise ValueError("неизвестный тип события")
            table, keys, fields = EVENTS[event["type"]]
            for name in keys + fields + ("occurred_at",):
                if name == "visit_id" and table == "leads" and event.get(name) is None:
                    continue
                value = event.get(name)
                if name == "house_nights":
                    if type(value) is not int or value < 1:
                        raise ValueError("домо-ночи должны быть положительным целым числом")
                elif not isinstance(value, str) or not value.strip():
                    raise ValueError(f"не заполнено поле {name}")
            if event["type"] == "payment" and event["kind"] not in ("prepayment", "additional"):
                raise ValueError("неизвестный вид платежа")
        except (ValueError, TypeError) as err:
            raise ValueError(f"Строка {i}: {err}") from err


def run_import(conn, events, day):
    # Отмечаем повторы по ключам. Финальное решение о записи принимает import_events.
    validate_events(events)
    statuses, seen = [], set()
    for event in events:
        table, keys, _ = EVENTS[event["type"]]
        values = tuple(event[key] for key in keys)
        identity = (table, *values)
        where = " AND ".join(f"{key} = ?" for key in keys)
        exists = conn.execute(f"SELECT 1 FROM {table} WHERE {where}", values).fetchone()
        statuses.append("duplicate" if exists or identity in seen else "inserted")
        seen.add(identity)
    before = daily_report(conn, day)
    count = conn.total_changes
    import_events(conn, events)
    inserted = conn.total_changes - count
    return {"before": before, "report": daily_report(conn, day),
            "received": len(events), "inserted": inserted,
            "duplicates": len(events) - inserted, "statuses": statuses}


def reset_demo(conn):
    # Удаляем только данные демонстрационной базы в памяти.
    with conn:
        for table in ("payments", "cancellations", "bookings", "leads", "visits"):
            conn.execute(f"DELETE FROM {table}")


def make_handler(conn):
    lock = Lock()

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(10)
            super().setup()

        def answer(self, body, content_type="application/json; charset=utf-8", code=200):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def reply(self, payload, code=200):
            self.answer(json.dumps(payload, ensure_ascii=False).encode("utf-8"), code=code)

        def payload(self):
            if self.headers.get_content_type() != "application/json":
                raise ValueError("Ожидается список событий в формате JSON.")
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 1_000_000:
                raise ValueError("Недопустимый размер запроса.")
            value = json.loads(self.rfile.read(size))
            if not isinstance(value, dict):
                raise ValueError("Некорректный запрос.")
            return value

        def do_GET(self):
            url = urlsplit(self.path)
            if url.path == "/":
                self.answer((ROOT / "dashboard.html").read_bytes(), "text/html; charset=utf-8")
            elif url.path == "/api/example":
                self.reply({"day": DAY, "events": read_events(FIXTURE)})
            elif url.path == "/api/report":
                try:
                    day = date.fromisoformat(parse_qs(url.query).get("day", [DAY])[0]).isoformat()
                    with lock:
                        report = daily_report(conn, day)
                    self.reply({"report": report})
                except ValueError:
                    self.reply({"error": "Укажите корректную дату отчёта."}, 400)
            else:
                self.reply({"error": "Страница не найдена"}, 404)

        def do_POST(self):
            path = urlsplit(self.path).path
            if path not in ("/api/import", "/api/reset"):
                self.reply({"error": "Страница не найдена"}, 404)
                return
            try:
                payload = self.payload()
                day = date.fromisoformat(payload.get("day", DAY)).isoformat()
                with lock:
                    if path == "/api/import":
                        result = run_import(conn, payload.get("events"), day)
                    else:
                        reset_demo(conn)
                        result = {"report": daily_report(conn, day)}
                self.reply(result)
            except (ValueError, TypeError, KeyError, sqlite3.IntegrityError, UnicodeError) as err:
                self.reply({"error": str(err)}, 400)

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    with closing(open_demo()) as conn, ThreadingHTTPServer(
        ("127.0.0.1", args.port), make_handler(conn)
    ) as server:
        print(f"Откройте http://127.0.0.1:{args.port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
