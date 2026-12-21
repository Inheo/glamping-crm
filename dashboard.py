"""Локальная демонстрация импорта и отчёта в браузере."""
import argparse
import json
import random
import sqlite3
from threading import Lock
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from crm import ROOT, connect, daily_report, import_events, read_events

DAY = "2026-12-20"
FIXTURE = ROOT / "data" / "events.jsonl"


def run_import(conn, events):
    # SQLite считает только фактически добавленные строки.
    before = conn.total_changes
    import_events(conn, events)
    inserted = conn.total_changes - before
    return {"received": len(events), "inserted": inserted,
            "duplicates": len(events) - inserted}


def demo_data():
    # Отдельная база в памяти: демонстрация не меняет рабочий файл crm.sqlite.
    # Соединение используется обработчиками запросов под общей блокировкой.
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.executescript((ROOT / "schema.sql").read_text(encoding="utf-8"))
    events = read_events(FIXTURE)
    result = run_import(conn, events)
    return conn, events, result


def event_rows(events):
    # Показываем исходный порядок получения и повторы в самом входном файле.
    from crm import EVENTS, moscow_time
    seen = set()
    rows = []
    for event in events:
        kind = event["type"]
        table, keys, _ = EVENTS[kind]
        key = (table, *(event[k] for k in keys))
        duplicate = key in seen
        seen.add(key)
        if kind == "lead":
            source = "ВК · кабинет " + event["account_id"] if event["source"] == "vk" else "Сайт"
            title = "Заявка " + event["lead_id"]
            detail = source + (" · визит " + event["visit_id"] if event.get("visit_id") else "")
        elif kind == "visit":
            title, detail = "Визит " + event["visit_id"], "Связан с формой F1"
        elif kind == "booking":
            title = "Бронь " + event["booking_id"]
            detail = f'{event["house_nights"]} домо-ноч.' + (" · отменена до оплаты" if event["booking_id"] == "B2" else "")
        elif kind == "payment":
            title = ("Первая предоплата " if event["kind"] == "prepayment" else "Доплата ") + event["payment_id"]
            detail = "Бронь " + event["booking_id"]
        else:
            title, detail = "Отмена " + event["booking_id"], "Неоплаченная бронь"
        rows.append({"time": moscow_time(event["occurred_at"])[11:16],
                     "title": title, "detail": detail, "duplicate": duplicate})
    return rows


def make_handler(conn, events, initial):
    lock = Lock()
    last_result = initial

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            # Пустые или зависшие подключения не должны блокировать сервер.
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

        def state(self, result):
            return {"report": daily_report(conn, DAY), "import": result,
                    "events": event_rows(events)}

        def do_GET(self):
            path = urlsplit(self.path).path
            if path == "/":
                self.answer((ROOT / "dashboard.html").read_bytes(), "text/html; charset=utf-8")
            elif path == "/api/report":
                with lock:
                    payload = self.state(last_result)
                self.reply(payload)
            else:
                self.reply({"error": "Страница не найдена"}, 404)

        def do_POST(self):
            path = urlsplit(self.path).path
            if path == "/api/reimport":
                nonlocal last_result
                with lock:
                    last_result = run_import(conn, events)
                    payload = self.state(last_result)
                self.reply(payload)
            elif path == "/api/shuffle":
                # Проверяем порядок на новой базе и импортируем события по одному.
                shuffled = list(events)
                random.Random(42).shuffle(shuffled)
                with closing(connect(":memory:")) as test_conn:
                    for event in shuffled:
                        import_events(test_conn, [event])
                    result = daily_report(test_conn, DAY)
                with lock:
                    matches = result == daily_report(conn, DAY)
                self.reply({"report": result, "matches": matches})
            else:
                self.reply({"error": "Страница не найдена"}, 404)
    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    conn, events, initial = demo_data()
    with closing(conn), ThreadingHTTPServer(("127.0.0.1", args.port),
                                   make_handler(conn, events, initial)) as server:
        print(f"Откройте http://127.0.0.1:{args.port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
