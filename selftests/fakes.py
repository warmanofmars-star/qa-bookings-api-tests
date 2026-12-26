"""Поддельные ответы API и сервер на 127.0.0.1 для тестов механизма: без стенда и сети."""

import json
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import requests

# Плагины для pytester: отложенная проверка контракта. Модули плагинов уже
# импортированы тестами механизма, поэтому предупреждение pytest о том, что их
# assert нельзя переписать, здесь ожидаемо и только засоряет вывод.
PLUGINS = ("-p", "tests.contract_check", "-W", "ignore::pytest.PytestAssertRewriteWarning")

# Адрес-заглушка: запросы по нему не отправляются, он нужен только для текста отчёта.
STAND = "http://stand.invalid"

# Поддельный токен в форме JWT: по нему проверяется маскировка.
JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJzZWxmdGVzdCJ9.c2lnbmF0dXJlLXNlbGZ0ZXN0"


def booking(**changes):
    """Корректная бронь по схеме Booking; changes — подмена полей, None — удалить поле."""
    body = {
        "id": "a" * 24,
        "name": "Selftest Guest",
        "email": "selftest@example.com",
        "roomNumber": 9,
        "checkIn": "2034-08-03",
        "checkOut": "2034-08-05",
        "guests": 1,
        "notes": "",
        "status": "pending",
        "nights": 2,
        "totalPrice": 160,
        "ownerId": "b" * 24,
        "createdAt": "2026-12-22T10:00:00.000Z",
        "updatedAt": "2026-12-22T10:00:00.000Z",
    }
    body.update(changes)
    return {key: value for key, value in body.items() if value is not None}


def booking_page(items):
    """Тело GET /api/bookings (BookingPage) с переданными элементами."""
    return {"items": items, "page": 1, "limit": 20, "total": len(items), "totalPages": 1}


def response(status, body=None, method="GET", path="/api/bookings"):
    """requests.Response без запроса: статус, JSON-тело и request для отчёта."""
    fake = requests.Response()
    fake.status_code = status
    fake.encoding = "utf-8"
    if body is None:
        fake._content = b""
    else:
        fake._content = json.dumps(body).encode()
        fake.headers["Content-Type"] = "application/json; charset=utf-8"
    fake.request = requests.Request(method, f"{STAND}{path}").prepare()
    return fake


def booking_by_id(**changes):
    """Ответ 200 на GET /api/bookings/{id} с бронью booking(**changes)."""
    return response(200, booking(**changes), path=f"/api/bookings/{'a' * 24}")


class _LocalHandler(BaseHTTPRequestHandler):
    """Ответ задаёт сам запрос: {"status": 409, "body": {...}, "delay": 0.1, "drop": true}."""

    protocol_version = "HTTP/1.1"  # соединение остаётся открытым, как у стенда

    def _answer(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _note(self):
        self.server.seen.append((self.command, self.path, self.client_address[1]))

    def do_GET(self):
        self._note()
        self._answer(200, {"status": "ok"})

    def do_POST(self):
        self._note()
        order = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        time.sleep(order.get("delay", 0))
        if order.get("drop"):
            self.close_connection = True  # разрыв без ответа
            return
        self._answer(order.get("status", 201), order.get("body", {}))

    def log_message(self, *args):
        pass


@contextmanager
def local_server():
    """HTTP-сервер на 127.0.0.1: сеть не нужна. seen — (метод, путь, порт клиента)."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _LocalHandler)
    server.daemon_threads = True
    server.seen = []
    server.url = f"http://127.0.0.1:{server.server_port}"
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
